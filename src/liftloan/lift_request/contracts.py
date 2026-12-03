from dataclasses import dataclass
import unicodedata

from ..storage import Problem, key, whole


def fold(text):
    return unicodedata.normalize('NFKC', text).casefold()


@dataclass(frozen=True)
class LiftRequestLexeme:
    text: str
    start: int
    end: int


@dataclass(frozen=True)
class LiftRequestAlias:
    source: str
    target: str
    priority: int
    scope: str

    @classmethod
    def read(cls, hire_order_form):
        if not isinstance(hire_order_form, dict):
            raise Problem('invalid_alias', 'alias entries must be objects')
        source = ' '.join(fold(key(hire_order_form.get('source'), 'source')).split())
        lift_test_target = ' '.join(fold(key(hire_order_form.get('target'), 'target')).split())
        if source == lift_test_target:
            raise Problem('identity_alias', source)
        priority = whole(hire_order_form.get('priority', 0), 'priority', 0, 999)
        scope = key(hire_order_form.get('scope', '*'), 'scope')
        return cls(source, lift_test_target, priority, scope)


@dataclass(frozen=True)
class LiftRequestInquiry:
    text: str
    terms: tuple[str, ...]
    context_terms: tuple[str, ...]
    anchors: tuple[str, ...]
    excluded: tuple[str, ...]
    replacements: tuple[tuple[int, int, str], ...]
    edition: dict
    continuation: bool = False
