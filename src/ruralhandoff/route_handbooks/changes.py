from collections import defaultdict
from dataclasses import asdict

from ..storage import Problem, as_object, key, many, whole
from .contracts import RouteHandbooksChange, RouteHandbooksEntry


def restore_scope(handbook_form):
    supplied = handbook_form.get('districts')
    if supplied is None:
        return None
    districts = many(supplied, 'districts', 64)
    scoped = tuple(dict.fromkeys(key(value, 'districts') for value in districts))
    if not scoped:
        raise Problem('invalid_restore_scope', 'districts must contain at least one district when provided')
    return scoped


def entry_district(snapshot_item):
    entry = snapshot_item.get('entry')
    return entry.get('route_district') if entry else None


def change_feed(handbook_rows):
    accepted = defaultdict(list)
    handoff_citation_rejects = []
    for line, raw in enumerate(many(handbook_rows, 'changes'), 1):
        try:
            handbook_row = as_object(raw, 'change')
            clause_reference = key(handbook_row.get('identifier'), 'identifier')
            operation = handbook_row.get('operation')
            sequence = whole(handbook_row.get('sequence'), 'sequence', 1)
            if operation not in ('upsert', 'withdraw'):
                raise Problem('bad_operation', 'use upsert or withdraw')
            clause = RouteHandbooksEntry.read(handbook_row) if operation == 'upsert' else None
            accepted[clause_reference].append(RouteHandbooksChange(line, clause_reference, sequence, clause))
        except Problem as error:
            handoff_citation_rejects.append({'row': line, 'reason': error.code})
    return accepted, handoff_citation_rejects


def consolidate(handbook_rows, handbook_previous):
    accepted, handoff_citation_rejects = change_feed(handbook_rows)
    merged = {clause_reference: dict(state) for clause_reference, state in handbook_previous.items()}
    applied = []
    for clause_reference, changes in sorted(accepted.items()):
        sequence = max(change.sequence for change in changes)
        latest = [change for change in changes if change.sequence == sequence]
        if any(change.entry != latest[0].entry for change in latest[1:]):
            handoff_citation_rejects.extend({'row': change.row, 'reason': 'conflicting_change'} for change in latest)
            continue
        winner = latest[0]
        next_version = {'sequence': sequence, 'entry': asdict(winner.entry) if winner.entry else None}
        old = merged.get(clause_reference)
        if old and sequence <= old['sequence']:
            same = RouteHandbooksEntry.from_snapshot(old['entry']) if old['entry'] is not None else None
            if sequence != old['sequence'] or same != winner.entry:
                handoff_citation_rejects.append({'row': winner.row, 'reason': 'stale_row_sequence'})
            continue
        merged[clause_reference] = next_version
        applied.append(clause_reference)
    return merged, sorted(handoff_citation_rejects, key=lambda rejection: rejection['row']), applied


def _snapshot_identity(item):
    return {'sequence': item['sequence'], 'entry': item.get('entry')}


def restore_heads(prior, latest, districts=None):
    # A district-scoped restore only replaces clauses in the named districts;
    # clauses issued concurrently in other districts keep their current heads.
    affected = set(districts) if districts is not None else None
    merged = {}
    impacted = []
    for clause_ref in sorted(set(prior) | set(latest)):
        old_item = prior.get(clause_ref)
        current_item = latest.get(clause_ref)
        district = entry_district(current_item) or entry_district(old_item)
        in_scope = affected is None or district in affected
        if in_scope:
            # The feed cursor never moves backwards; only the entry content is
            # rolled back, and clauses missing at the target stay withdrawn.
            chosen = {'sequence': max(item['sequence'] for item in (old_item, current_item) if item is not None),
                      'entry': old_item.get('entry') if old_item is not None else None}
        else:
            chosen = _snapshot_identity(current_item)
        merged[clause_ref] = chosen
        before = _snapshot_identity(current_item) if current_item is not None else None
        after = _snapshot_identity(chosen)
        if in_scope and before != after:
            impacted.append({'identifier': clause_ref, 'district': district,
                             'before': before, 'after': after})
    return merged, impacted


def impacted_districts(impacted):
    return tuple(sorted({item['district'] for item in impacted if item['district']}))


def visible_entries(handbook_version):
    source = handbook_version.value or {}
    return tuple(RouteHandbooksEntry.from_snapshot(item['entry']) for _, item in sorted(source.items()) if item['entry'] is not None)
