from dataclasses import dataclass

from ..storage import Problem, as_object, key, many, number, whole

MEASURE = 'rise_cm'


def words(plant_register_row, field, default=None):
    supplied = plant_register_row.get(field, [] if default is None else default)
    return tuple(sorted({key(elevation_value, field) for elevation_value in many(supplied, field, 64)}))


@dataclass(frozen=True)
class FleetRegisterEntry:
    platform_code: str
    equipment_label: str
    installation_notes: str
    source: str
    venue_sector: str
    placement_kind: str
    installation_tags: tuple[str, ...]
    authorised_crews: tuple[str, ...]
    rental_from: int
    rental_until: int
    platforms: int
    platform_rise_cm: float
    planned_install_minutes: float
    inspection_grade: float
    equipment_state: tuple[str, ...]
    mounting_partner: str
    # Identity-scoped configuration generation. The identifier is the equipment
    # identity; a venue-category or rise reassignment bumps this revision so that
    # seals keep following the identity and pre-reassignment measurements expire.
    config_revision: int = 1

    @classmethod
    def read(cls, raw):
        plant_register_row = as_object(raw, 'catalog entry')
        opens = whole(plant_register_row.get('opens'), 'opens')
        closes = whole(plant_register_row.get('closes'), 'closes')
        if closes <= opens:
            raise Problem('invalid_window', 'entry closes must be after opens')
        return cls(
            platform_code=key(plant_register_row.get('identifier'), 'identifier'), equipment_label=key(plant_register_row.get('title'), 'title', 240),
            installation_notes=key(plant_register_row.get('detail'), 'detail', 3000), source=key(plant_register_row.get('source'), 'source'),
            venue_sector=key(plant_register_row.get('district'), 'district'), placement_kind=key(plant_register_row.get('category'), 'category'),
            installation_tags=words(plant_register_row, 'tags'), authorised_crews=words(plant_register_row, 'audience', ['public']),
            rental_from=opens, rental_until=closes, platforms=whole(plant_register_row.get('capacity'), 'capacity', 0, 1_000_000),
            platform_rise_cm=number(plant_register_row.get(MEASURE), MEASURE), planned_install_minutes=number(plant_register_row.get('fallback'), 'fallback'),
            inspection_grade=number(plant_register_row.get('quality'), 'quality', 0.0, 1.0), equipment_state=words(plant_register_row, 'flags'),
            mounting_partner=key(plant_register_row.get('partner', plant_register_row.get('source')), 'partner'),
            config_revision=whole(plant_register_row.get('config_revision', 1), 'config_revision', 1, 1_000_000),
        )

    @classmethod
    def from_snapshot(cls, plant_register_row):
        return cls(**(plant_register_row | {field: tuple(plant_register_row[field]) for field in ('installation_tags', 'authorised_crews', 'equipment_state')}))


@dataclass(frozen=True)
class FleetRegisterChange:
    row: int
    platform_code: str
    sequence: int
    entry: FleetRegisterEntry | None
