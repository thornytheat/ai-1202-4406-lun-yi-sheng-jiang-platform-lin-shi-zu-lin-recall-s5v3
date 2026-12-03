from dataclasses import dataclass

from ..storage import Problem, as_object, key, number, whole

LABEL = 'setup_minutes'
CURRENT = 'min'
LEGACY = 's'


@dataclass(frozen=True)
class SetupEstimatesObservation:
    platform_code: str
    sampled: int
    received: int
    schema: int
    unit: str
    value: float
    origin: str
    config_revision: int = 1

    @classmethod
    def read(cls, raw):
        plant_register_row = as_object(raw, 'observation')
        if plant_register_row.get('field') != LABEL:
            raise Problem('unknown_feature', LABEL)
        sampled = whole(plant_register_row.get('sampled'), 'sampled')
        received = whole(plant_register_row.get('received'), 'received')
        if received < sampled:
            raise Problem('observation_clock_order', 'received before sampling')
        unit = key(plant_register_row.get('unit'), 'unit')
        schema = whole(plant_register_row.get('schema'), 'schema', 1, 100)
        elevation_value = number(plant_register_row.get('value'), 'value')
        return cls(key(plant_register_row.get('identifier'), 'identifier'), sampled, received,
                   schema, unit, elevation_value, key(plant_register_row.get('origin'), 'origin'),
                   whole(plant_register_row.get('config_revision', 1), 'config_revision', 1, 1_000_000))

    @property
    def unique_key(self):
        return self.platform_code, self.sampled, self.received, self.schema, self.origin, self.config_revision


@dataclass(frozen=True)
class SetupEstimatesFeature:
    value: float
    source: str
    age: int | None
    reason: str | None
    observations: tuple[tuple[str, int], ...] = ()

    def describe(self):
        return {'field': LABEL, 'value': self.value, 'unit': CURRENT, 'source': self.source,
                'age': self.age, 'reason': self.reason, 'observations': self.observations}
