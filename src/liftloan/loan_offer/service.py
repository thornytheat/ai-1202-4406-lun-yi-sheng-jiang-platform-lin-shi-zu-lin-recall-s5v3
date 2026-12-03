import json

from ..storage import Problem, encoded, fingerprint
from .audit import action_signature, assemble, event_target, occurrences, outcome_view, verified
from .contracts import LoanOfferAction


class LoanOfferReceipts:
    def __init__(self, settings):
        self.settings = settings

    def request_key(self, lift_case):
        # An omitted time stays absent from the retry signature.
        return fingerprint(lift_case)

    def cached(self, plant_register_transaction, technician, request_id, digest, editions):
        plant_register_previous = plant_register_transaction.receipt(technician, request_id)
        if plant_register_previous is None:
            return None
        token, fitting_result = plant_register_previous
        if digest != token:
            raise Problem('request_conflict', 'same request_id with different parameters', 409)
        return verified(fitting_result, editions)

    def retrieve(self, plant_register_transaction, technician, request_id, editions):
        stored = plant_register_transaction.receipt(technician, request_id)
        if stored is None:
            raise Problem('receipt_missing', 'no receipt for the current reader', 404)
        return verified(stored[1], editions)

    def write(self, plant_register_transaction, technician, lift_case, digest, lift_case_terms, lift_hits, installation_review, hire_order, binding):
        fitting_result = assemble(lift_case, lift_case_terms, lift_hits, installation_review, hire_order, binding, outcome_view)
        plant_register_transaction.save_receipt(technician, lift_case['request_id'], digest, fitting_result)
        return json.loads(encoded(fitting_result))

    def recheck(self, plant_register_transaction, fitting_result, technician, now, plant_register, installation_constraints):
        saved = {line['identifier'] for line in fitting_result['lift_packages']}
        if not saved:
            return fitting_result
        generation = fitting_result['binding']['query_editions']['catalog']['generation']
        published, current_entries = plant_register.at(plant_register_transaction, now)
        if generation != published['generation'] and not self.settings['citations']:
            current_entries = plant_register.at(plant_register_transaction, fitting_result['as_of'])[1]
        targets = tuple(lift for lift in current_entries if lift.platform_code in saved)
        lift_test_permitted = installation_constraints.covers(plant_register_transaction, technician, targets, now)
        if saved != lift_test_permitted:
            raise Problem('eligibility_changed', 'cited or selected entries are no longer available', 409)
        return fitting_result

    def history(self, plant_register_transaction, technician, subject, at):
        return occurrences(plant_register_transaction, technician, subject, at, self.settings['event_horizon'], self.settings['actions'],
                           self.settings['shared_history'])

    def feedback(self, plant_register_transaction, technician, raw, time, editions, recheck):
        action = LoanOfferAction.read(raw)
        if self.settings['shared_history'] and technician not in self.settings['feedback_authorities']:
            raise Problem('feedback_authority_required', 'shared attendance requires staff', 403)
        if action.kind not in self.settings['actions']:
            raise Problem('unknown_feedback', action.kind)
        signature = action_signature(action)
        plant_register_previous = plant_register_transaction.action(technician, action.action_id)
        if plant_register_previous is not None:
            if json.loads(plant_register_previous['extra'])['signature'] != signature:
                raise Problem('action_conflict', action.action_id, 409)
            return {'action_id': action.action_id, 'recorded_at': plant_register_previous['happened'], 'duplicate': True}
        answer = recheck(self.retrieve(plant_register_transaction, technician, action.request_id, editions))
        if time < answer['as_of']:
            raise Problem('early_feedback', 'feedback cannot precede the decision')
        lift_test_target = event_target(answer, action.item_id, action.kind)
        routing = answer['details'].get('routing', {})
        plant_register_transaction.save_action(technician, action.action_id, action.request_id, lift_test_target, action.kind, time,
                       {'signature': signature, 'subject': answer['subject'], 'note': action.note,
                        'variant': routing.get('variant'), 'experiment': routing.get('name')})
        return {'action_id': action.action_id, 'recorded_at': time, 'duplicate': False}
