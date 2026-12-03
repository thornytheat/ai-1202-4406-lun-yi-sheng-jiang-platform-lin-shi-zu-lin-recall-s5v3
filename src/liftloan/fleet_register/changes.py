from collections import defaultdict
from dataclasses import asdict

from ..storage import Problem, as_object, key, many, whole
from .contracts import FleetRegisterChange, FleetRegisterEntry


# Fields that describe the equipment's operating configuration rather than its
# identity. A change in any of these opens a new configuration revision.
REASSIGN_FIELDS = ('placement_kind', 'platform_rise_cm')


def reassigned(previous_entry, incoming_entry):
    return any(getattr(previous_entry, field) != getattr(incoming_entry, field) for field in REASSIGN_FIELDS)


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


def _entry_record(sequence, entry):
    return dict(sequence=sequence, entry=asdict(entry) if entry else None)


def consolidate(plant_register_rows, plant_register_previous):
    from itertools import groupby

    lift_candidates, faults = change_feed(plant_register_rows)
    revised = plant_register_previous.copy()
    committed = []
    # Every input row must receive an explicit disposition, including the rows
    # that were too malformed to even identify their equipment.
    dispositions = [dict(row=item['row'], identifier=None, disposition='rejected', reason=item['reason'])
                    for item in faults]
    changes = sorted((change for feed in lift_candidates.values() for change in feed),
                     key=lambda change: (change.platform_code, -change.sequence, change.row))
    for lift_reference, batch in groupby(changes, key=lambda item: item.platform_code):
        revisions = groupby(batch, key=lambda item: item.sequence)
        serial, newest = next(revisions)
        lift_records = list(newest)
        wanted = lift_records[0].entry
        if len({lift_record.entry for lift_record in lift_records}) > 1:
            reason = 'conflicting_change'
            dispositions += [dict(row=lift_record.row, identifier=lift_reference, disposition='rejected', reason=reason)
                             for lift_record in lift_records]
            continue
        # Rows inside the same newest-sequence group are handled one at a time so
        # that an identical re-send observes the row applied just before it.
        applied_identity = False
        for lift_record in lift_records:
            state = revised.get(lift_reference)
            known = FleetRegisterEntry.from_snapshot(state['entry']) if (state is not None and state['entry'] is not None) else None
            effective = wanted
            if wanted is not None and known is not None:
                if reassigned(known, wanted) and wanted.config_revision <= known.config_revision:
                    effective = FleetRegisterEntry(**(asdict(wanted) | {'config_revision': known.config_revision + 1}))
            # An identical row at the same sequence replays the record just
            # applied above (including any auto-bumped revision); it must never
            # be read as a stale mutation.
            if state is not None and serial == state['sequence'] and effective == known:
                dispositions.append(dict(row=lift_record.row, identifier=lift_reference,
                                         disposition='superseded', reason='identical_replay'))
                continue
            if state is not None and serial <= state['sequence']:
                if (serial, effective) != (state['sequence'], known):
                    dispositions.append(dict(row=lift_record.row, identifier=lift_reference,
                                             disposition='rejected', reason='stale_row_sequence'))
                    continue
            if not applied_identity:
                committed.append(lift_reference)
                applied_identity = True
            revised[lift_reference] = _entry_record(serial, effective)
            dispositions.append(dict(row=lift_record.row, identifier=lift_reference, disposition='applied',
                                     reason=None, config_revision=effective.config_revision if effective else None))
        # Older sequences that lost the newest-sequence election leave a trail.
        for older_serial, older_group in revisions:
            for lift_record in older_group:
                dispositions.append(dict(row=lift_record.row, identifier=lift_reference, disposition='superseded',
                                         reason=f'newer_sequence_{serial}'))
    rejected = sorted(({'row': item['row'], 'reason': item['reason']}
                       for item in dispositions if item['disposition'] == 'rejected'),
                      key=lambda item: item['row'])
    return revised, rejected, committed, sorted(dispositions, key=lambda item: item['row'])


def restore_heads(prior, latest, blocked_id=()):
    """Rebuild a catalog head from an older generation without reviving sealed equipment.

    `blocked_id` holds the equipment identities that are currently closed, overdue
    or revoked. Restoring an old roster may reintroduce their historical rows, but
    the identity-level hold must keep them out of the visible catalog while the
    source-side monotonic cursor (sequence) is preserved for every identity.
    """
    suppressed = []
    reset = {lift_ref: {'sequence': plant_register_row['sequence'], 'entry': None} for lift_ref, plant_register_row in latest.items()}
    for lift_ref, lift in prior.items():
        seq = max(lift['sequence'], reset.get(lift_ref, {}).get('sequence', 0))
        entry = lift['entry']
        if entry is not None and lift_ref in blocked_id:
            entry = None
            suppressed.append(lift_ref)
        reset[lift_ref] = {'sequence': seq, 'entry': entry}
    return reset, tuple(sorted(suppressed))


def visible_entries(plant_register_version):
    source = plant_register_version.value or {}
    return tuple(FleetRegisterEntry.from_snapshot(item['entry']) for _, item in sorted(source.items()) if item['entry'] is not None)
