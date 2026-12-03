from dataclasses import dataclass, field


@dataclass(frozen=True)
class EquipmentMatchCandidate:
    entry: object
    match: object
    feature: object

    @property
    def platform_code(self):
        return self.entry.platform_code


@dataclass(frozen=True)
class EquipmentMatchLine:
    candidate: EquipmentMatchCandidate
    quantity: int
    reason: str

    def describe(self):
        lift_record = self.candidate.entry
        return {'identifier': lift_record.platform_code, 'title': lift_record.equipment_label, 'source': lift_record.source,
                'district': lift_record.venue_sector, 'category': lift_record.placement_kind, 'quantity': self.quantity,
                'reason': self.reason, 'capacity': lift_record.platforms, 'rise_cm': lift_record.platform_rise_cm,
                'until': lift_record.rental_until, 'signals': self.candidate.feature.describe(),
                'retrieval': self.candidate.match.describe()}


@dataclass(frozen=True)
class EquipmentMatchDecision:
    lines: tuple[EquipmentMatchLine, ...] = ()
    status: str = 'no_match'
    reasons: dict = field(default_factory=dict)
    details: dict = field(default_factory=dict)

    def describe(self):
        return {'status': self.status, 'items': [line.describe() for line in self.lines],
                'reason_counts': self.reasons, **self.details}


@dataclass(frozen=True)
class EquipmentMatchDecisionInput:
    query: object
    demand: object
    at: int
    limit: int
    subject: str
    as_of_receipt: str
    events: tuple[dict, ...]
    control: dict
    hold: dict | None = None
