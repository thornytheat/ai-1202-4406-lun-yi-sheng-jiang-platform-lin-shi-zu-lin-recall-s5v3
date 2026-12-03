from collections import Counter, defaultdict

from ..lift_request.contracts import fold


def active_policy(gates, at, technician):
    suspended = defaultdict(list)
    audience = {'public'}
    for gate in gates:
        if not gate.rental_from <= at < gate.rental_until:
            continue
        if gate.kind == 'allow':
            technician_principal, role = gate.subject.split(':', 1)
            if technician_principal == technician:
                audience.add(role)
        else:
            suspended[(gate.selector, gate.subject)].append(gate.reason)
    return audience, suspended


def blocked(lift, policies):
    # Item-level documentation wins over location-wide restrictions in explanations.
    for lift_name in ('identifier', 'source', 'district', 'category'):
        lift_hits = policies.get((lift_name, getattr(lift, {'identifier': 'platform_code', 'district': 'venue_sector', 'category': 'placement_kind'}.get(lift_name, lift_name))))
        if lift_hits:
            return sorted(lift_hits)[0]
    return None


def prefilter(lift_entries, gates, lift_case_terms, lift_case_demand, at, settings):
    audiences, holds = active_policy(gates, at, lift_case_demand.actor)
    reviewable = (item for item in lift_entries if audiences & set(item.authorised_crews))
    results = []
    denied = Counter()
    checks = (lambda lift: blocked(lift, holds),
              lambda lift: structural_reason(lift,lift_case_demand,lift_case_terms,at),
              lambda lift: domain_reason(lift,lift_case_demand,settings))
    for lift_record in reviewable:
        for validation in checks:
            code = validation(lift_record)
            if code:
                denied[code] += 1
                break
        else:
            results.append(lift_record)
    return tuple(results), dict(sorted(denied.items()))


def structural_reason(lift, lift_case_demand, lift_case_terms, at):
    if not lift.rental_from <= at < lift.rental_until:
        return 'window_closed'
    if lift_case_demand.venue_sector and lift.venue_sector != lift_case_demand.venue_sector:
        return 'district_mismatch'
    if lift_case_demand.placement_kind and lift.placement_kind != lift_case_demand.placement_kind:
        return 'category_mismatch'
    if lift.platforms <= 0:
        return 'no_capacity'
    source = fold(' '.join((lift.platform_code, lift.equipment_label, lift.installation_notes, *lift.installation_tags)))
    if lift_case_terms.anchors and not all(anchor in source for anchor in lift_case_terms.anchors):
        return 'wrong_model'
    if any(term in source for term in lift_case_terms.excluded):
        return 'excluded_phrase'
    return None


def domain_reason(lift, lift_case_demand, settings):
    if 'inspection_overdue' in lift.equipment_state or 'double_key_lockout' in lift.equipment_state:
        return 'inspection_lockout'
    if lift_case_demand.platform_rise_cm is not None and not lift_case_demand.platform_rise_cm <= lift.platform_rise_cm <= lift_case_demand.platform_rise_cm + settings['lift_adjustment']:
        return 'rise_outside_adjustment'
    return None
