from dataclasses import dataclass

from ..storage import Problem, as_object, key, many, number, whole


@dataclass(frozen=True)
class InspectionGuardGate:
    selector: str
    subject: str
    kind: str
    rental_from: int
    rental_until: int
    reason: str

    @classmethod
    def read(cls, raw):
        plant_register_row = as_object(raw, 'restriction')
        selector = plant_register_row.get('selector')
        kind = plant_register_row.get('kind')
        if selector not in ('identifier', 'source', 'district', 'category', 'audience'):
            raise Problem('unknown_selector', 'restriction selector is not recognized')
        if (kind not in ('suspend', 'allow') or (selector == 'audience') != (kind == 'allow')):
            raise Problem('unknown_rule', 'allow rules require audience and suspension requires a catalog selector')
        opens = whole(plant_register_row.get('opens'), 'opens')
        closes = whole(plant_register_row.get('closes'), 'closes')
        if opens >= closes:
            raise Problem('invalid_window', 'restriction must have a positive interval')
        return cls(selector, key(plant_register_row.get('subject'), 'subject'), kind, opens, closes,
                   key(plant_register_row.get('reason'), 'reason'))


@dataclass(frozen=True)
class InspectionGuardDemand:
    venue_sector: str | None
    placement_kind: str | None
    amount: int
    platform_rise_cm: float | None
    actor: str

    @classmethod
    def read(cls, raw, technician):
        district = key(raw['district'], 'district') if 'district' in raw else None
        category = key(raw['category'], 'category') if 'category' in raw else None
        amount = whole(raw.get('amount', 1), 'amount', 1, 100_000)
        measure = number(raw['rise_cm'], 'rise_cm') if 'rise_cm' in raw else None
        return cls(district, category, amount, measure, technician)


@dataclass(frozen=True)
class InspectionGuardReview:
    accepted: tuple
    reasons: dict[str, int]
    edition: dict
