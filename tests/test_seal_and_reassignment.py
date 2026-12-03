"""Identity-scoped seals, reassignment revisions, batch dispositions and hold adjudication."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from liftloan.desk import LoanDesk
from liftloan.fixtures import load_scenario, load_settings, stage_initial
from liftloan.storage import Problem


def entry(identifier, *, sequence, category='安装场地乙', rise=38.0, revision=None, flags=()):
    base = {
        'operation': 'upsert', 'sequence': sequence, 'identifier': identifier,
        'title': '轮椅升降台测试组', 'detail': '测试升降台，进入前检查平台点检单。',
        'source': '登记点5', 'district': '南区', 'category': category,
        'partner': 'compatible-primer', 'tags': ['轮椅升降台'], 'audience': ['public'],
        'opens': 1780000000, 'closes': 2051193600, 'capacity': 6,
        'rise_cm': rise, 'fallback': 21, 'quality': 0.9, 'flags': list(flags),
    }
    if revision is not None:
        base['config_revision'] = revision
    return base


class TestSealIdentityAcrossRollback(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.now = 1780000600
        self.desk = LoanDesk(Path(folder.name)/'seal.sqlite3', load_settings(), lambda: self.now)
        stage_initial(self.desk, load_scenario())

    def suspend(self, identifier, generation, at, *, scope_detail='specified'):
        rule = {'kind': 'suspend', 'selector': 'identifier', 'subject': identifier,
                'opens': at, 'closes': at + 10_000, 'reason': 'lift_seal_active',
                'scope_detail': scope_detail}
        return self.desk.manage('restrictions', {'expected_generation': generation,
                                                  'effective_at': at, 'rules': [rule]})

    def bump_catalog(self):
        # Advance the catalog stream alone so restore has an older generation to
        # target, without touching the independent restrictions stream.
        new_row = entry('loan-new', sequence=1)
        self.desk.manage('stage', {'draft': 'catalog-bump', 'expected_generation': 1, 'changes': [new_row]})
        self.desk.manage('publish', {'draft': 'catalog-bump', 'effective_at': self.now})

    def test_restore_keeps_identity_level_seal_on_revived_roster(self):
        target = 'loan-central'
        self.suspend(target, 1, self.now)
        self.bump_catalog()
        result = self.desk.manage('restore', {'target_generation': 1, 'expected_generation': 2,
                                              'effective_at': self.now + 10})
        self.assertEqual(result['suppressed_identifiers'], (target,))
        self.assertIn(target, result['hold_scope'])
        with self.desk.ledger.transaction() as tx:
            _, entries = self.desk.catalog.at(tx, self.now + 10)
        self.assertNotIn(target, {item.platform_code for item in entries})

    def test_category_wide_closure_follows_identity_after_reassignment(self):
        # Seal by venue category, then roll the catalog forward. The historical
        # entry under that category is still suppressed on restore by identity.
        target = 'loan-west'
        rule = {'kind': 'suspend', 'selector': 'category', 'subject': '安装场地甲',
                'opens': self.now, 'closes': self.now + 10_000, 'reason': 'site_suspended'}
        self.desk.manage('restrictions', {'expected_generation': 1, 'effective_at': self.now,
                                          'rules': [rule]})
        self.bump_catalog()
        result = self.desk.manage('restore', {'target_generation': 1, 'expected_generation': 2,
                                              'effective_at': self.now + 10})
        self.assertIn(target, result['hold_scope'])
        self.assertIn(target, result['suppressed_identifiers'])

    def test_expired_seal_does_not_block_restore(self):
        target = 'loan-central'
        rule = {'kind': 'suspend', 'selector': 'identifier', 'subject': target,
                'opens': self.now - 200, 'closes': self.now - 100, 'reason': 'old_seal'}
        self.desk.manage('restrictions', {'expected_generation': 1, 'effective_at': self.now - 200,
                                          'rules': [rule]})
        self.bump_catalog()
        result = self.desk.manage('restore', {'target_generation': 1, 'expected_generation': 2,
                                              'effective_at': self.now + 10})
        self.assertEqual(result['suppressed_identifiers'], ())


class TestReassignmentRevision(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.now = 1780000600
        self.desk = LoanDesk(Path(folder.name)/'reassign.sqlite3', load_settings(), lambda: self.now)
        stage_initial(self.desk, load_scenario())

    def stage_publish(self, changes, draft, generation):
        self.desk.manage('stage', {'draft': draft, 'expected_generation': generation, 'changes': changes})
        return self.desk.manage('publish', {'draft': draft, 'effective_at': self.now})

    def test_category_change_auto_bumps_config_revision(self):
        changed = entry('loan-central', sequence=2, category='安装场地丙')
        self.stage_publish([changed], 'reassign-cat', 1)
        with self.desk.ledger.transaction() as tx:
            _, entries = self.desk.catalog.at(tx, self.now)
        record = next(item for item in entries if item.platform_code == 'loan-central')
        self.assertEqual(record.placement_kind, '安装场地丙')
        self.assertEqual(record.config_revision, 2)

    def test_rise_change_bumps_revision_but_identity_is_kept(self):
        changed = entry('loan-central', sequence=2, rise=46.0)
        self.stage_publish([changed], 'reassign-rise', 1)
        with self.desk.ledger.transaction() as tx:
            _, entries = self.desk.catalog.at(tx, self.now)
        record = next(item for item in entries if item.platform_code == 'loan-central')
        self.assertEqual(record.config_revision, 2)
        self.assertEqual(record.platform_code, 'loan-central')

    def test_unrelated_update_does_not_bump_revision(self):
        changed = entry('loan-central', sequence=2, category='安装场地乙', rise=37.0,
                        revision=1)
        self.stage_publish([changed], 'plain-update', 1)
        with self.desk.ledger.transaction() as tx:
            _, entries = self.desk.catalog.at(tx, self.now)
        record = next(item for item in entries if item.platform_code == 'loan-central')
        self.assertEqual(record.config_revision, 1)

    def test_pre_reassignment_observation_cannot_price_new_quote(self):
        # Old revision-1 timing exists for the identity. After the reassignment
        # only catalog fallback (21 min) may be used until a revision-2 reading.
        changed = entry('loan-central', sequence=2, category='安装场地丙')
        self.stage_publish([changed], 'reassign-feature', 1)
        with self.desk.ledger.transaction() as tx:
            edition = tx.edition('catalog')
            entries = self.desk.catalog.snapshots.load(edition)
            marker, values = self.desk.features.at(tx, entries, self.now)
        feature = values['loan-central']
        self.assertEqual(feature.source, 'baseline')
        self.assertEqual(feature.reason, 'no_observation_as_of')
        self.assertEqual(feature.value, 21)

    def test_post_reassignment_observation_is_used(self):
        changed = entry('loan-central', sequence=2, category='安装场地丙')
        self.stage_publish([changed], 'reassign-new-read', 1)
        observation = {'identifier': 'loan-central', 'field': 'setup_minutes',
                       'sampled': self.now - 20, 'received': self.now - 5,
                       'schema': 2, 'unit': 'min', 'value': 9.0,
                       'origin': 'registered', 'config_revision': 2}
        self.desk.manage('observations', {'expected_generation': 1, 'effective_at': self.now,
                                          'rows': [observation]})
        with self.desk.ledger.transaction() as tx:
            edition = tx.edition('catalog')
            entries = self.desk.catalog.snapshots.load(edition)
            _, values = self.desk.features.at(tx, entries, self.now)
        feature = values['loan-central']
        self.assertIsNone(feature.reason)
        self.assertEqual(feature.value, 9.0)

    def test_explicit_config_revision_is_respected(self):
        # The source may declare a higher revision itself; it must not be rewritten.
        changed = entry('loan-central', sequence=2, category='安装场地丙', revision=5)
        self.stage_publish([changed], 'explicit-rev', 1)
        with self.desk.ledger.transaction() as tx:
            _, entries = self.desk.catalog.at(tx, self.now)
        record = next(item for item in entries if item.platform_code == 'loan-central')
        self.assertEqual(record.config_revision, 5)

    def test_full_search_uses_new_reading_after_reassignment(self):
        changed = entry('loan-central', sequence=2, category='安装场地丙')
        self.stage_publish([changed], 'reassign-search', 1)
        # Before any revision-2 reading the quote falls back to catalog minutes.
        before = self.desk.search(load_scenario()['query'] | {'request_id': 'before-read',
                                                               'at': self.now,
                                                               'category': '安装场地丙'}, 'reader')
        package = next(item for item in before['lift_packages'] if item['identifier'] == 'loan-central')
        self.assertEqual(package['signals']['source'], 'baseline')
        observation = {'identifier': 'loan-central', 'field': 'setup_minutes',
                       'sampled': self.now - 20, 'received': self.now - 5,
                       'schema': 2, 'unit': 'min', 'value': 7.5,
                       'origin': 'registered', 'config_revision': 2}
        self.desk.manage('observations', {'expected_generation': 1, 'effective_at': self.now,
                                          'rows': [observation]})
        after = self.desk.search(load_scenario()['query'] | {'request_id': 'after-read',
                                                              'at': self.now,
                                                              'category': '安装场地丙'}, 'reader')
        package = next(item for item in after['lift_packages'] if item['identifier'] == 'loan-central')
        self.assertEqual(package['signals']['source'], 'median')
        self.assertEqual(package['signals']['value'], 7.5)


class TestBatchDispositions(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.now = 1780000600
        self.desk = LoanDesk(Path(folder.name)/'rows.sqlite3', load_settings(), lambda: self.now)
        stage_initial(self.desk, load_scenario())

    def test_every_input_row_has_a_destination(self):
        staged = self.desk.manage('stage', load_scenario(True)['catalog'])
        dispositions = {row['row']: row for row in staged['row_dispositions']}
        self.assertEqual(set(dispositions), {1, 2, 3, 4, 5, 6})
        self.assertEqual(dispositions[1]['disposition'], 'applied')       # loan-new
        self.assertEqual(dispositions[2]['disposition'], 'applied')       # withdraw loan-training
        self.assertEqual(dispositions[3]['disposition'], 'rejected')      # sequence 0 invalid
        self.assertEqual(dispositions[3]['reason'], 'invalid_integer')
        self.assertEqual(dispositions[4]['disposition'], 'rejected')      # conflicting seq 2 pair
        self.assertEqual(dispositions[5]['disposition'], 'rejected')
        self.assertEqual(dispositions[6]['disposition'], 'rejected')      # invalid window
        # Conflicting or late rows never displace healthy applied sets.
        self.assertEqual(staged['updated'], ['loan-new', 'loan-training'])

    def test_same_draft_retry_replays_without_new_packages(self):
        payload = dict(load_scenario(True)['catalog'], draft='retry-draft')
        first = self.desk.manage('stage', payload)
        second = self.desk.manage('stage', payload)
        self.assertEqual(first['row_dispositions'], second['row_dispositions'])
        self.assertEqual(first['updated'], second['updated'])
        # Re-staging the same draft reuses its row; only the seed draft plus this one exist.
        with self.desk.ledger.transaction() as tx:
            draft_ids = {row[0] for row in tx.sql.execute('SELECT draft_id FROM drafts')}
        self.assertEqual(draft_ids, {'morning-register', 'retry-draft'})
        # Republishing the replayed draft never creates a second catalog generation.
        self.desk.manage('publish', {'draft': 'retry-draft', 'effective_at': self.now})
        self.desk.manage('publish', {'draft': 'retry-draft', 'effective_at': self.now})
        with self.desk.ledger.transaction() as tx:
            self.assertEqual(tx.edition('catalog').generation, 2)

    def test_identical_replay_in_batch_is_marked_superseded(self):
        # Keep the original category and rise so the pair is a true identical
        # replay rather than a reassignment that bumps the configuration.
        row = entry('loan-central', sequence=2, category='安装场地乙', rise=37.0)
        staged = self.desk.manage('stage', {'draft': 'dup', 'expected_generation': 1,
                                            'changes': [row, dict(row)]})
        destinations = staged['row_dispositions']
        self.assertEqual(destinations[0]['disposition'], 'applied')
        self.assertEqual(destinations[1]['disposition'], 'superseded')
        self.assertEqual(destinations[1]['reason'], 'identical_replay')
        self.assertEqual(staged['updated'], ['loan-central'])


class TestUnclearSealAdjudication(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.now = 1780000680
        settings = load_settings()
        self.desk = LoanDesk(Path(folder.name)/'hold.sqlite3', settings, lambda: self.now)
        stage_initial(self.desk, load_scenario())

    def unclear_seal(self, generation=1):
        rule = {'kind': 'suspend', 'selector': 'category', 'subject': '安装场地乙',
                'opens': self.now - 10, 'closes': self.now + 10_000,
                'reason': 'seal_scope_unclear', 'scope_detail': 'unclear'}
        self.desk.manage('restrictions', {'expected_generation': generation,
                                          'effective_at': self.now - 10, 'rules': [rule]})

    def query(self, request_id):
        return self.desk.search(load_scenario()['query'] | {'request_id': request_id,
                                                             'at': self.now}, 'reader')

    def test_fallback_policy_issues_catalog_baseline_packages_with_scope(self):
        self.unclear_seal()
        result = self.query('fallback-decision')
        hold = result['details']['hold_decision']
        self.assertEqual(hold['status'], 'catalog_fallback_issued')
        self.assertEqual(hold['actual_scope'], 'catalog_fallback_only')
        self.assertIn('seal_scope_unclear', hold['seal_reasons'])
        self.assertTrue(result['lift_packages'])
        # Fallback adjudication quotes catalog minutes, never live trial data.
        for item in result['lift_packages']:
            self.assertEqual(item['signals']['source'], 'baseline')
            self.assertEqual(item['signals']['reason'], 'catalog_fallback_hold')
        self.assertEqual(sorted(hold['issued_identifiers']),
                         sorted(item['identifier'] for item in result['lift_packages']))

    def test_pending_post_reassignment_measurement_is_reported_in_scope(self):
        # Reassign the identity: prior revision-1 timings stop pricing it, so the
        # fallback receipt must name the identity as pending new measurement.
        changed = entry('loan-central', sequence=2, category='安装场地丙')
        self.desk.manage('stage', {'draft': 'reassign', 'expected_generation': 1, 'changes': [changed]})
        self.desk.manage('publish', {'draft': 'reassign', 'effective_at': self.now - 5})
        self.unclear_seal()
        hold = self.query('pending-decision')['details']['hold_decision']
        self.assertIn('loan-central', hold['pending_measurement'])

    def test_hold_batch_policy_suspends_every_package(self):
        self.desk.settings['hold_policy'] = 'hold_batch'
        self.unclear_seal()
        result = self.query('hold-decision')
        self.assertEqual(result['outcome'], 'batch_held')
        self.assertEqual(result['lift_packages'], [])
        hold = result['details']['hold_decision']
        self.assertEqual(hold['actual_scope'], 'whole_batch_suspended')
        self.assertEqual(hold['issued_identifiers'], [])
        self.assertEqual(result['details']['reason_counts'], {'batch_held': len(hold['pending_measurement']) + len(hold['measured_identifiers'])})
        self.assertGreater(sum(result['details']['reason_counts'].values()), 0)

    def test_specified_scope_seal_does_not_trigger_batch_adjudication(self):
        rule = {'kind': 'suspend', 'selector': 'identifier', 'subject': 'loan-north',
                'opens': self.now - 10, 'closes': self.now + 10_000, 'reason': 'named_seal'}
        self.desk.manage('restrictions', {'expected_generation': 1,
                                          'effective_at': self.now - 10, 'rules': [rule]})
        result = self.query('named-scope')
        self.assertNotIn('hold_decision', result['details'])

    def test_unclear_scope_validation(self):
        bad = {'kind': 'allow', 'selector': 'audience', 'subject': 'reader:public',
               'opens': self.now, 'closes': self.now + 10, 'reason': 'grant',
               'scope_detail': 'unclear'}
        with self.assertRaises(Problem) as error:
            self.desk.manage('restrictions', {'expected_generation': 1,
                                              'effective_at': self.now, 'rules': [bad]})
        self.assertEqual(error.exception.code, 'invalid_restrictions')


if __name__ == '__main__':
    unittest.main()
