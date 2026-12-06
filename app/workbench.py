"""Build the workshop's version history from saved documentation manifests."""

import json
import re
from collections import defaultdict
from hashlib import sha256


DEMO_IDS = {'np01', 'np01-after', 'np01-blocked', 'npk-before', 'npk-after'}
DEMO_LABELS = {
    'NP-01 · стартовый комплект', 'NP-01 · учебное отключение M01', 'NP-01 · нет допустимой замены',
    'NP-K · доступность исходная', 'NP-K · M01 исключён',
}
PART_INPUTS = {'STEP', 'A02', 'A03'}
REQUIRED_INPUTS = PART_INPUTS | {'A04', 'A05_01', 'A05_02', 'A05_03', 'A06_01', 'A06_02',
                                  'A07_01', 'A07_02', 'A08', 'A09'}
SHA256 = re.compile('[a-f0-9]{64}')
UPLOAD_PATH = re.compile(r'(?:^|/)uploads/(run-[a-f0-9]{16})/[^/]+$')


def _upload_origin(metadata):
    """All three part inputs share one directory created by the upload form."""
    sources = metadata.get('sources')
    if not isinstance(sources, dict):
        return False
    origins = set()
    for code in PART_INPUTS:
        source = sources.get(code)
        path = source.get('path') if isinstance(source, dict) else None
        match = UPLOAD_PATH.search(path.replace('\\', '/')) if isinstance(path, str) else None
        if match is None:
            return False
        origins.add(match[1])
    return len(origins) == 1


def _demo_runs(runs):
    demos = set(DEMO_IDS)
    children = defaultdict(list)
    for run_id, metadata in runs.items():
        if not isinstance(metadata, dict):
            continue
        scenario, label = metadata.get('demo_scenario'), metadata.get('label')
        if (isinstance(scenario, str) and scenario in DEMO_IDS) or (isinstance(label, str) and label in DEMO_LABELS):
            demos.add(run_id)
        elif not _upload_origin(metadata):
            parent_id = metadata.get('previous_run_id')
            if isinstance(parent_id, str):
                children[parent_id].append(run_id)
    pending = list(demos)
    while pending:
        for child in children[pending.pop()]:
            if child not in demos:
                demos.add(child)
                pending.append(child)
    return demos


def _workspace_id(metadata):
    sources = metadata.get('sources')
    if not isinstance(sources, dict) or not REQUIRED_INPUTS <= sources.keys():
        return None
    signature = {}
    for code, source in sources.items():
        if code == 'A10_03':
            continue
        digest = source.get('sha256') if isinstance(source, dict) else None
        if not isinstance(digest, str) or not SHA256.fullmatch(digest.lower()):
            return None
        signature[code] = digest.lower()
    return sha256(json.dumps(signature, sort_keys=True).encode('utf-8')).hexdigest()


def _version(run_id, metadata):
    cards = metadata.get('cards')
    if not isinstance(cards, list) or not all(isinstance(card, dict) for card in cards):
        return None
    states = [card.get('status') for card in cards]
    stop = metadata.get('stop', '')
    review_count = states.count('review')
    if stop or 'blocked' in states or 'waiting' in states:
        state = 'blocked'
    else:
        state = 'review' if review_count else 'ready'
    diff = metadata.get('diff')
    changes = diff.get('changes') if isinstance(diff, dict) else None
    return {
        'run_id': run_id, 'label': metadata.get('label'), 'route_state': state,
        'operation_count': len(cards), 'review_count': review_count, 'stop': stop,
        'change_count': len(changes) if isinstance(changes, list) else 0,
        'previous_run_id': metadata.get('previous_run_id'), 'metadata': metadata,
    }


def group_runs(runs):
    """Group the newest-first mapping by input hashes, ignoring the availability override."""
    demos = _demo_runs(runs)
    groups = {}
    for run_id, metadata in runs.items():
        if run_id in demos or not isinstance(metadata, dict):
            continue
        workspace = _workspace_id(metadata)
        job = metadata.get('job')
        if workspace is None or not isinstance(job, dict) or not isinstance(job.get('part_id'), str):
            continue
        version = _version(run_id, metadata)
        if version is None:
            continue
        if workspace in groups:
            groups[workspace]['previous_versions'].append(version)
            continue
        groups[workspace] = {
            'workspace_id': workspace, 'part_id': job['part_id'], 'part_name': job.get('name') or job['part_id'],
            'route_state': version['route_state'], 'current': version, 'previous_versions': [],
        }
    return list(groups.values())
