from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ruralhandoff.desk import HandoffDesk
from ruralhandoff.fixtures import load_scenario, load_settings, stage_initial
from ruralhandoff.storage import HandoffLedger, Problem
from ruralhandoff.route_handbooks.service import RouteHandbooksCatalog
from ruralhandoff.route_handbooks.changes import restore_heads


def north_revision(identifier, **overrides):
    base = deepcopy(next(row for row in load_scenario()['catalog']['changes']
                         if row['identifier'] == identifier))
    base['sequence'] = 2
    base.update(overrides)
    return base


def south_clause():
    return {'operation': 'upsert', 'sequence': 2, 'identifier': 'handoff-new',
            'title': '落物交接跨站签认', 'detail': '落物交接跨站签认需要上一站传来的接收回执。',
            'source': '登记点5', 'district': '南区', 'category': '规程类别乙',
            'partner': 'compatible-primer', 'tags': ['落物交接', '乡村客运'],
            'audience': ['public'], 'opens': 1780000048, 'closes': 2051193840,
            'capacity': 8, 'handoff_level': 2.0, 'fallback': 36,
            'quality': 0.95, 'flags': []}


class TestScopedRestore(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.ledger = HandoffLedger(Path(folder.name) / 'catalog.sqlite3')
        self.catalog = RouteHandbooksCatalog()
        self.first = load_scenario()
        self.effective = self.first['query']['at'] + 200

    def run_command(self, op, args):
        with self.ledger.transaction(writing=True) as tx:
            return getattr(self.catalog, op)(tx, args)

    def initial(self):
        self.run_command('stage', self.first['catalog'])
        return self.run_command('publish', self.first['publication'])

    def publish_second(self, changes, draft='second-register'):
        self.run_command('stage', dict(draft=draft, expected_generation=1, changes=changes))
        return self.run_command('publish', dict(draft=draft, effective_at=self.effective))

    def at(self, time):
        with self.ledger.transaction() as journal:
            return self.catalog.at(journal, time)

    def test_full_restore_keeps_feed_cursor_and_returns_impact_report(self):
        self.initial()
        self.publish_second([north_revision('handoff-west', capacity=9), south_clause()])
        report = self.run_command('restore', dict(expected_generation=2, effective_at=self.effective + 1,
                                                   target_generation=1))
        self.assertEqual(report['edition']['generation'], 3)
        self.assertFalse(report['scoped'])
        self.assertEqual(report['districts'], ())
        self.assertEqual(set(report['impacted_districts']), {'北区', '南区'})
        refs = {item['identifier'] for item in report['impacted']}
        self.assertIn('handoff-west', refs)
        self.assertIn('handoff-new', refs)
        # The late south clause is withdrawn because it did not exist at gen 1.
        self.assertEqual(self.at(self.first['query']['at'])[1], self.at(self.effective + 1)[1])
        # Each impacted row carries before/after versions and the cursor never retreats.
        west = next(item for item in report['impacted'] if item['identifier'] == 'handoff-west')
        self.assertEqual(west['before']['sequence'], 2)
        self.assertEqual(west['after']['sequence'], 2)
        self.assertEqual(west['before']['entry']['processing_places'], 9)
        self.assertEqual(west['after']['entry']['processing_places'], 5)
        self.assertEqual(report['before']['generation'], 2)
        self.assertEqual(report['after']['generation'], 3)

    def test_district_scoped_restore_leaves_concurrent_south_issue_intact(self):
        self.initial()
        self.publish_second([north_revision('handoff-west', capacity=9),
                             north_revision('handoff-north', quality=0.5), south_clause()])
        report = self.run_command('restore', dict(expected_generation=2, effective_at=self.effective + 1,
                                                   target_generation=1, districts=['北区']))
        self.assertEqual(report['edition']['generation'], 3)
        self.assertTrue(report['scoped'])
        self.assertEqual(report['districts'], ('北区',))
        self.assertEqual(set(report['impacted_districts']), {'北区'})
        entries = {entry.clause_ref: entry for entry in self.at(self.effective + 1)[1]}
        # North clauses rolled back to their gen-1 content.
        self.assertEqual(entries['handoff-west'].processing_places, 5)
        self.assertEqual(entries['handoff-north'].verified_quality, 0.92)
        # The concurrent south issue keeps its new head and stays effective.
        self.assertIn('handoff-new', entries)
        self.assertEqual(entries['handoff-new'].route_district, '南区')
        # The untouched central clause is not reported as impacted.
        self.assertNotIn('handoff-central', {item['identifier'] for item in report['impacted']})

    def test_scoped_restore_is_idempotent(self):
        self.initial()
        self.publish_second([north_revision('handoff-west', capacity=9), south_clause()])
        args = dict(expected_generation=2, effective_at=self.effective + 1,
                    target_generation=1, districts=['北区'])
        once = self.run_command('restore', args)
        twice = self.run_command('restore', args)
        self.assertEqual(once['edition'], twice['edition'])
        self.assertEqual(once['restore_event'], twice['restore_event'])
        with self.ledger.transaction() as tx:
            self.assertEqual(len(tx.restore_history()), 1)

    def test_stale_scoped_restore_is_rejected(self):
        self.initial()
        with self.assertRaises(Problem) as failure:
            self.run_command('restore', dict(expected_generation=2, effective_at=self.effective,
                                             target_generation=1, districts=['北区']))
        self.assertEqual(failure.exception.code, 'stale_generation')

    def test_retry_after_head_advanced_is_rejected_even_for_same_target(self):
        self.initial()
        self.publish_second([north_revision('handoff-west', capacity=9), south_clause()])
        args = dict(expected_generation=2, effective_at=self.effective + 1,
                    target_generation=1, districts=['北区'])
        self.run_command('restore', args)
        # A later edition moved the head to gen 4; the old retry is stale.
        self.run_command('stage', dict(draft='third-register', expected_generation=3,
                                       changes=[north_revision('handoff-north', quality=0.4)]))
        self.run_command('publish', dict(draft='third-register', effective_at=self.effective + 2))
        stale = dict(args, expected_generation=2, effective_at=self.effective + 3)
        with self.assertRaises(Problem) as failure:
            self.run_command('restore', stale)
        self.assertEqual(failure.exception.code, 'stale_generation')

    def test_empty_scope_is_rejected(self):
        self.initial()
        with self.assertRaises(Problem) as failure:
            self.run_command('restore', dict(expected_generation=1, effective_at=self.effective,
                                             target_generation=1, districts=[]))
        self.assertEqual(failure.exception.code, 'invalid_restore_scope')

    def test_unknown_target_generation_is_rejected(self):
        self.initial()
        with self.assertRaises(Problem) as failure:
            self.run_command('restore', dict(expected_generation=1, effective_at=self.effective,
                                             target_generation=9, districts=['北区']))
        self.assertEqual(failure.exception.code, 'unknown_generation')

    def test_late_publication_of_pre_rollback_draft_cannot_overwrite_restore(self):
        # A draft prepared against the pre-rollback generation must be rejected
        # when it is published after the restore advanced the head.
        self.initial()
        self.run_command('stage', dict(draft='late-proposal', expected_generation=1,
                                       changes=[north_revision('handoff-west', capacity=9)]))
        self.publish_second([south_clause()], draft='concurrent-south')
        self.run_command('restore', dict(expected_generation=2, effective_at=self.effective + 1,
                                         target_generation=1, districts=['北区']))
        with self.assertRaises(Problem) as failure:
            self.run_command('publish', dict(draft='late-proposal', effective_at=self.effective + 2))
        self.assertEqual(failure.exception.code, 'stale_generation')

    def test_restore_heads_merges_without_touching_other_districts(self):
        prior = {'a': {'sequence': 1, 'entry': {'route_district': '北区', 'capacity': 1}},
                 'b': {'sequence': 1, 'entry': {'route_district': '南区', 'capacity': 1}}}
        latest = {'a': {'sequence': 3, 'entry': {'route_district': '北区', 'capacity': 9}},
                  'b': {'sequence': 2, 'entry': {'route_district': '南区', 'capacity': 5}},
                  'c': {'sequence': 1, 'entry': {'route_district': '南区', 'capacity': 2}}}
        merged, impacted = restore_heads(prior, latest, ('北区',))
        self.assertEqual(merged['a']['entry']['capacity'], 1)
        self.assertEqual(merged['a']['sequence'], 3)
        self.assertEqual(merged['b']['entry']['capacity'], 5)
        self.assertEqual(merged['c']['entry']['capacity'], 2)
        self.assertEqual([item['identifier'] for item in impacted], ['a'])


class TestReceiptAdjudication(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'receipt.sqlite3'
        self.sample = load_scenario()
        self.now = self.sample['query']['at']
        self.desk = HandoffDesk(self.path, load_settings(), lambda: self.now)
        stage_initial(self.desk, self.sample)
        self.answer = self.desk.search(self.sample['query'], 'reader')
        self.quoted = [line['identifier'] for line in self.answer['handoff_quotes']]
        self.assertEqual(self.quoted, ['handoff-north', 'handoff-west'])
        # A controlled second edition: north clauses change, a south clause is
        # issued concurrently, without touching lexicon/policy/observations.
        self.effective = self.now + 200
        self.desk.manage('stage', dict(draft='shift-two', expected_generation=1, changes=[
            north_revision('handoff-west', capacity=9), north_revision('handoff-north', quality=0.5),
            south_clause()]))
        self.desk.manage('publish', dict(draft='shift-two', effective_at=self.effective))

    def rollback_north(self):
        self.now = self.effective + 1
        return self.desk.manage('restore', {'target_generation': 1, 'expected_generation': 2,
                                            'effective_at': self.now, 'districts': ['北区']})

    def test_receipt_survives_rollback_when_cited_terms_are_unchanged(self):
        report = self.rollback_north()
        reread = self.desk.receipt('reader', self.sample['query']['request_id'])
        self.assertEqual([line['identifier'] for line in reread['handoff_quotes']], self.quoted)
        notice = reread['restore_notice']
        self.assertEqual(notice['catalog_generation'], report['edition']['generation'])
        self.assertEqual(notice['events'][0]['districts'], ['北区'])
        touched = {item['identifier'] for item in notice['events'][0]['impacted']}
        self.assertTrue(touched.intersection(self.quoted))

    def test_restore_history_is_queryable_with_before_and_after_versions(self):
        report = self.rollback_north()
        history = self.desk.restores()['restores']
        self.assertEqual(history[0]['event_id'], report['restore_event'])
        self.assertEqual(history[0]['target_generation'], 1)
        self.assertEqual(history[0]['head_generation'], 2)
        self.assertEqual(history[0]['restored_generation'], 3)
        self.assertEqual(history[0]['districts'], ('北区',))
        first = history[0]['impacted'][0]
        self.assertIn('before', first)
        self.assertIn('after', first)

    def test_suspended_clause_is_not_resurrected_by_old_receipt(self):
        self.rollback_north()
        target = self.quoted[0]
        rules = [{'kind': 'suspend', 'selector': 'identifier', 'subject': target,
                  'opens': self.now, 'closes': self.now + 1000, 'reason': 'site_suspended'}]
        self.desk.manage('restrictions', {'expected_generation': 1, 'effective_at': self.now, 'rules': rules})
        with self.assertRaises(Problem) as failure:
            self.desk.receipt('reader', self.sample['query']['request_id'])
        self.assertEqual(failure.exception.code, 'eligibility_changed')

    def test_overreaching_clause_is_rejected_when_role_grant_is_lifted(self):
        staff_answer = self.desk.search(self.sample['query'] | {'request_id': 'staff-look'}, 'staff')
        private_ref = self.sample['catalog']['changes'][1]['identifier']
        self.assertIn(private_ref, {c['identifier'] for c in staff_answer['details']['citations']})
        self.rollback_north()
        self.desk.manage('restrictions', {'expected_generation': 1, 'effective_at': self.now, 'rules': []})
        with self.assertRaises(Problem) as failure:
            self.desk.receipt('staff', 'staff-look')
        self.assertEqual(failure.exception.code, 'eligibility_changed')

    def test_rollback_that_withdraws_a_cited_clause_invalidates_the_receipt(self):
        self.desk.manage('stage', dict(draft='pull-north', expected_generation=2,
                                       changes=[{'operation': 'withdraw', 'sequence': 3,
                                                 'identifier': 'handoff-north'}]))
        self.desk.manage('publish', dict(draft='pull-north', effective_at=self.effective + 1))
        # Rolling back to the withdrawal edition keeps the cited clause absent.
        self.now = self.effective + 2
        self.desk.manage('restore', {'target_generation': 3, 'expected_generation': 3,
                                     'effective_at': self.now, 'districts': ['北区']})
        with self.assertRaises(Problem) as failure:
            self.desk.receipt('reader', self.sample['query']['request_id'])
        self.assertEqual(failure.exception.code, 'citation_changed')

    def test_south_concurrent_issue_still_serves_new_requests_after_north_rollback(self):
        self.rollback_north()
        south = self.desk.search(self.sample['query'] | {'request_id': 'south-after-rollback',
                                                          'district': '南区', 'at': self.now}, 'reader')
        refs = {line['identifier'] for line in south['handoff_quotes']}
        self.assertIn('handoff-new', refs)
        self.assertEqual(south['binding']['query_editions']['catalog']['generation'], 3)

    def test_receipt_without_rollback_carries_no_notice(self):
        self.now = self.effective + 5
        # Re-read before any restore: catalog gen differs (2 vs 1) but there is
        # no restore lineage, so the notice lists no events.
        reread = self.desk.receipt('reader', self.sample['query']['request_id'])
        self.assertEqual(reread['restore_notice']['events'], [])
        self.assertEqual(reread['restore_notice']['catalog_generation'], 2)


if __name__ == '__main__':
    unittest.main()
