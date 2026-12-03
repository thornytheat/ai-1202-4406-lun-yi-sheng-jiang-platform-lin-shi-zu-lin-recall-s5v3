from dataclasses import replace
from time import time

from .storage import LoanLedger, Problem, as_object, fingerprint, key, number, whole
from .lift_request.service import LiftRequestRewriter
from .fleet_register.service import FleetRegisterCatalog
from .inspection_guard.contracts import InspectionGuardDemand
from .inspection_guard.service import InspectionGuardRestrictions
from .platform_retrieval.service import PlatformRetrievalFinder
from .setup_estimates.service import SetupEstimatesObservations, freshness, selection_counts
from .equipment_match.service import EquipmentMatchDeskDecision
from .loan_offer.contracts import LoanOfferBinding
from .loan_offer.service import LoanOfferReceipts



class LoanDesk:
    def __init__(self, path, settings, clock=None):
        self.clock = clock or (lambda: int(time()))
        self.settings = settings
        self.ledger = LoanLedger(path)
        self.rewrite = LiftRequestRewriter()
        self.catalog = FleetRegisterCatalog()
        self.policies = InspectionGuardRestrictions(settings)
        self.finder = PlatformRetrievalFinder(settings)
        self.features = SetupEstimatesObservations(settings)
        self.decider = EquipmentMatchDeskDecision(settings)
        self.receipts = LoanOfferReceipts(settings)
        self.experiments = None
        self.commands = {'stage': self.catalog.stage, 'publish': self.catalog.publish, 'restore': self.catalog.restore,
                         'lexicon': self.rewrite.update, 'restrictions': self.policies.update,
                         'observations': self.features.append}
        self.streams = ['catalog', 'lexicon', 'restrictions', 'observations']
        if self.experiments is not None:
            self.streams.append('experiments')
            self.commands['experiment'] = self.experiments.update

    def manage(self, action, hire_order_form):
        installation_endpoint = self.commands.get(action)
        if installation_endpoint is None:
            raise Problem('operation_missing', action, 404)
        with self.ledger.transaction(writing=True) as plant_register_transaction:
            return installation_endpoint(plant_register_transaction, as_object(hire_order_form, 'administrative document'))

    def editions(self):
        with self.ledger.transaction() as plant_register_transaction:
            now = self.clock()
            return {lift_name: {'active': plant_register_transaction.edition(lift_name, at=now).marker, 'head': plant_register_transaction.edition(lift_name).marker}
                    for lift_name in self.streams}

    def _live(self, plant_register_transaction, now):
        live = {lift_name: plant_register_transaction.edition(lift_name, at=now).marker for lift_name in self.streams}
        return live | {'settings': fingerprint(self.settings)}

    def _request(self, hire_order_form, now):
        plant_register_data = as_object(hire_order_form, 'query')
        lift_test_permitted = {'text', 'scope', 'request_id', 'subject', 'at', 'amount', 'limit', 'district', 'category',
                   'rise_cm', 'from_request', 'experiment'}
        unknown = sorted(plant_register_data.keys() - lift_test_permitted)
        if unknown:
            raise Problem('unrecognized_query_field', ', '.join(unknown))
        fitting_result = {lift_name: key(plant_register_data[lift_name], lift_name) for lift_name in ('scope', 'district', 'category', 'from_request', 'experiment') if lift_name in plant_register_data}
        fitting_result['request_id'] = key(plant_register_data.get('request_id'), 'request_id')
        fitting_result['subject'] = key(plant_register_data.get('subject', fitting_result['request_id']), 'subject')
        fitting_result['text'] = key(plant_register_data.get('text'), 'text', 420)
        fitting_result['limit'] = whole(plant_register_data.get('limit', 4), 'limit', 1, self.settings['display_limit'])
        fitting_result['amount'] = whole(plant_register_data.get('amount', 1), 'amount', 1, self.settings['max_request'])
        if 'rise_cm' in plant_register_data:
            fitting_result['rise_cm'] = number(plant_register_data['rise_cm'], 'rise_cm')
        if 'at' in plant_register_data:
            fitting_result['at'] = whole(plant_register_data['at'], 'at', high=now)
        return fitting_result

    def search(self, hire_order_form, technician):
        technician = key(technician, 'actor')
        with self.ledger.transaction(writing=True) as plant_register_transaction:
            now = self.clock()
            lift_case = self._request(hire_order_form, now)
            digest = self.receipts.request_key(lift_case)
            lift_case.setdefault('at', now)
            live = self._live(plant_register_transaction, now)
            existing = self.receipts.cached(plant_register_transaction, technician, lift_case['request_id'], digest, live)
            if existing is not None:
                return self.receipts.recheck(plant_register_transaction, existing, technician, now, self.catalog, self.policies)
            return self.execute(plant_register_transaction, technician, lift_case, now, live, digest)

    def candidates_at(self, plant_register_transaction, lift_case_demand, as_of, now):
        plant_register_version, lift_entries = self.catalog.at(plant_register_transaction, as_of)
        if as_of != now:
            # Grant history is usable only when the principal still has access.
            permitted = self.policies.covers(plant_register_transaction, lift_case_demand.actor, lift_entries, now)
            lift_entries = tuple(item for item in lift_entries if item.platform_code in permitted)
            if self.settings['citations']:
                rental_current = {item.platform_code: item for item in self.catalog.at(plant_register_transaction, now)[1]}
                lift_entries = tuple(item for item in lift_entries if rental_current.get(item.platform_code) == item)
        return plant_register_version, lift_entries

    def execute(self, sql, user, inquiry, wall_time, authority, signature):
        at = inquiry['at']
        lift_case = InspectionGuardDemand.read(inquiry,user)
        base, documents = self.candidates_at(sql,lift_case,at,wall_time)
        context = ()
        reference = inquiry.get('from_request')
        if reference:
            saved = self.receipts.retrieve(sql,user,reference,authority)
            if saved['subject'] != inquiry['subject'] or saved['as_of'] > at:
                raise Problem('invalid_conversation','prior receipt is not in this decision history',409)
            context = self.receipts.recheck(sql,saved,user,wall_time,self.catalog,self.policies)['context_terms']
        words = self.rewrite.prepare(sql,inquiry,at,context)
        eligible = self.policies.apply(sql,documents,words,lift_case,at)
        elevation_observed = {'catalog':base,'lexicon':words.edition,'restrictions':eligible.edition}
        combined = self.finder.search(words,eligible.accepted,elevation_observed)
        as_index = {lift_record.platform_code:lift_record for lift_record in eligible.accepted}
        shortlist = [as_index[item.platform_code] for item in combined.matches]
        elevation_observed['observations'], contextual = self.features.at(sql,shortlist,at)
        offered = self.decide_live(sql, lift_case, inquiry, authority, elevation_observed, wall_time, words, combined, shortlist, contextual)
        proof = LoanOfferBinding(elevation_observed,authority,combined.context_key)
        return self.receipts.write(sql,user,inquiry,signature,words,combined,eligible,offered,proof)

    def decide_live(self, plant_register_transaction, lift_case_demand, lift_case, live, revisions, now, words, recall, lift_entries, values):
        when = lift_case['at']
        platform_events = self.receipts.history(plant_register_transaction, lift_case_demand.actor, lift_case['subject'], when)
        trial = self.experiments
        control = trial.assignment(plant_register_transaction, lift_case, lift_case_demand, when, now) if trial else None
        hold = self._hold_decision(plant_register_transaction, when, lift_entries, values)
        picked = self.decider.choose(lift_entries,recall.matches,values,words,lift_case_demand,lift_case,when,platform_events,control,hold)
        if trial and picked.lines:
            revisions['experiments'] = live['experiments']
            trial.log_display(plant_register_transaction,control,picked.details['routing'],now)
        picked.details['signal_summary'] = selection_counts(values)
        picked.details['signal_freshness'] = freshness(values,self.settings['feature_ttl'])
        return picked

    def _hold_decision(self, plant_register_transaction, at, lift_entries, values):
        from .inspection_guard.contracts import InspectionGuardGate
        from .inspection_guard.eligibility import batch_hold_decision

        edition = plant_register_transaction.edition('restrictions', at=at)
        gates = tuple(InspectionGuardGate(**rule) for rule in edition.value or ())
        return batch_hold_decision(gates, at, lift_entries, values, self.settings)

    def receipt(self, technician, request_id):
        with self.ledger.transaction() as plant_register_transaction:
            now = self.clock()
            fitting_result = self.receipts.retrieve(plant_register_transaction, technician, key(request_id, 'request_id'), self._live(plant_register_transaction, now))
            return self.receipts.recheck(plant_register_transaction, fitting_result, technician, now, self.catalog, self.policies)

    def feedback(self, technician, hire_order_form):
        with self.ledger.transaction(writing=True) as plant_register_transaction:
            now = self.clock()
            return self.receipts.feedback(plant_register_transaction, technician, hire_order_form, now, self._live(plant_register_transaction, now),
                                          lambda fitting_result: self.receipts.recheck(plant_register_transaction, fitting_result, technician, now, self.catalog, self.policies))
