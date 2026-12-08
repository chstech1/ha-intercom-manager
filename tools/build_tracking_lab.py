#!/usr/bin/env python3
"""Build offline lab artifacts. Never contacts or deploys to a server/speaker."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import tarfile
import zipfile

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('output', type=Path)
args = parser.parse_args()
args.output.mkdir(parents=True, exist_ok=True)
collector = root/'diagnostics/speaker/collector.sh'
assert collector.read_bytes() == (root/'custom_components/intercom_m3_poc/speaker_collector.sh').read_bytes()
pinned = re.search(r'COLLECTOR_SHA256 = "([0-9a-f]{64})"', (root/'custom_components/intercom_m3_poc/speaker_tracking.py').read_text())[1]
assert hashlib.sha256(collector.read_bytes()).hexdigest() == pinned
speaker = root/'diagnostics/speaker'
names = ('collector.sh','S97intercom-diagnostics','install-local.sh','uninstall-local.sh')
expected = ''.join(f'{hashlib.sha256((speaker/name).read_bytes()).hexdigest()}  {name}\n' for name in names)
assert (speaker/'SHA256SUMS').read_text() == expected, 'Refresh reviewed speaker kit checksums'
ha_zip = args.output/'intercom-ha-tracking-0.5.0b8-lab.zip'
with zipfile.ZipFile(ha_zip, 'w', zipfile.ZIP_DEFLATED) as archive:
    for path in sorted((root/'custom_components/intercom_m3_poc').rglob('*')):
        if path.is_file() and not path.is_symlink() and '__pycache__' not in path.parts and path.suffix != '.pyc':
            archive.write(path, path.relative_to(root))
    archive.write(root/'docs/DIAGNOSTIC-TRACKING-LAB.md', 'DIAGNOSTIC-TRACKING-LAB.md')
kit_tar = args.output/'intercom-speaker-tracking-lab.tar.gz'
with tarfile.open(kit_tar, 'w:gz') as archive:
    for name in (*names, 'SHA256SUMS'):
        archive.add(speaker/name, arcname='intercom-speaker-tracking/'+name)
    archive.add(root/'docs/DIAGNOSTIC-TRACKING-LAB.md', arcname='intercom-speaker-tracking/README.md')
for name in ('DIAGNOSTIC-TRACKING-LAB.md',):
    (args.output/name).write_bytes((root/'docs'/name).read_bytes())
checksums = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (ha_zip,kit_tar,args.output/'DIAGNOSTIC-TRACKING-LAB.md')}
(args.output/'SHA256SUMS').write_text(''.join(f'{digest}  {name}\n' for name,digest in checksums.items()))
print(json.dumps({'status':'offline_lab_only','deployed':False,'published':False,'files':checksums},indent=2))
