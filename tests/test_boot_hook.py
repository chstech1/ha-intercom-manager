"""Exercise the actual boot hook; temporary files simulate boots and process identity."""
import os
from pathlib import Path
import subprocess
import tempfile

SOURCE = Path(__file__).resolve().parents[1] / 'custom_components/intercom_m3_poc/firmware/S98intercom-recover'


def check(kind):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / 'state'
        lock = state / 'lock'
        lock.mkdir(parents=True, mode=0o700)
        state.chmod(0o700)
        pid = os.getpid()
        boot = 'ffffffff' if kind == 'live' else 'aaaaaaaa'
        owner = f'{pid} 1 {boot}\n' if kind != 'invalid' else 'unknown owner\n'
        (lock / 'owner').write_text(owner)
        (lock / 'owner').chmod(0o600)
        (root / 'boot-id').write_text('ffffffff')
        process = root / 'proc' / str(pid)
        process.mkdir(parents=True)
        (process / 'stat').write_text(' '.join(['0'] * 21 + ['1']))
        if kind.startswith('pending'):
            (state / 'pending').write_text('1' * 32)
            (state / 'engine.sh').write_text('exit 1\n' if kind == 'pending-failed' else 'rm "' + str(state / 'pending') + '"\n')
        source = SOURCE.read_text().replace('/data/intercom-m56-install', str(state))
        source = source.replace('/tmp/ha_disable_voice', str(root / 'voice-disabled'))
        source = source.replace('/proc/sys/kernel/random/boot_id', str(root / 'boot-id'))
        source = source.replace('/proc/$pid', str(root / 'proc') + '/$pid')
        # The fixture runs under the test user's UID; production still requires root.
        source = source.replace('[ "$owner_uid" = 0 ]', f'[ "$owner_uid" = {os.getuid()} ]')
        if os.uname().sysname == 'Darwin':
            source = source.replace("awk '{print $3 \":\" $1}'", "awk '{sub(/@$/, \"\", $1); print $3 \":\" $1}'")
            source = source.replace("awk '{print $2 \":\" $3 \":\" $1}'", "awk '{sub(/@$/, \"\", $1); print $2 \":\" $3 \":\" $1}'")
        result = subprocess.run(['/bin/sh', '-c', source, 'boot-hook', 'start'], capture_output=True, text=True, timeout=4)
        assert result.returncode == 0, (kind, result.stderr)
        if kind == 'stale':
            assert not lock.exists() and 'INTERCOM_ABANDONED_LOCK_RECOVERED' in result.stdout
            assert (state / f'lock.stale-{boot}-{pid}-1' / 'owner').read_text() == owner
        else:
            assert (lock / 'owner').read_text() == owner
        if kind == 'pending-failed':
            assert (state / 'pending').exists() and (root / 'voice-disabled').exists()
            assert 'management networking continues' in result.stderr
        if kind == 'pending-restored': assert not (state / 'pending').exists()
        if kind == 'invalid': assert 'INTERCOM_LOCK_REVIEW_REQUIRED' in result.stderr


for case in ('stale', 'live', 'invalid', 'pending-failed', 'pending-restored'):
    check(case)
print('PASS: boot recovers abandoned locks, preserves live/unknown owners, and keeps management networking booting when transaction recovery fails')
