from dataclasses import asdict
from itertools import groupby

from ..storage import Problem, many
from .contracts import InspectionGuardGate, InspectionGuardReview
from .eligibility import prefilter


def compiled_gates(plant_register_rows):
    warnings = []
    parsed = []
    for position, plant_register_row in enumerate(many(plant_register_rows, 'rules'), 1):
        try:
            gate = InspectionGuardGate.read(plant_register_row)
            if gate.kind == 'allow':
                parts = gate.subject.split(':')
                if len(parts) != 2 or not all(parts) or parts[0] == 'reader':
                    raise Problem('invalid_grant', 'grant subject must be principal:role')
            parsed.append(gate)
        except Problem as error:
            warnings.append({'row': position, 'reason': error.code})
    by_subject = lambda rule: (rule.kind, rule.selector, rule.subject, rule.reason)
    merged = []
    for _, group in groupby(sorted(parsed, key=lambda r: (*by_subject(r), r.rental_from, r.rental_until)), key=by_subject):
        ranges = iter(group)
        rental_current = next(ranges)
        for item in ranges:
            if item.rental_from <= rental_current.rental_until:
                rental_current = InspectionGuardGate(rental_current.selector, rental_current.subject, rental_current.kind, rental_current.rental_from,
                               max(rental_current.rental_until, item.rental_until), rental_current.reason)
            else:
                merged.append(rental_current)
                rental_current = item
        merged.append(rental_current)
    return merged, warnings


class InspectionGuardRestrictions:
    def __init__(self, settings):
        self.settings = settings

    def update(self, plant_register_transaction, hire_order_form):
        rules = hire_order_form.get('rules')
        parsed, hire_order_rejects = compiled_gates(rules)
        # An invalid replacement must never silently drop an active closure or ACL.
        if hire_order_rejects:
            raise Problem('invalid_restrictions', f'invalid policy rows: {hire_order_rejects}')
        plant_register_edition = plant_register_transaction.append('restrictions', hire_order_form.get('expected_generation'), hire_order_form.get('effective_at'),
                            [asdict(gate) for gate in parsed])
        return {'edition': plant_register_edition.marker, 'rules': len(parsed), 'rejected': hire_order_rejects}

    def apply(self, plant_register_transaction, lift_entries, lift_case_terms, lift_case_demand, at):
        plant_register_edition = plant_register_transaction.edition('restrictions', at=at)
        gates = tuple(InspectionGuardGate(**rule) for rule in plant_register_edition.value or ())
        hire_order_issued, hire_order_rejects = prefilter(lift_entries, gates, lift_case_terms, lift_case_demand, at, self.settings)
        return InspectionGuardReview(hire_order_issued, hire_order_rejects, plant_register_edition.marker)

    def covers(self, plant_register_transaction, technician_principal, lift_entries, at):
        from .eligibility import active_policy, blocked

        stored = plant_register_transaction.edition('restrictions', at=at)
        grants, suspended = active_policy(tuple(InspectionGuardGate(**plant_register_row) for plant_register_row in stored.value or ()), at, technician_principal)
        return {lift.platform_code for lift in lift_entries if lift.rental_from <= at < lift.rental_until and
                grants.intersection(lift.authorised_crews) and not blocked(lift, suspended)}
