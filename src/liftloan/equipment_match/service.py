from math import isfinite

from ..storage import Problem
from .contracts import EquipmentMatchCandidate, EquipmentMatchDecisionInput
from .selection import explain, plan


class EquipmentMatchDeskDecision:
    def __init__(self, settings):
        self.settings = settings

    def choose(self, lift_entries, lift_hits, elevation_signals, inquiry, lift_case_demand, lift_case, at, platform_events, control=None, hold=None):
        by_identifier = {lift.platform_code: lift for lift in lift_entries}
        lift_candidates = []
        for match in lift_hits:
            item = by_identifier.get(match.platform_code)
            elevation_feature = elevation_signals.get(match.platform_code)
            if item is None or elevation_feature is None:
                raise Problem('candidate_context_changed', 'inconsistent catalog, retrieval or feature input', 409)
            lift_candidates.append(EquipmentMatchCandidate(item, match, elevation_feature))
        environment = EquipmentMatchDecisionInput(inquiry, lift_case_demand, at, lift_case['limit'], lift_case['subject'],
                                    lift_case['request_id'], tuple(platform_events), control or {}, hold)
        hire_order_selection = plan(tuple(lift_candidates), environment, self.settings)
        self.validate(hire_order_selection, by_identifier, environment)
        hire_order_selection.details['allocation_notes'] = explain(hire_order_selection, lift_candidates, environment)
        return hire_order_selection

    def validate(self, plan_result, indexed, lift_case):
        accepted = set()
        if len(plan_result.lines) > lift_case.limit:
            raise Problem('invalid_selection_count','exceeds publication window',409)
        total = 0
        for proposal in plan_result.lines:
            lift_ref = proposal.candidate.platform_code
            lift = indexed[lift_ref]
            if lift_ref in accepted:
                raise Problem('invalid_selection_count','duplicate proposal',409)
            if not isfinite(proposal.candidate.feature.value) or proposal.quantity not in range(1,lift.platforms+1):
                raise Problem('invalid_selection_quantity','proposal outside compatible capacity',409)
            total += proposal.quantity
            accepted.add(lift_ref)
        if self.settings.get('collective_amount') and total > lift_case.demand.amount:
            raise Problem('invalid_selection_quantity','over-allocation',409)
        self.verify_evidence(plan_result,indexed)

    def verify_evidence(self, plan_result, indexed):
        identifiers = [line.candidate.platform_code for line in plan_result.lines]
        if not self.settings['citations']:
            return
        source_ids = []
        for span in plan_result.details.get('citations', ()):
            lift_ref = span['identifier']
            lift = indexed.get(lift_ref)
            if lift is None or lift.installation_notes[span['start']:span['end']] != span['quote']:
                raise Problem('citation_changed', 'citation no longer maps to its exact source', 409)
            source_ids.append(lift_ref)
        if source_ids != identifiers:
            raise Problem('citation_missing', 'every answer must have the matching source span', 409)
