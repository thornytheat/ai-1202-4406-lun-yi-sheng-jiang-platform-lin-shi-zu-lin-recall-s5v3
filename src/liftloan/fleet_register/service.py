from ..read_catalog import SnapshotReaders
from ..storage import Problem, key, whole
from .changes import consolidate, restore_heads, visible_entries


class FleetRegisterCatalog:
    def __init__(self):
        self.snapshots = SnapshotReaders(visible_entries)

    def stage(self, plant_register_transaction, hire_order_form):
        label = key(hire_order_form.get('draft'),'draft')
        plant_register_version = whole(hire_order_form.get('expected_generation'),'expected_generation')
        lift_candidate = plant_register_transaction.edition('catalog',generation=plant_register_version)
        if plant_register_version != lift_candidate.generation:
            raise Problem('unknown_generation',str(plant_register_version),404)
        snapshot, hire_order_rejects, advances, dispositions = consolidate(hire_order_form.get('changes'),lift_candidate.value or {})
        if plant_register_transaction.edition('catalog').generation != plant_register_version:
            try:
                plant_register_transaction.prepared(label)
            except Problem as missing:
                if missing.code != 'draft_missing':
                    raise
                clock = plant_register_transaction.edition('catalog').generation
                raise Problem('stale_generation',f'catalog head is {clock}',409) from None
        deck = dict(snapshot=snapshot,refused=hire_order_rejects,updates=advances,row_dispositions=dispositions)
        plant_register_transaction.draft(label,plant_register_version,deck)
        return dict(draft=label,base=plant_register_version,updated=advances,rejected=hire_order_rejects,
                    row_dispositions=dispositions)

    def publish(self, plant_register_transaction, hire_order_form):
        key_ = key(hire_order_form.get('draft'),'draft')
        timestamp = whole(hire_order_form.get('effective_at'),'effective_at')
        baseline, proposal, issued = plant_register_transaction.prepared(key_)
        if issued is None:
            if proposal['updates']:
                plant_register_version = plant_register_transaction.append('catalog',baseline,timestamp,proposal['snapshot'])
                plant_register_transaction.mark_promoted(key_,plant_register_version.generation)
            else:
                raise Problem('no_catalog_changes','empty publication is invalid',409)
        else:
            plant_register_version = plant_register_transaction.edition('catalog',generation=issued)
            if timestamp != plant_register_version.starts:
                raise Problem('publication_conflict',key_,409)
        return dict(draft=key_,edition=plant_register_version.marker)

    def active_holds(self, plant_register_transaction, prior_entries, at):
        """Identities currently closed, overdue or revoked by an in-window gate.

        Gate matching uses the historical entry's own attributes so that
        source/district/category-wide closures are recognized, while the hold is
        always recorded against the stable equipment identity. Unclear-scope
        seals are treated conservatively: their exact equipment set is unknown,
        so every historical identity they could name stays suppressed.
        """
        from collections import defaultdict

        from ..inspection_guard.contracts import InspectionGuardGate
        from ..inspection_guard.eligibility import blocked

        edition = plant_register_transaction.edition('restrictions', at=at)
        gates = tuple(InspectionGuardGate(**rule) for rule in edition.value or ())
        suspended = defaultdict(list)
        for gate in gates:
            if gate.kind == 'suspend' and gate.rental_from <= at < gate.rental_until:
                suspended[(gate.selector, gate.subject)].append(gate.reason)
        sealed = set()
        for entry in prior_entries:
            if blocked(entry, suspended):
                sealed.add(entry.platform_code)
        return sealed

    def restore(self, plant_register_transaction, hire_order_form):
        desired = whole(hire_order_form.get('target_generation'), 'target_generation', 1)
        effective = whole(hire_order_form.get('effective_at'), 'effective_at')
        baseline = plant_register_transaction.edition('catalog', generation=desired)
        if baseline.generation == 0:
            raise Problem('unknown_generation', str(desired), 404)
        latest = plant_register_transaction.edition('catalog')
        # Holds live in their own versioned stream: an old roster cannot revive
        # equipment whose identity is still locked, overdue or revoked.
        from .contracts import FleetRegisterEntry
        prior_entries = tuple(FleetRegisterEntry.from_snapshot(item['entry'])
                              for item in (baseline.value or {}).values() if item['entry'] is not None)
        blocked_id = self.active_holds(plant_register_transaction, prior_entries, effective)
        head, suppressed = restore_heads(baseline.value, latest.value, blocked_id)
        plant_register_edition = plant_register_transaction.append('catalog', hire_order_form.get('expected_generation'), effective, head)
        return {'restored_from': desired, 'edition': plant_register_edition.marker,
                'suppressed_identifiers': suppressed, 'hold_scope': sorted(blocked_id)}

    def at(self, plant_register_transaction, at):
        plant_register_version = plant_register_transaction.edition('catalog', at=at)
        return plant_register_version.marker, self.snapshots.load(plant_register_version)
