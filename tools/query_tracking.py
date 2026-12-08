#!/usr/bin/env python3
"""Query an offline copy of the HA JSONL journal; no connection to HA or speakers."""
import argparse
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path, help='Directory containing copied events.jsonl and rotations')
    parser.add_argument('--after', required=True, help='ISO timestamp with offset, e.g. 2026-12-08T08:00:00-05:00')
    parser.add_argument('--before', required=True, help='ISO timestamp with offset')
    parser.add_argument('--room-id')
    parser.add_argument('--calls-only', action='store_true')
    args = parser.parse_args()
    stamps = [datetime.fromisoformat(value) for value in (args.after, args.before)]
    if any(stamp.tzinfo is None for stamp in stamps) or stamps[0] > stamps[1]:
        parser.error('Use timezone-aware timestamps in increasing order.')
    source = Path(__file__).resolve().parents[1] / 'custom_components/intercom_m3_poc/tracking.py'
    spec = importlib.util.spec_from_file_location('intercom_tracking_reader', source)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    journal = module.Journal(args.directory)
    after, before = [stamp.astimezone(timezone.utc).isoformat() for stamp in stamps]
    cursor = None
    result = {'events': [], 'absence_means': 'unverified'}
    while True:
        page = journal.query(after, before, 500, args.room_id, cursor)
        result['events'].extend(row for row in page['events'] if not args.calls_only or row['event'].startswith(('call.','browser.')))
        for key in ('oldest_retained_utc','invalid_lines','cursor_found'):
            result[key] = page[key]
        if not page['more']:
            break
        cursor = page['next_cursor']
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
