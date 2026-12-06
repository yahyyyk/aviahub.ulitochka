"""Exercise archive retention without touching saved workshop results."""

import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from archive import RETENTION, WorkspaceArchive
from workbench import REQUIRED_INPUTS, group_runs


class WorkspaceArchiveTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.output = Path(temporary.name)
        self.now = datetime(2026, 12, 1, tzinfo=timezone.utc)
        self.archive = WorkspaceArchive(self.output, clock=lambda: self.now)
        self.runs = {}

    def save(self, suffix, *, digest='a', original=None, directory=''):
        run_id = f'run-{suffix:016x}'
        upload = self.output / 'uploads' / (original or run_id)
        upload.mkdir(parents=True, exist_ok=True)
        sources = {}
        for key in REQUIRED_INPUTS:
            path = upload / key
            path.write_text(key, encoding='utf-8')
            sources[key] = {'sha256': digest * 64, 'path': str(path)}
        data = {'job': {'part_id': f'NP-{digest}'}, 'label': 'Сохранённая деталь', 'cards': [], 'sources': sources}
        destination = self.output / directory / run_id
        destination.mkdir(parents=True)
        (destination / 'documentation.json').write_text(json.dumps(data), encoding='utf-8')
        self.runs[run_id] = data
        return run_id

    def groups(self):
        return {entry['part_id']: entry['workspace_id'] for entry in group_runs(self.runs)}

    def archive_part(self, part='NP-a'):
        workspace = self.groups()[part]
        self.archive.archive(workspace, lambda: self.runs)
        return workspace

    def test_group_round_trip_survives_restart(self):
        base = self.save(1)
        version = self.save(2, original=base)
        unrelated = self.save(3, digest='b')
        workspace = self.archive_part()
        archived, rows = self.archive.snapshot()
        self.assertEqual(archived, {base, version})
        self.assertEqual(rows[0]['version_count'], 2)
        self.assertEqual(rows[0]['expires_at'], (self.now + RETENTION).isoformat())
        self.assertTrue((self.output / version / 'documentation.json').is_file())
        self.assertFalse(self.archive.contains(unrelated))

        self.now += RETENTION - timedelta(seconds=1)
        restarted = WorkspaceArchive(self.output, clock=lambda: self.now)
        restarted.restore(workspace)
        self.assertEqual(restarted.snapshot(), (set(), []))
        self.assertTrue((self.output / 'uploads' / base).is_dir())

    def test_expiry_removes_reports_and_exclusive_inputs(self):
        base = self.save(1)
        version = self.save(2, original=base)
        other = self.save(3, digest='b')
        workspace = self.archive_part()
        self.now += RETENTION
        self.assertEqual(self.archive.snapshot(), ({base, version}, []))
        with self.assertRaisesRegex(ValueError, 'срок хранения истёк'):
            self.archive.restore(workspace)
        for member in (base, version):
            self.assertFalse((self.output / member).exists())
        self.assertFalse((self.output / 'uploads' / base).exists())
        self.assertTrue((self.output / 'uploads' / other).is_dir())
        self.assertEqual(self.archive.snapshot(), (set(), []))

    def test_expiry_preserves_inputs_referenced_by_another_report(self):
        base = self.save(1)
        self.save(2, digest='b', original=base, directory='копия')
        self.archive_part()
        self.now += RETENTION
        self.archive.purge_expired()
        self.assertFalse((self.output / base).exists())
        self.assertTrue((self.output / 'uploads' / base).is_dir())

    def test_fresh_upload_of_archived_inputs_is_independent(self):
        original = self.save(1)
        self.archive_part()
        uploaded = self.save(2)
        self.assertFalse(self.archive.contains(uploaded))
        self.now += RETENTION
        self.archive.purge_expired()
        self.assertFalse((self.output / original).exists())
        self.assertTrue((self.output / uploaded).is_dir())

    def test_simultaneous_archive_actions_preserve_both_groups(self):
        first = self.save(1)
        second = self.save(2, digest='b')
        with ThreadPoolExecutor(max_workers=2) as workers:
            list(workers.map(self.archive_part, ('NP-a', 'NP-b')))
        self.assertEqual(self.archive.snapshot()[0], {first, second})


if __name__ == '__main__':
    unittest.main()
