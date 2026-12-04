"""Run the actual boot cleanup command against synthetic files and process locks."""
import ast
import asyncio
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import shutil

SOURCE = Path(__file__).resolve().parents[1] / 'custom_components/intercom_m3_poc/speaker_deployment.py'
tree = ast.parse(SOURCE.read_text())
nodes = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
         and n.name in {'cleanup_permanent_stage', '_action_result', 'PreflightError'}]
ns = {'json': json, 're': re}
exec(compile(ast.Module(body=nodes, type_ignores=[]), str(SOURCE), 'exec'), ns)


async def check(kind):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / 'data/intercom-m56-install'
        stage = root / 'tmp/intercom-permanent-alpha'
        state.mkdir(parents=True)
        stage.mkdir(parents=True)
        operation_id = '1' * 32
        (stage / 'enrollment').mkdir()
        for name in ('ca.pem', 'endpoint.pem', 'endpoint.key', 'intercom_m3_poc.json', 'sound.json'):
            (stage / 'enrollment' / name).write_text('synthetic fixture')
        for name in ('application', 'S99ha-speaker', 'bootstrap.sh', 'transaction.sh',
                     'S98intercom-recover', 'attention.wav', 'operation.json', 'operation.id',
                     'expected.sha256', 'runtime.expected', 'approved-manifest.sha256',
                     'compatibility.json', 'bundle.sha256', 'boot-clock.json'):
            (stage / name).write_text(operation_id + '\n')
        lock = state / 'lock'
        lock.mkdir()
        if kind in {'live', 'absent-live'}:
            owner = f'{os.getpid()} 1 ffffffff\n'
        elif kind == 'invalid':
            owner = 'not-a-pid 1 ffffffff\n'
        else:
            owner = '999999999 1 ffffffff\n'
        (lock / 'owner').write_text(owner)
        (root / 'boot-id').write_text('f' * 8)
        if kind in {'pending', 'absent-pending'}:
            (state / 'pending').write_text(operation_id)
        if kind == 'wrong-stage':
            (stage / 'operation.id').write_text('2' * 32 + '\n')

        async def run_fixed(target, credentials, command):
            command = command.replace('/tmp/intercom-permanent-alpha', str(stage))
            command = command.replace('/tmp/intercom-m56-boot.clock.json', str(root / 'clock'))
            command = command.replace('/data/intercom-m56-install', str(state))
            if kind in {'live', 'absent-live'}:
                # Keep this platform-independent while exercising the real live-process branch.
                command = command.replace('$(cat /proc/sys/kernel/random/boot_id)', 'ffffffff')
                command = command.replace('"/proc/$owner_pid"', str(root))
                command = command.replace('"/proc/$owner_pid/stat"', str(root / 'stat'))
                (root / 'stat').write_text(' '.join(['0'] * 21 + ['1']))
            else:
                command = command.replace('/proc/sys/kernel/random/boot_id', str(root / 'boot-id'))
            result = subprocess.run(['/bin/sh', '-c', command], capture_output=True)
            if result.returncode:
                raise ns['PreflightError']('REMOTE_PREFLIGHT_FAILED')
            return result.returncode, result.stdout

        binding = None
        if kind in {'bound-other-stage', 'binding-mismatch'}:
            binding = {name: 'a' * 64 for name in ('configuration_sha256', 'application_sha256', 'init_sha256', 'bootstrap_sha256')}
            (stage / 'operation.id').write_text('2' * 32 + '\n')
            record = {'action': 'activate_boot', 'operation_id': '2' * 32,
                      'configuration_sha256': 'a' * 64,
                      'target_build': {name: 'a' * 64 for name in ('application_sha256', 'init_sha256', 'bootstrap_sha256')}}
            if kind == 'binding-mismatch': record['configuration_sha256'] = 'b' * 64
            (stage / 'operation.json').write_text(json.dumps(record))
        if kind in {'absent', 'absent-live', 'absent-pending'}: shutil.rmtree(stage)
        succeeds = kind in {'stale', 'absent', 'bound-other-stage'}
        ns['_run_fixed'] = run_fixed
        try:
            await ns['cleanup_permanent_stage'](None, None, operation_id, boot_recovery=True, boot_binding=binding)
        except ns['PreflightError']:
            assert not succeeds, kind
            assert (lock / 'owner').read_text() == owner
            assert stage.is_dir() or kind.startswith('absent')
        else:
            assert succeeds, kind
            assert not stage.exists() and not lock.exists()
            assert (state / ('lock.stale-' + operation_id) / 'owner').read_text() == owner


for case in ('stale', 'live', 'invalid', 'pending', 'wrong-stage', 'absent', 'absent-live', 'bound-other-stage', 'binding-mismatch', 'absent-pending'):
    asyncio.run(check(case))
print('PASS: stale locks recovered with or without temporary stages; matching abandoned boot stages verified; live owners, invalid locks, pending transactions and wrong stages refused')
