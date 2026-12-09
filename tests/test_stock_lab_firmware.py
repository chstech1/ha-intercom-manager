"""Verify 1.02.06 admits only its exact stock pair and the pinned RAM build."""
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace

module_path = Path(__file__).resolve().parents[1] / 'custom_components/intercom_m3_poc/speaker_deployment.py'
spec = importlib.util.spec_from_file_location('stock_lab_fixture', module_path)
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)
stock, startup = next(iter(module.LAB_STOCK_RELEASES))
target = SimpleNamespace(serial='lab-fixture', mac='02:00:00:00:00:01', model='3RAB01090D', architecture='aarch64')
fixed = dict(uid=0, serial=target.serial, mac=target.mac, model=target.model, abi=target.architecture,
    boot_id='00000000-0000-4000-8000-000000000001', stock_sha256=stock, init_sha256=startup,
    application_pid=10, application_start_ticks=11, application_name='linux-voice-ass', application_sha256=stock,
    pulse_pid=20, pulse_start_ticks=21, established_6054=0, utc_epoch=100, complete=1, application_mode='system',
    monitor_pid=30, monitor_start_ticks=31, monitor_cmdline_sha256='1'*64, bootstrap_sha256='none',
    transaction_pending=0, monitor_exe_sha256='2'*64, pulse_sha256='3'*64, uptime_seconds=4,
    boottime_us=4_000_000, configuration_sha256='none')


def parse(**changes):
    return module._parse_metadata(''.join(f'{key}={value}\n' for key, value in (fixed | changes).items()).encode(), target)


assert parse().prestate.application_sha256 == stock
assert parse(application_mode='ram', application_sha256=module.LAB_APPLICATION_SHA256).prestate.application_mode == 'ram'
assert parse(stock_sha256=module.STOCK_SHA256, init_sha256=module.INIT_SHA256,
             application_sha256=module.STOCK_SHA256).prestate.application_mode == 'system'
for changes in ({'init_sha256': module.INIT_SHA256}, {'application_sha256': module.LAB_APPLICATION_SHA256},
                {'stock_sha256': module.STOCK_SHA256}, {'application_mode': 'ram', 'application_sha256': '7'*64}):
    try:
        parse(**changes)
    except module.PreflightError as error:
        assert str(error) == 'UNSUPPORTED_BUILD'
    else:
        raise AssertionError(f'Unreviewed build admitted: {changes}')
print('PASS: exact 1.02.06 and legacy stock pairs, pinned lab RAM application, mixed pairs rejected')
