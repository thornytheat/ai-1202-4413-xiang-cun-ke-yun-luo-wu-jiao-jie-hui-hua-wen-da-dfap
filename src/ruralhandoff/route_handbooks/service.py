from ..read_catalog import SnapshotReaders
from ..storage import Problem, key, whole
from .changes import consolidate, impacted_districts, restore_heads, restore_scope, visible_entries


class RouteHandbooksCatalog:
    def __init__(self):
        self.snapshots = SnapshotReaders(visible_entries)

    def stage(self, handbook_transaction, handoff_citation_form):
        clause_candidate = dict(draft=key(handoff_citation_form.get('draft'),'draft'),
                         base=whole(handoff_citation_form.get('expected_generation'),'expected_generation'))
        revision = clause_candidate['base']
        handbook_version = handbook_transaction.edition('catalog',generation=revision)
        if revision > 0 and handbook_version.generation == 0:
            raise Problem('unknown_generation',str(revision),404)
        route_current = handbook_transaction.edition('catalog')
        if revision != route_current.generation:
            try:
                handbook_transaction.prepared(clause_candidate['draft'])
            except Problem as failure:
                if failure.code == 'draft_missing':
                    raise Problem('stale_generation',f'catalog head is {route_current.generation}',409) from None
                raise
        new_value, failures, applied = consolidate(handoff_citation_form.get('changes'),handbook_version.value or {})
        handbook_transaction.draft(clause_candidate['draft'],revision,dict(snapshot=new_value,refused=failures,updates=applied))
        return clause_candidate | {'updated':applied,'rejected':failures}

    def publish(self, handbook_transaction, handoff_citation_form):
        clause_reference = key(handoff_citation_form.get('draft'), 'draft')
        effective = whole(handoff_citation_form.get('effective_at'), 'effective_at')
        base, draft, published = handbook_transaction.prepared(clause_reference)
        if published is not None:
            handbook_edition = handbook_transaction.edition('catalog', generation=published)
            if effective != handbook_edition.starts:
                raise Problem('publication_conflict', clause_reference, 409)
            return {'draft': clause_reference, 'edition': handbook_edition.marker}
        if not draft['updates']:
            raise Problem('no_catalog_changes', 'the draft has no publishable changes', 409)
        lost_property_result = handbook_transaction.append('catalog', base, effective, draft['snapshot'])
        handbook_transaction.mark_promoted(clause_reference, lost_property_result.generation)
        return {'draft': clause_reference, 'edition': lost_property_result.marker}

    def restore(self, handbook_transaction, handoff_citation_form):
        desired = whole(handoff_citation_form.get('target_generation'), 'target_generation', 1)
        baseline = handbook_transaction.edition('catalog', generation=desired)
        if baseline.generation == 0:
            raise Problem('unknown_generation', str(desired), 404)
        scoped_districts = restore_scope(handoff_citation_form)
        effective = whole(handoff_citation_form.get('effective_at'), 'effective_at')
        latest = handbook_transaction.edition('catalog')
        expected = whole(handoff_citation_form.get('expected_generation'), 'expected_generation')
        # A recorded event with the same target, scope and effective time is a
        # safe retry of this operation; return it instead of appending again.
        for record in handbook_transaction.restore_history(limit=20):
            if (record['target_generation'] == desired and record['effective_at'] == effective
                    and (record['districts'] if record['scoped'] else None) == scoped_districts):
                return self._restore_reply(desired, scoped_districts, record['impacted'],
                                           handbook_transaction.edition('catalog', generation=record['head_generation']),
                                           handbook_transaction.edition('catalog', generation=record['restored_generation']),
                                           record['event_id'])
        head, impacted = restore_heads(baseline.value, latest.value, scoped_districts)
        handbook_edition = handbook_transaction.append('catalog', expected, effective, head)
        event_id = handbook_transaction.save_restore(desired, latest.generation, handbook_edition.generation,
                                                     effective, scoped_districts, impacted)
        return self._restore_reply(desired, scoped_districts, impacted, latest, handbook_edition, event_id)

    @staticmethod
    def _restore_reply(desired, scoped_districts, impacted, before_edition, after_edition, event_id):
        return {'restored_from': desired, 'edition': after_edition.marker,
                'before': before_edition.marker, 'after': after_edition.marker,
                'districts': tuple(scoped_districts) if scoped_districts is not None else (),
                'scoped': scoped_districts is not None,
                'impacted_districts': impacted_districts(impacted), 'impacted': impacted,
                'restore_event': event_id}

    def at(self, handbook_transaction, at):
        handbook_version = handbook_transaction.edition('catalog', at=at)
        return handbook_version.marker, self.snapshots.load(handbook_version)
