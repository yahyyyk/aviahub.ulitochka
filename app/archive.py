"""Keep archived versions recoverable for 30 days, then remove their reports."""

import json
import os
import re
import shutil
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

if os.name == 'nt':
    import msvcrt
else:
    import fcntl

from workbench import group_runs


RUN_ID = re.compile(r'run-[a-f0-9]{16}')
WORKSPACE_ID = re.compile(r'[a-f0-9]{64}')
RETENTION = timedelta(days=30)


def utc_now():
    return datetime.now(timezone.utc)


class WorkspaceArchive:
    def __init__(self, output, *, project=None, clock=utc_now):
        self.output = output.resolve()
        self.project = project or self.output
        self.index = self.output / '.workspace-archive.json'
        self.clock = clock

    @contextmanager
    def locked(self):
        self.output.mkdir(parents=True, exist_ok=True)
        with (self.output / '.workspace-archive.lock').open('a+b') as lock:
            if os.name == 'nt':
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
                try:
                    yield
                finally:
                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lock, fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(lock, fcntl.LOCK_UN)

    def read(self):
        try:
            return json.loads(self.index.read_text(encoding='utf-8'))
        except FileNotFoundError:
            return {}

    def write(self, records):
        temporary = NamedTemporaryFile(dir=self.output, prefix='.workspace-archive-', delete=False)
        staging = Path(temporary.name)
        try:
            with temporary:
                temporary.write(json.dumps(records, ensure_ascii=False, indent=2).encode('utf-8'))
                temporary.flush()
                os.fsync(temporary.fileno())
            staging.replace(self.index)
        finally:
            staging.unlink(missing_ok=True)

    @staticmethod
    def members(records):
        return {run_id for record in records.values() for run_id in record['run_ids']}

    def snapshot(self):
        with self.locked():
            records = self.read()
        now = self.clock()
        visible = [{key: value for key, value in record.items() if key not in {'run_ids', 'input_folders'}}
                   for record in records.values() if datetime.fromisoformat(record['expires_at']) > now]
        return self.members(records), sorted(visible, key=lambda group: group['archived_at'], reverse=True)

    def contains(self, run_id):
        with self.locked():
            return any(run_id in record['run_ids'] for record in self.read().values())

    def purge_expired(self):
        if self.index.is_file():
            with self.locked():
                self.purge(self.read(), self.clock())

    def managed_inputs(self, metadata):
        folders = set()
        for source in metadata['sources'].values():
            path = (self.project / source['path']).resolve()
            if not path.is_relative_to(self.output):
                continue
            parts = path.relative_to(self.output).parts
            if len(parts) == 3 and parts[0] in {'uploads', 'updates'} and RUN_ID.fullmatch(parts[1]):
                folders.add((parts[0], parts[1]))
        return folders

    def remove_unreferenced_inputs(self, candidates):
        if not candidates:
            return
        try:
            for manifest in self.output.rglob('documentation.json'):
                if manifest.is_symlink() or manifest.parent.is_symlink():
                    return
                candidates -= self.managed_inputs(json.loads(manifest.read_text(encoding='utf-8')))
        except (ValueError, OSError, TypeError, KeyError):
            # Keep source files whenever references cannot be verified.
            return
        for category, run_id in sorted(candidates):
            if category not in {'uploads', 'updates'} or not RUN_ID.fullmatch(run_id):
                continue
            path = self.output / category / run_id
            if path.parent.is_symlink():
                continue
            try:
                if path.is_dir() and not path.is_symlink():
                    shutil.rmtree(path)
            except OSError:
                continue

    def purge(self, records, now):
        expired = []
        for workspace_id, record in records.items():
            if datetime.fromisoformat(record['expires_at']) > now:
                continue
            try:
                for run_id in record['run_ids']:
                    if not RUN_ID.fullmatch(run_id):
                        raise ValueError('Некорректный номер прогона в архиве')
                    path = self.output / run_id
                    if path.exists() or path.is_symlink():
                        shutil.rmtree(path)
            except OSError:
                # Retain the tombstone and retry if a directory could not be removed.
                continue
            expired.append(workspace_id)
        if expired:
            source_folders = {tuple(folder) for workspace_id in expired
                              for folder in records[workspace_id].get('input_folders', [])}
            self.remove_unreferenced_inputs(source_folders)
            for workspace_id in expired:
                del records[workspace_id]
            self.write(records)

    def archive(self, workspace_id, load_runs):
        with self.locked():
            records = self.read()
            now = self.clock()
            self.purge(records, now)
            archived = self.members(records)
            runs = {run_id: data for run_id, data in load_runs().items() if run_id not in archived}
            group = next((group for group in group_runs(runs) if group['workspace_id'] == workspace_id), None)
            existing = records.get(workspace_id)
            if existing and datetime.fromisoformat(existing['expires_at']) <= now:
                raise ValueError('Предыдущий архив этой детали ещё удаляется')
            if not group:
                if existing:
                    return
                raise ValueError('Сохранённая деталь не найдена')
            versions = [group['current'], *group['previous_versions']]
            run_ids = [version['run_id'] for version in versions if RUN_ID.fullmatch(version['run_id'])]
            if len(run_ids) != len(versions):
                raise ValueError('В архив можно перенести только сохранённые детали')
            folders = set()
            for version in versions:
                try:
                    folders.update(self.managed_inputs(version['metadata']))
                except (ValueError, OSError, TypeError, KeyError):
                    continue
            if existing:
                run_ids += existing['run_ids']
                folders.update(tuple(folder) for folder in existing.get('input_folders', []))
            records[workspace_id] = {
                'workspace_id': workspace_id, 'part_id': group['part_id'], 'part_name': group['part_name'],
                'archived_at': now.isoformat(), 'expires_at': (now + RETENTION).isoformat(),
                'version_count': len(run_ids), 'run_ids': run_ids, 'input_folders': sorted(folders),
            }
            self.write(records)

    def restore(self, workspace_id):
        with self.locked():
            records = self.read()
            now = self.clock()
            self.purge(records, now)
            record = records.get(workspace_id)
            if not record or datetime.fromisoformat(record['expires_at']) <= now:
                raise ValueError('Деталь отсутствует в архиве или срок хранения истёк')
            del records[workspace_id]
            self.write(records)
