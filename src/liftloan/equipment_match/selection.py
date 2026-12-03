from collections import Counter
from dataclasses import replace
from itertools import groupby
from math import log1p

from ..setup_estimates.contracts import SetupEstimatesFeature
from .contracts import EquipmentMatchDecision, EquipmentMatchLine


def ordered(lift_candidates, penalty):
    return sorted(lift_candidates, key=lambda item: (*penalty(item), -item.match.relevance, item.platform_code))


def allocate(lift_candidates, limit, amount, reason):
    remaining = amount
    accepted = []
    for lift_candidate in lift_candidates:
        allocated = min(remaining, lift_candidate.entry.platforms)
        if allocated > 0:
            accepted.append(EquipmentMatchLine(lift_candidate, allocated, reason))
            remaining -= allocated
        if remaining == 0 or len(accepted) == limit:
            break
    return tuple(accepted), remaining


def placed(venue_records, limit, quantity, why):
    return tuple(EquipmentMatchLine(item, quantity, why) for item in venue_records[:limit])


def diversify(venue_records, limit, per_group, attribute, penalty):
    remaining = list(venue_records)
    used = Counter()
    hire_order_issued = []
    while remaining and len(hire_order_issued) < limit:
        valid = [item for item in remaining if used[getattr(item.entry, attribute)] < per_group]
        if not valid:
            break
        choice = min(valid, key=lambda c: (*penalty(c, used[getattr(c.entry, attribute)]),
                                           -c.match.relevance, c.platform_code))
        used[getattr(choice.entry, attribute)] += 1
        remaining.remove(choice)
        hire_order_issued.append(choice)
    return hire_order_issued, dict(used)


def baseline_candidate(lift_candidate):
    entry = lift_candidate.entry
    feature = SetupEstimatesFeature(entry.planned_install_minutes, 'baseline', None,
                                    'catalog_fallback_hold')
    return replace(lift_candidate, feature=feature)


def plan(lift_candidates, view, settings):
    if view.hold is None:
        if not lift_candidates:
            return EquipmentMatchDecision(reasons={'no_candidates': 1})
        return decide(lift_candidates, view, settings)
    hold = dict(view.hold)
    if hold['status'] == 'batch_held':
        # An adjudged whole-batch suspension blocks every package, regardless
        # of relevance or measured signals; the receipt carries the real scope.
        return EquipmentMatchDecision((), 'batch_held',
                    reasons={'batch_held': len(lift_candidates)},
                    details={'hold_decision': hold})
    # The seal scope is unclear and post-reassignment readings are missing: the
    # desk issues against catalog fallback minutes only, never live trial data.
    fallback_candidates = tuple(baseline_candidate(item) for item in lift_candidates)
    hold['issued_identifiers'] = sorted(item.platform_code for item in fallback_candidates)
    decision = decide(fallback_candidates, view, settings)
    decision.details['hold_decision'] = hold
    return decision


def decide(lift_candidates, view, settings):
    lift_test_target = view.demand.platform_rise_cm or 0
    viable = [item for item in lift_candidates if item.entry.platforms >= view.demand.amount
              and view.at + item.feature.value * 60 < item.entry.rental_until]
    hire_order_chosen = ordered(viable, lambda item: (item.entry.platform_rise_cm - lift_test_target, item.feature.value, -item.entry.inspection_grade))
    offers = placed(hire_order_chosen, view.limit, view.demand.amount, 'installable_before_access')
    return EquipmentMatchDecision(offers, 'lift_ready' if offers else 'no_installation_window',
                    reasons={'setup_or_capacity': len(lift_candidates) - len(viable)},
                    details={'install_minutes': {line.candidate.platform_code: line.candidate.feature.value for line in offers}})


def explain(plan, lift_candidates, view):
    rechecked = []
    for plant_register_row in plan.lines:
        choice = plant_register_row.candidate
        maximum = choice.entry.rental_until-view.at
        schedule = int(maximum - choice.feature.value * 60)
        rechecked.append({'identifier':choice.platform_code,'remaining_setup_buffer':schedule,
                          'fits_lift_request':choice.entry.platform_rise_cm >= (view.demand.platform_rise_cm or 0)})
    return {'install_checks':rechecked,'lift_count_before_forecast':len(lift_candidates)}
