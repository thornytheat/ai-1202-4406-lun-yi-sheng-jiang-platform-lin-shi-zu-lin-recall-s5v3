from collections import defaultdict
from dataclasses import asdict

from ..storage import Problem, as_object, key, many, whole
from .contracts import FleetRegisterChange, FleetRegisterEntry


def change_feed(plant_register_rows):
    accepted = defaultdict(list)
    hire_order_rejects = []
    for line, raw in enumerate(many(plant_register_rows, 'changes'), 1):
        try:
            plant_register_row = as_object(raw, 'change')
            lift_reference = key(plant_register_row.get('identifier'), 'identifier')
            operation = plant_register_row.get('operation')
            sequence = whole(plant_register_row.get('sequence'), 'sequence', 1)
            if operation not in ('upsert', 'withdraw'):
                raise Problem('bad_operation', 'use upsert or withdraw')
            lift = FleetRegisterEntry.read(plant_register_row) if operation == 'upsert' else None
            accepted[lift_reference].append(FleetRegisterChange(line, lift_reference, sequence, lift))
        except Problem as error:
            hire_order_rejects.append({'row': line, 'reason': error.code})
    return accepted, hire_order_rejects


def consolidate(plant_register_rows, plant_register_previous):
    from itertools import groupby

    lift_candidates, faults = change_feed(plant_register_rows)
    revised = plant_register_previous.copy()
    committed = []
    changes = sorted((change for feed in lift_candidates.values() for change in feed),
                     key=lambda change: (change.platform_code, -change.sequence, change.row))
    for lift_reference, batch in groupby(changes, key=lambda item: item.platform_code):
        revisions = groupby(batch, key=lambda item: item.sequence)
        serial, newest = next(revisions)
        lift_records = list(newest)
        wanted = lift_records[0].entry
        if len({lift_record.entry for lift_record in lift_records}) > 1:
            faults += [{'row': lift_record.row, 'reason': 'conflicting_change'} for lift_record in lift_records]
            continue
        state = revised.get(lift_reference)
        content = asdict(wanted) if wanted else None
        if state is not None and serial <= state['sequence']:
            known = FleetRegisterEntry.from_snapshot(state['entry']) if state['entry'] else None
            if (serial, wanted) != (state['sequence'], known):
                faults.append({'row': lift_records[0].row, 'reason': 'stale_row_sequence'})
        else:
            committed.append(lift_reference)
            revised[lift_reference] = dict(sequence=serial, entry=content)
    return revised, sorted(faults, key=lambda item: item['row']), committed


def restore_heads(prior, latest):
    reset = {lift_ref: {'sequence': plant_register_row['sequence'], 'entry': None} for lift_ref, plant_register_row in latest.items()}
    for lift_ref, lift in prior.items():
        seq = max(lift['sequence'], reset.get(lift_ref, {}).get('sequence', 0))
        reset[lift_ref] = {'sequence':seq, 'entry':lift['entry']}
    return reset


def visible_entries(plant_register_version):
    source = plant_register_version.value or {}
    return tuple(FleetRegisterEntry.from_snapshot(item['entry']) for _, item in sorted(source.items()) if item['entry'] is not None)
