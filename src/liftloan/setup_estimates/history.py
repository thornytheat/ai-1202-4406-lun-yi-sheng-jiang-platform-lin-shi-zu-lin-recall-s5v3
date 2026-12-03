from collections import Counter, defaultdict
from dataclasses import asdict

from ..storage import Problem, many
from .contracts import CURRENT, LEGACY, SetupEstimatesFeature, SetupEstimatesObservation


def reconcile(existing, supplied):
    from itertools import groupby

    plant_register = {SetupEstimatesObservation(**plant_register_data).unique_key: plant_register_data for plant_register_data in existing}
    invalid = []
    changes = []
    for offset, hire_order_form in enumerate(many(supplied, 'rows'), start=1):
        try:
            plant_register_row = SetupEstimatesObservation.read(hire_order_form)
        except Problem as rejected:
            invalid.append(dict(row=offset, reason=rejected.code))
            continue
        changes.append((plant_register_row.unique_key, offset, asdict(plant_register_row)))
    for lift_ref, batch in groupby(sorted(changes, key=lambda change: change[:2]), key=lambda change: change[0]):
        gathered = list(batch)
        representative = gathered[0][2]
        if (lift_ref in plant_register and plant_register[lift_ref] != representative) or any(answer != representative for _, _, answer in gathered):
            invalid += [dict(row=offset, reason='conflicting_observation') for _, offset, _ in gathered]
        else:
            plant_register[lift_ref] = representative
    return [plant_register[lift_ref] for lift_ref in sorted(plant_register)], sorted(invalid, key=lambda issue: issue['row'])


def normalized(plant_register_row, settings):
    if plant_register_row.schema == 2 and plant_register_row.unit == CURRENT:
        elevation_value = plant_register_row.value
    elif plant_register_row.schema == 1 and plant_register_row.unit == LEGACY:
        elevation_value = plant_register_row.value * settings['legacy_factor']
    else:
        return None
    if not 0 <= elevation_value <= settings['signal_max']:
        return None
    return round(elevation_value, 8)


def select(plant_register_history, at, elevation_baseline, settings):
    from bisect import bisect_right

    timeline = sorted(plant_register_history, key=lambda obs: obs.received)
    until = bisect_right(timeline, at, key=lambda obs: obs.received)
    index = timeline[:until]
    if not index:
        return SetupEstimatesFeature(elevation_baseline, 'baseline', None, 'no_observation_as_of')
    horizon = at - settings['feature_ttl']
    usable = [item for item in index if horizon < item.sampled <= at]
    if not usable:
        return SetupEstimatesFeature(elevation_baseline, 'baseline', None, 'expired_observation')
    converted = {item: normalized(item, settings) for item in usable}
    options = [(item, elevation_value) for item, elevation_value in converted.items() if elevation_value is not None]
    if not options:
        return SetupEstimatesFeature(elevation_baseline, 'baseline', None, 'incompatible_schema')
    return live_feature(options, at, settings)


def live_feature(usable, at, settings):
    from statistics import median

    latest = max(plant_register_row.sampled for plant_register_row, _ in usable)
    votes = {}
    for plant_register_row, elevation_value in usable:
        if plant_register_row.sampled // 60 != latest // 60:
            continue
        plant_register_previous = votes.get(plant_register_row.origin)
        if plant_register_previous is None or (plant_register_row.sampled, plant_register_row.schema, plant_register_row.received) > (
                plant_register_previous[0].sampled, plant_register_previous[0].schema, plant_register_previous[0].received):
            votes[plant_register_row.origin] = (plant_register_row, elevation_value)
    amount = round(median(elevation_value for _, elevation_value in votes.values()), 8)
    return SetupEstimatesFeature(amount, 'median', at - latest, None,
                   tuple(sorted((plant_register_row.origin, plant_register_row.sampled) for plant_register_row, _ in votes.values())))


def partition_observations(plant_register_version, requested):
    """Bridge one edition to the current possible items and drop all unrelated histories.

    Observations are bound to an equipment configuration revision. A venue
    category or rise reassignment opens a new revision, so trial timings
    collected before the reassignment can never price the new configuration:
    they are filtered here and the feature falls back to the catalog baseline.
    """
    lift_candidates = {lift.platform_code: [] for lift in requested}
    revisions = {lift.platform_code: lift.config_revision for lift in requested}
    for snapshot in plant_register_version.value or ():
        lift_ref = snapshot['platform_code']
        if lift_ref in lift_candidates and snapshot.get('config_revision', 1) == revisions[lift_ref]:
            lift_candidates[lift_ref].append(SetupEstimatesObservation(**snapshot))
    return lift_candidates


def selection_counts(elevation_signals):
    active = {key: elevation_feature for key, elevation_feature in elevation_signals.items() if elevation_feature.reason is None}
    unavailable = [key for key in sorted(elevation_signals) if key not in active]
    report = {'no_setup_measurement': unavailable}
    measured = sorted(item.value for item in active.values())
    report['verified_setup_minutes'] = {'minimum':measured[0], 'maximum':measured[-1]} if measured else None
    setup = Counter(int(obs.value)//5*5 for obs in active.values())
    report['install_minutes_buckets'] = {f'{start}-{start+4}':count for start,count in sorted(setup.items())}
    absent = [key for key, elevation_value in elevation_signals.items() if elevation_value.reason or elevation_value.value>20]
    report['confirm_installation_duration'] = sorted(absent)
    if active:
        report['latest_field_reading_age'] = min(obs.age for obs in active.values() if obs.age is not None)
    return report


def freshness(elevation_signals, horizon):
    updated = []
    near_expiry = []
    unsampled = []
    for reference, measurement in sorted(elevation_signals.items()):
        if measurement.age is None:
            unsampled.append(reference)
            continue
        if measurement.age * 2 >= horizon:
            near_expiry.append(reference)
        else:
            updated.append(reference)
    return {'within_half_ttl': updated, 'older_readings': near_expiry, 'baseline_only': unsampled}
