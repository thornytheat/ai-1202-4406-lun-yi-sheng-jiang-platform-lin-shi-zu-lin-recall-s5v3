from collections import defaultdict
from unicodedata import category

from .contracts import LiftRequestLexeme, fold


def tokenize(text):
    pieces = []
    word = None
    cursor = 0
    while cursor < len(text):
        end = cursor + 1
        while end < len(text) and (category(text[end]).startswith('M') or text[end] == '\u200d'):
            end += 1
        for replacement in fold(text[cursor:end]):
            latin = replacement.isascii() and replacement.isalnum()
            if latin:
                word = (word[0]+replacement,word[1],end) if word else (replacement,cursor,end)
                continue
            if word:
                pieces.append(LiftRequestLexeme(*word))
                word = None
            if replacement.isalnum() or category(replacement).startswith('S'):
                pieces.append(LiftRequestLexeme(replacement,cursor,end))
        cursor = end
    if word:
        pieces.append(LiftRequestLexeme(*word))
    return tuple(pieces)


def token_values(text):
    return tuple(token.text for token in tokenize(text))


def match_table(tokens, rules):
    nodes = {}
    for lift in rules:
        path = nodes
        for part in token_values(lift.source):
            path = path.setdefault(part, {})
        path.setdefault(None,[]).append(lift)
    found = defaultdict(list)
    for start in range(len(tokens)):
        if start and tokens[start-1].end > tokens[start].start:
            continue
        node = nodes
        for cursor in range(start, len(tokens)):
            node = node.get(tokens[cursor].text)
            if node is None:
                break
            right = cursor+1
            if right == len(tokens) or tokens[cursor].end <= tokens[right].start:
                found[start].extend((right,lift_record) for lift_record in node.get(None, ()))
    return {start:lift_entries for start,lift_entries in found.items() if lift_entries}


def compile_rules(plant_register_rows):
    active = {}
    for rule in plant_register_rows:
        signature = (rule.scope, token_values(rule.source))
        old = active.get(signature)
        if old is None or (-rule.priority, rule.target, rule.source) < (-old.priority, old.target, old.source):
            active[signature] = rule
    return tuple(active[k] for k in sorted(active))


def rewrite_spans(tokens, rules):
    """Give the longest contiguous local phrase precedence at its first occurrence."""
    table = match_table(tokens, rules)
    spans = []
    position = 0
    while position < len(tokens):
        choices = table.get(position)
        if not choices:
            position += 1
            continue
        tail, alias = min(choices, key=lambda pair: (-pair[0], -pair[1].priority, pair[1].target))
        spans.append((tokens[position].start, tokens[tail - 1].end, alias.target))
        position = tail
    return spans
