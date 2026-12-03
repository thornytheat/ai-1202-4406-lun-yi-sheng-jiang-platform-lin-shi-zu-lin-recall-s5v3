from dataclasses import asdict
import re

from ..storage import Problem, as_object, key, many
from .contracts import LiftRequestAlias, LiftRequestInquiry, fold
from .phrases import compile_rules, rewrite_spans, token_values, tokenize


MODEL = re.compile(r'(?<![a-z0-9])([a-z]{1,8}-[0-9]{1,12}[a-z]?)(?![a-z0-9])')
EXCLUDE = re.compile(r'-\"([^\"]+)\"')
REFERENCE_WORDS = ('它', '那个', '其材料', '上一个', '那条', 'that', 'those')


class LiftRequestRewriter:
    def update(self, journal, hire_order_form):
        rules = []
        hire_order_rejects = []
        for index, plant_register_row in enumerate(many(hire_order_form.get('entries'), 'entries')):
            try:
                alias = LiftRequestAlias.read(plant_register_row)
                if not token_values(alias.source) or not token_values(alias.target):
                    raise Problem('unsearchable_alias', alias.source)
                rules.append(alias)
            except Problem as error:
                hire_order_rejects.append({'row': index + 1, 'reason': error.code})
        if not rules:
            raise Problem('empty_lexicon', 'no usable rules were supplied')
        shape = [asdict(item) for item in compile_rules(rules)]
        plant_register_version = journal.append('lexicon', hire_order_form.get('expected_generation'), hire_order_form.get('effective_at'), shape)
        return {'edition': plant_register_version.marker, 'rejected': hire_order_rejects, 'rules': len(shape)}

    def prepare(self, journal, hire_order_form, at, memory=()):
        raw = key(hire_order_form.get('text'), 'text', 420)
        scope = key(hire_order_form.get('scope', '*'), 'scope')
        plant_register_edition = journal.edition('lexicon', at=at)
        # Scope-specific phrases take precedence over the global entry for the same phrase.
        rules = {}
        for rule in plant_register_edition.value or ():
            alias = LiftRequestAlias(**rule)
            if alias.scope not in (scope, '*'):
                continue
            signature = token_values(alias.source)
            if signature not in rules or alias.scope == scope:
                rules[signature] = alias
        excluded = tuple(sorted({fold(p) for p in EXCLUDE.findall(raw)}))
        raw = EXCLUDE.sub(lambda match: ' ' * len(match.group()), raw)
        anchors = tuple(dict.fromkeys(MODEL.findall(fold(raw))))
        tokens = tokenize(raw)
        spans = rewrite_spans(tokens, tuple(rules.values()))
        replacements = []
        rewritten = []
        offset = 0
        for left, right, lift_test_target in spans:
            if any(anchor in fold(raw[left:right]) for anchor in anchors):
                continue
            rewritten.append(raw[offset:left])
            rewritten.append(lift_test_target)
            replacements.append((left, right, lift_test_target))
            offset = right
        rewritten.append(raw[offset:])
        normalized = ''.join(rewritten)
        terms = token_values(normalized)
        if not terms:
            raise Problem('empty_query', 'at least one searchable term is required')
        using_context = bool(memory) and any(word in fold(raw) for word in REFERENCE_WORDS)
        context = tuple(dict.fromkeys(memory))[:32] if using_context else ()
        return LiftRequestInquiry(normalized, terms, context, anchors, excluded, tuple(replacements), plant_register_edition.marker, using_context)
