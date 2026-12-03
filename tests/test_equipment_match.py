from dataclasses import replace
import unittest

from liftloan.fixtures import load_scenario, load_settings
from liftloan.fleet_register.contracts import FleetRegisterEntry
from liftloan.inspection_guard.contracts import InspectionGuardDemand
from liftloan.lift_request.contracts import LiftRequestInquiry
from liftloan.lift_request.service import token_values
from liftloan.setup_estimates.contracts import SetupEstimatesFeature
from liftloan.platform_retrieval.contracts import PlatformRetrievalMatch
from liftloan.equipment_match.contracts import EquipmentMatchCandidate, EquipmentMatchDecisionInput
from liftloan.equipment_match.selection import plan


class TestDecision(unittest.TestCase):
    def setUp(self):
        self.settings = load_settings()
        scenario = load_scenario()
        rows = scenario['catalog']['changes'][:3]
        self.candidates = tuple(EquipmentMatchCandidate(FleetRegisterEntry.read(row), PlatformRetrievalMatch(row['identifier'],(),0.17,0.85),
                                          SetupEstimatesFeature(value,'live',0,None))
                                for row, value in zip(rows, (8, 10, 16)))
        first = scenario['query']
        terms = token_values('轮椅升降台')
        self.view = EquipmentMatchDecisionInput(LiftRequestInquiry('轮椅升降台', terms, (), (), (), (), {}), InspectionGuardDemand.read(first,'reader'),
                                  first['at'],first['limit'],first['subject'],first['request_id'],(),{})

    def decide(self, candidates=None, view=None):
        return plan(self.candidates if candidates is None else candidates, view or self.view, self.settings)

    def test_empty_candidates_have_typed_reason(self):
        self.assertEqual(self.decide(()).reasons, {'no_candidates':1})

    def test_online_business_outcome_from_measured_inputs(self):
        result = self.decide()
        self.assertEqual(result.status, 'lift_ready')
        self.assertTrue(result.lines)
        supplied = {item.platform_code:item.entry.platforms for item in self.candidates}
        self.assertTrue(all(0 < item.quantity <= supplied[item.candidate.platform_code] for item in result.lines))

    def test_optional_order_is_deterministic(self):
        result = self.decide()
        backwards = self.decide(tuple(reversed(self.candidates)))
        self.assertEqual(backwards, result)

    def test_display_budget_caps_recommendations(self):
        result = self.decide(view=replace(self.view,limit=1))
        self.assertLessEqual(len(result.lines),1)

    def test_domain_edge_changes_actual_recommendation(self):
        changed = tuple(replace(item,entry=replace(item.entry,rental_until=self.view.at+120)) for item in self.candidates)
        self.assertEqual(self.decide(changed).status,'no_installation_window')
        self.assertEqual(self.decide(changed).reasons,{'setup_or_capacity':3})

    def test_explanation_tracks_the_returned_items(self):
        result = self.decide()
        documents = result.describe()['items']
        observed = {item.platform_code:item.feature.value for item in self.candidates}
        for item in documents:
            self.assertEqual(item['signals']['value'], observed[item['identifier']])
            self.assertTrue(item['reason'])
