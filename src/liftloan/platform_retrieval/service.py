from ..storage import fingerprint
from .contracts import PlatformRetrievalMatch, PlatformRetrievalRetrieval
from .matching import channel_counts, fractions, fused, hit_spans, inspect, lexical, prepared, secondary


class PlatformRetrievalFinder:
    def __init__(self, settings):
        self.settings = settings

    def search(self, lift_case_terms, lift_entries, versions):
        # The key describes the filtered index, not any hidden documents or other requests.
        cue = tuple(dict.fromkeys((*lift_case_terms.terms, *lift_case_terms.context_terms)))
        support = [lift.platform_code for lift in lift_entries]
        context = fingerprint({'query': cue, 'index_inputs': versions, 'eligible': sorted(support)})
        if not lift_entries:
            return PlatformRetrievalRetrieval((), context, {}, 'all_candidates_filtered')
        postings, lengths = prepared(tuple(lift_entries), fingerprint(versions))
        phrase = lexical(postings, lengths, cue)
        extra = secondary(lift_case_terms, lift_entries, cue)
        head = self.settings['per_channel']
        channels = {'terms': phrase, 'title_neighborhood': extra}
        if lift_case_terms.context_terms and not set(lift_case_terms.context_terms) <= set(lift_case_terms.terms):
            channels['prior_turn'] = lexical(postings, lengths, lift_case_terms.context_terms)
        return self.combine(channels, set(support), (postings,lengths), cue, context, head, lift_case_terms, lift_entries)

    def combine(self, channels, lift_test_permitted, index, cue, context, head, lift_case_terms, lift_entries):
        plant_register_rows = fused(channels, lift_test_permitted, self.settings['rrf_floor'], head)
        portion = fractions(index[0], cue, plant_register_rows)
        picks = []
        for lift_reference, values in plant_register_rows.items():
            relevance = sum(values[channel] * self.settings['weights'].get(channel, 1.0) for channel in values)
            picks.append(PlatformRetrievalMatch(lift_reference, tuple(sorted(values.items())), relevance, portion.get(lift_reference, 0.0)))
        picks.sort(key=lambda item: (-item.relevance, -item.coverage, item.platform_code))
        hire_order_issued = tuple(picks[:self.settings['candidate_limit']])
        counts = channel_counts(plant_register_rows, channels)
        return PlatformRetrievalRetrieval(hire_order_issued, context, counts, None if hire_order_issued else 'no_relevant_terms',
                         inspect(lift_case_terms,index,hire_order_issued,lift_entries) | {'title_matches':hit_spans(lift_entries,hire_order_issued,cue)})
