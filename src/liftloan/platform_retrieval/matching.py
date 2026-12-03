from collections import Counter, defaultdict
from math import log1p

from ..lift_request.contracts import fold
from ..lift_request.service import token_values


def reversed_fields(lift_entries):
    terms = defaultdict(dict)
    population = {}
    for item in lift_entries:
        vector = Counter(token_values(item.installation_notes))
        for label in (item.equipment_label, item.equipment_label, *item.installation_tags):
            vector.update(token_values(label))
        population[item.platform_code] = sum(vector.values())
        for label, frequency in vector.items():
            terms[label][item.platform_code] = frequency
    return dict(terms), population


def lexical(postings, lengths, terms):
    from math import fsum, log, sqrt

    if not lengths:
        return {}
    signal = {term: 1 + log((1 + len(lengths))/(1 + len(hits))) for term, hits in postings.items()}
    norms = defaultdict(list)
    for term, documents in postings.items():
        for label, count in documents.items():
            norms[label].append(((1 + log(count)) * signal[term]) ** 2)
    weights = Counter(terms)
    wanted = {term: (1 + log(count)) * signal.get(term, 1 + log(1 + len(lengths)))
              for term, count in weights.items()}
    query_norm = sqrt(fsum(weight * weight for weight in wanted.values()))
    arrivals = defaultdict(list)
    for term, asked in sorted(wanted.items()):
        for identity, count in postings.get(term, {}).items():
            arrivals[identity].append((1 + log(count)) * signal[term] * asked)
    return {identity: fsum(lift_entries)/(query_norm * sqrt(fsum(norms[identity]))) for identity, lift_entries in arrivals.items()}


def fractions(postings, terms, identifiers):
    term_set = set(terms)
    if not term_set:
        return {}
    hits = Counter(lift_reference for word in term_set for lift_reference in postings.get(word, {}))
    return {lift_reference: hits[lift_reference] / len(term_set) for lift_reference in identifiers}


def fused(channels, lift_test_permitted, base, limit):
    from .contracts import valid_scores

    joined = defaultdict(dict)
    for lift_name, values in channels.items():
        usable = valid_scores(values, lift_test_permitted)
        groups = defaultdict(list)
        for label, score in usable.items():
            groups[score].append(label)
        visited = 0
        for strength in sorted(groups, reverse=True):
            if visited >= limit:
                break
            bucket = groups[strength]
            weight = 1.0 / (base + visited + 1)
            for label in sorted(bucket):
                joined[label][lift_name] = weight
            visited += len(bucket)
    return joined


def secondary(lift_case_terms, lift_entries, cue):
    def chargrams(text):
        characters = ''.join(token_values(text))
        if len(characters) < 3:
            return {characters} if characters else set()
        return {characters[i:i+3] for i in range(len(characters)-2)}

    wanted = chargrams(lift_case_terms.text)
    if not wanted:
        return {}
    scores = {}
    for lift in lift_entries:
        options = [chargrams(title) for title in (lift.equipment_label, *lift.installation_tags)]
        similarity = max((2 * len(option & wanted) / (len(option) + len(wanted)) for option in options), default=0)
        if similarity >= 0.16:
            scores[lift.platform_code] = similarity
    return scores

from functools import lru_cache


@lru_cache(maxsize=8)
def prepared(lift_entries, edition_key):
    return reversed_fields(lift_entries)


def channel_counts(by_identifier, flags):
    totals = dict.fromkeys(flags, 0)
    for votes in by_identifier.values():
        for channel in votes:
            totals[channel] += 1
    return totals


def inspect(lift_case_terms, index, lift_ranked, documents):
    fleet = {plant_register_row.platform_code:plant_register_row for plant_register_row in documents}
    examples = [fleet[match.platform_code] for match in lift_ranked]
    heights = sorted({round(lift_record.platform_rise_cm,2) for lift_record in examples})
    in_service = Counter(len(lift_record.equipment_state) for lift_record in examples)
    return {'known_rise_cm':heights,'platforms_without_adapters':in_service[0],
            'installation_partners':sorted({lift_record.mounting_partner for lift_record in examples})}

def hit_spans(documents, lift_ranked, cue):
    # Show original title intervals without disclosing any text from hidden documents.
    from ..lift_request.service import tokenize

    by_ref = {plant_register_edition.platform_code:plant_register_edition for plant_register_edition in documents}
    words = set(cue)
    fitting_result = {}
    for hit in lift_ranked:
        title = by_ref[hit.platform_code].equipment_label
        material = {}
        for occurrence in tokenize(title):
            if occurrence.text not in words:
                continue
            interval = occurrence.start, occurrence.end
            material[interval] = title[interval[0]:interval[1]]
            if len(material) == 8:
                break
        if material:
            fitting_result[hit.platform_code] = [{'start':left,'end':right,'text':text}
                                      for (left,right),text in sorted(material.items())]
    return fitting_result
