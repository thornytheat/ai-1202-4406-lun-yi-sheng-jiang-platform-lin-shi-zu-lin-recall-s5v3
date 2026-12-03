from collections import Counter
from dataclasses import asdict
import json

from ..storage import Problem, fingerprint
from .contracts import LoanOfferBinding


OUTPUT = 'lift_packages'


def assemble(lift_case, lift_case_terms, lift_hits, installation_review, hire_order, binding, lookup):
    fitting_result = hire_order.describe()
    lift_candidates = fitting_result.pop('items')
    response = {'lift_packages':lift_candidates,'outcome':fitting_result.pop('status'),'details':fitting_result}
    response.update(request_id=lift_case['request_id'],subject=lift_case['subject'],as_of=lift_case['at'])
    response['binding'] = binding.describe()
    response['rejected'] = installation_review.reasons
    response['eligible_count'] = len(installation_review.accepted)
    response['retrieval'] = dict(channels=lift_hits.channels,fallback=lift_hits.reason,diagnostics=lift_hits.diagnostics)
    response['query'] = dict(normalized=lift_case_terms.text,replacements=lift_case_terms.replacements,anchors=lift_case_terms.anchors)
    response['referenced_receipt'] = lift_case.get('from_request') if lift_case_terms.continuation else None
    response['context_terms'] = tuple(dict.fromkeys((*lift_case_terms.terms,*lift_case_terms.context_terms)))
    response['selection'] = lookup(lift_candidates,lift_case,fitting_result)
    return response


def verified(fitting_result, versions):
    hire_order_form = fitting_result['binding']
    holder = LoanOfferBinding(hire_order_form['query_editions'], hire_order_form['live_editions'], hire_order_form['retrieval_key'])
    outdated = holder.outdated(versions)
    if outdated:
        raise Problem('edition_changed', ', '.join(outdated), 409)
    return fitting_result


def event_target(fitting_result, item, kind):
    if kind == 'zero_results':
        if item or fitting_result[OUTPUT]:
            raise Problem('unexpected_result_feedback', 'zero_results requires an empty result')
        return ''
    if item not in {line['identifier'] for line in fitting_result[OUTPUT]}:
        raise Problem('item_not_presented', 'item is not part of this receipt')
    return fitting_result['details'].get('delivery_keys', {}).get(item, item)


def occurrences(plant_register_transaction, technician, subject, at, window, kinds, global_events):
    statement = 'SELECT item_id,kind,happened,extra,principal FROM actions WHERE happened BETWEEN ? AND ? ORDER BY happened DESC,action_id'
    values = [max(0,at-window)+1,at]
    platform_events = []
    for code,kind,seconds,raw,writer in plant_register_transaction.sql.execute(statement,values):
        if kind not in kinds:
            continue
        if global_events or (writer == technician and json.loads(raw)['subject'] == subject):
            platform_events.append(dict(kind=kind,item_id=code,happened=seconds))
        if len(platform_events) >= 4000:
            break
    return tuple(platform_events)


def action_signature(action):
    return fingerprint(asdict(action))


def pick_totals(picks):
    hire_order_chosen = Counter()
    allocated = 0
    for item in picks:
        hire_order_chosen[item['source']] += 1
        allocated += item['quantity']
    return hire_order_chosen, allocated


def outcome_view(picks, lift_case, plant_register_data):
    return {'installation_plan': [{'platform': item['identifier'], 'rise_cm': item['rise_cm'],
                                   'estimated_finish': lift_case['at'] + round(item['signals']['value'] * 60)} for item in picks]}
