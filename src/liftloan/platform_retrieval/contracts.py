from dataclasses import dataclass, field
from math import isfinite


@dataclass(frozen=True)
class PlatformRetrievalMatch:
    platform_code: str
    strengths: tuple[tuple[str, float], ...]
    relevance: float
    coverage: float

    def describe(self):
        return {'relevance': round(self.relevance, 8), 'coverage': round(self.coverage, 6),
                'channels': {lift_name: round(elevation_value, 6) for lift_name, elevation_value in self.strengths}}


@dataclass(frozen=True)
class PlatformRetrievalRetrieval:
    matches: tuple[PlatformRetrievalMatch, ...]
    context_key: str
    channels: dict[str, int]
    reason: str | None
    diagnostics: dict = field(default_factory=dict)


def valid_scores(scores, lift_test_permitted):
    return {lift_reference: elevation_value for lift_reference, elevation_value in scores.items() if lift_reference in lift_test_permitted
            and isfinite(elevation_value) and elevation_value > 0}
