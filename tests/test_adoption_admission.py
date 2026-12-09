"""Run actual adoption admission and authorization methods without Home Assistant."""
import ast
import asyncio
from dataclasses import asdict, dataclass, make_dataclass, replace
import hashlib
import json
from pathlib import Path
import re
import time
from types import SimpleNamespace as NS

ROOT=Path(__file__).resolve().parents[1]/'custom_components/intercom_m3_poc'
tree=ast.parse((ROOT/'manager_deployment.py').read_text())
names={'_sha','_catalog','DeploymentError','PUBLIC_FILES','LEGACY_BOOT_ENGINES'}
nodes=[n for n in tree.body if (isinstance(n,(ast.FunctionDef,ast.ClassDef)) and n.name in names) or (isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id in names for t in n.targets))]
cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='DeploymentManager')
methods=[n for n in cls.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name in {
    '_adoption_check','_adoption_authorization','_approval','_reconcile_material',
    '_boot_activation_origin','_reconcile_boot_activation','_boot_reconcile','_boot_bundle_updates','_execution_packet','_watch'}]
nodes.append(ast.ClassDef(name='Manager',bases=[],keywords=[],body=methods,decorator_list=[]))
ns=dict(hashlib=hashlib,json=json,re=re,time=time,asdict=asdict,
        stock_lab=NS(MARKER='stock-lab-runtime.json'))
exec(compile(ast.fix_missing_locations(ast.Module(body=nodes,type_ignores=[])),'admission','exec'),ns)
pins={};exec((ROOT/'deployment_release.py').read_text(),pins)
m=ns['Manager']();m.bundle_root=ROOT/'firmware';m.compatibility_pin=pins['COMPATIBILITY_SHA256'];m.manifest_pin=pins['BUNDLE_MANIFEST_SHA256'];m._active=lambda _:None
catalog,_=ns['_catalog'](m.bundle_root,m.compatibility_pin,m.manifest_pin)
for legacy in ns['LEGACY_BOOT_ENGINES']:
    retained = {'files': {**catalog['files'], 'transaction.sh': legacy}}
    staged = m._boot_bundle_updates(retained)
    assert set(staged) == {'transaction.sh', 'S98intercom-recover', 'bundle.sha256', 'compatibility.json'}
    assert hashlib.sha256(staged['transaction.sh']).hexdigest() == catalog['files']['transaction.sh']
    assert hashlib.sha256(staged['bundle.sha256']).hexdigest() == m.manifest_pin
    retained['files']['bootstrap.sh'] = 'e' * 64
    assert m._boot_bundle_updates(retained) == {}
assert m._boot_bundle_updates({'files': {**catalog['files'], 'transaction.sh': 'e' * 64}}) == {}
print('PASS: only matching legacy boot packages receive the pinned volume-aware transaction')

metadata=NS(prestate=NS(application_sha256=catalog['application_sha256'],init_sha256=catalog['files']['S99ha-speaker'],bootstrap_sha256=catalog['files']['bootstrap.sh'],application_mode='stopped'),established_6054=0,transaction_pending=False,configuration_sha256='a'*64)
m._adoption_check('device',metadata)
def denied(change,code):
 saved={}
 for obj,key,value in change:
  saved[(id(obj),key)]=(obj,getattr(obj,key));setattr(obj,key,value)
 try:
  try: m._adoption_check('device',metadata)
  except ns['DeploymentError'] as error: assert str(error)==code
  else: raise AssertionError('unsafe adoption admitted')
 finally:
  for (_,key),(obj,value) in saved.items():setattr(obj,key,value)
denied([(metadata.prestate,'application_sha256','b'*64)],'ADOPTION_BUILD_MISMATCH')
denied([(metadata.prestate,'application_mode','system')],'ADOPTION_STOPPED_BASELINE_REQUIRED')
for key,value in [('established_6054',1),('transaction_pending',True),('configuration_sha256',None)]:denied([(metadata,key,value)],'ADOPTION_STOPPED_BASELINE_REQUIRED')
m._active=lambda _:{} 
try:m._adoption_check('device',metadata)
except ns['DeploymentError'] as error:assert str(error)=='ADOPTION_ALREADY_MANAGED'
else:raise AssertionError('duplicate adoption admitted')
@dataclass
class Target: host:str='private-target'
m.targets={'device':Target()};op={'operation_id':'1'*32,'artifact_sha256':'2'*64,'action':'adopt'}
a=m._adoption_authorization('device',op)
assert a['schema']==2 and a['purpose']=='adoption'
assert not {'approved','boot_clock_ready','recovery_ready'} & a.keys()
assert 'private-target' not in json.dumps(a)
m.targets['device']=Target('different-target')
assert a['target_binding_sha256']!=m._adoption_authorization('device',op)['target_binding_sha256']
m.targets['device']=Target()
print('PASS: exact stopped build only; live connections, pending operations, missing configuration and duplicate management refused; authority records no invented physical-test results')
# Accepted adoption authority survives a reboot, but cannot authorize a new action,
# a different target/package or an expired interactive execution.
import tempfile
with tempfile.TemporaryDirectory() as tmp:
    m.root=Path(tmp);directory=m.root/'device'/op['operation_id'];directory.mkdir(parents=True)
    p=directory/'accepted-checkpoint.json';p.write_text(json.dumps(a))
    ns['_private_read']=lambda path:path.read_bytes()
    assert m._approval('device',op)==a
    for key,value in [('target_binding_sha256','f'*64),('prepared_archive_sha256','e'*64),('purpose','other'),('expires_epoch',True),('expires_epoch',int(time.time())-1)]:
        p.write_text(json.dumps(a|{key:value}))
        try:m._approval('device',op)
        except ns['DeploymentError']:pass
        else:raise AssertionError('changed/expired authorization admitted')
    p.write_text(json.dumps(a|{'expires_epoch':0}))
    assert m._approval('device',op,accepted_boot=True)['expires_epoch']==0
print('PASS: accepted authority is target/package/action bound; interactive expiry and boolean expiry rejected')

async def reconcile_stopped():
    async def executor(fn,*args): return fn(*args)
    cleanup=[]
    async def clean(target,credentials,origin):cleanup.append(origin)
    ns['cleanup_permanent_stage']=clean
    m.hass=NS(async_add_executor_job=executor);m.reservations={'private-target'}
    record={'action':'adopt','adoption_previous_config_sha256':'a'*64,
        'expected':{key:getattr(metadata.prestate,key) for key in ('application_sha256','init_sha256','bootstrap_sha256')}}
    ns['_private_read']=lambda _:json.dumps(record).encode()
    operation={'reconciles_operation_id':'1'*32,'mutation_started':True}
    await m._reconcile_material('device',operation,Target(),None,metadata)
    assert not operation['mutation_started'] and not m.reservations and cleanup==['1'*32]
    metadata.configuration_sha256='c'*64
    try:await m._reconcile_material('device',operation,Target(),None,metadata)
    except ns['DeploymentError'] as error:assert str(error)=='RECONCILIATION_REQUIRED'
    else:raise AssertionError('unknown stopped configuration reconciled')
asyncio.run(reconcile_stopped())
print('PASS: failed adoption reconciles only the exact restored stopped configuration')

async def reconcile_boot():
    from copy import deepcopy
    from datetime import datetime, timezone

    boot = {'operation_id': '2'*32, 'action': 'reconcile', 'stage': 'UNCERTAIN',
            'app_restart_required': True, 'mutation_started': True, 'reason': 'TRANSPORT_FAILED'}
    active = {'operation_id': '3'*32, 'configuration_sha256': 'a'*64}
    target = Target()
    metadata.configuration_sha256 = active['configuration_sha256']
    m._active = lambda _: active
    m._retained_catalog = lambda _, op: catalog if op == active['operation_id'] else None
    m._enrollment = lambda _: (target, None)
    m.targets = {'device': target}
    m.closed, m.tasks, m.lock = False, {}, asyncio.Lock()
    m.is_target_busy = lambda _: False
    m.reservations = {target.host}
    m.state = {'revision': 0, 'devices': {'device': {'operation': boot}}}
    cleanup = []

    def private_read(path):
        if path.name == 'uncertain-operation.json' and path.parent.name == boot['operation_id']:
            return json.dumps(boot).encode()
        if path.name == 'operation.json' and path.parent.name == active['operation_id']:
            return b'{"credential_expires":"2099-01-01T00:00:00+00:00"}'
        raise FileNotFoundError(path)

    async def clean(target, credentials, origin, *, boot_recovery=False, boot_binding=None):
        assert boot_recovery and boot_binding["configuration_sha256"] == active["configuration_sha256"]
        cleanup.append(origin)

    async def preflight(*args): return metadata
    async def approved(*args): return None
    async def save(state): m.state = state
    m._approved_build, m._save = approved, save
    ns.update(_private_read=private_read, cleanup_permanent_stage=clean, read_only_preflight=preflight,
              asyncio=asyncio, deepcopy=deepcopy, datetime=datetime, timezone=timezone)

    # The live operation was already retried by the manual button; resolve its original ID.
    manual = dict(boot, operation_id='4'*32, app_restart_required=False, reconciles_operation_id=boot['operation_id'])
    for field, value in [('configuration_sha256', 'b'*64), ('transaction_pending', True)]:
        saved = getattr(metadata, field)
        setattr(metadata, field, value)
        try: await m._reconcile_material('device', manual, target, None, metadata)
        except ns['DeploymentError']: pass
        else: raise AssertionError('unverified boot attempt released')
        setattr(metadata, field, saved)
    assert m.reservations == {target.host} and not cleanup
    await m._reconcile_material('device', manual, target, None, metadata)
    assert not manual['mutation_started'] and not m.reservations and cleanup == [boot['operation_id']]

    # A later background pass recovers the original operation before it can create a new boot ID.
    m.reservations = {target.host}
    await m._boot_reconcile('device', initial=False)
    op = m.state['devices']['device']['operation']
    assert op['operation_id'] == boot['operation_id'] and op['stage'] == 'READY'
    assert not op['mutation_started'] and not m.reservations and cleanup == [boot['operation_id']]*2

with tempfile.TemporaryDirectory() as tmp:
    m.root = Path(tmp)
    asyncio.run(reconcile_boot())
print('PASS: manual and automatic recovery verify retained pairing and clear only the interrupted boot attempt')

def check_boot_packet(tmp):
    from datetime import datetime, timedelta, timezone
    import io
    import tarfile
    import uuid

    ns.update(datetime=datetime, timedelta=timedelta, timezone=timezone, io=io,
              tarfile=tarfile, uuid=uuid, Path=Path, _private_read=Path.read_bytes,
              RAM_SHA256='f'*64)
    old_tx = (ROOT.parents[1]/'tests/fixtures/transaction-v0410.sh').read_bytes()
    legacy_sha = hashlib.sha256(old_tx).hexdigest()
    legacy_catalog = {**catalog, 'files': {**catalog['files'], 'transaction.sh': legacy_sha}}
    m.root = Path(tmp)
    m._retained_catalog = lambda *_: legacy_catalog
    authority = {'operation_id': '5'*32, 'action': 'adopt'}
    boot = {'operation_id': '6'*32}
    install = m.root/'device'/authority['operation_id']
    (install/'enrollment').mkdir(parents=True)
    config = b'{"ha_clock_generation":1,"ha_clock_floor_utc_us":1,"ha_clock_rate_ppb":1000000}'
    (install/'enrollment/intercom_m3_poc.json').write_bytes(config)
    config_sha = hashlib.sha256(config).hexdigest()
    expected = {'serial':'device','mac':'device','model':'device'}
    (install/'operation.json').write_text(json.dumps(authority | {
        'expected':expected, 'credential_expires':'2099-01-01T00:00:00+00:00',
    }))
    stage = install/'device-stage.tar'
    legacy_files = {name: (m.bundle_root/name).read_bytes() for name in ns['PUBLIC_FILES']}
    legacy_files['transaction.sh'] = old_tx
    legacy_files['bundle.sha256'] = legacy_files['bundle.sha256'].replace(
        catalog['files']['transaction.sh'].encode(), legacy_sha.encode())
    legacy_files['approved-manifest.sha256'] = (hashlib.sha256(legacy_files['bundle.sha256']).hexdigest()+'\n').encode()
    legacy_files['compatibility.json'] = json.dumps(legacy_catalog).encode()
    with tarfile.open(stage, 'w') as package:
        for name, data in legacy_files.items():
            member = tarfile.TarInfo(name)
            member.size = len(data)
            package.addfile(member, io.BytesIO(data))
    before = stage.read_bytes()
    authority['artifact_sha256'] = hashlib.sha256(before).hexdigest()

    identity = dict(application_sha256=catalog['application_sha256'],
                    init_sha256=catalog['files']['S99ha-speaker'],
                    bootstrap_sha256=catalog['files']['bootstrap.sh'],
                    application_mode='stopped', boot_id='test-boot',
                    monitor_pid=1, monitor_start_ticks=10,
                    monitor_cmdline_sha256='a'*64, monitor_exe_sha256='b'*64,
                    application_pid=0, application_start_ticks=0,
                    pulse_pid=2, pulse_start_ticks=10, pulse_sha256='c'*64)
    prestate = make_dataclass('BootIdentity', identity.keys())(**identity)
    observed = NS(prestate=prestate, configuration_sha256=config_sha, boottime_us=10, uptime_seconds=1)
    packet = m._execution_packet('device', boot, observed, 10_000_000, 10_000_001, authority)
    with tarfile.open(fileobj=io.BytesIO(packet)) as archive:
        staged = {entry.name: archive.extractfile(entry).read() for entry in archive.getmembers()}
    for name, digest in catalog['files'].items():
        assert hashlib.sha256(staged[name]).hexdigest() == digest, name
    assert staged['approved-manifest.sha256'].strip().decode() == hashlib.sha256(staged['bundle.sha256']).hexdigest()
    record = json.loads(staged['operation.json'])
    assert record['adoption_authorized'] and record['action'] == 'activate_boot'
    assert record['compatibility_sha256'] == hashlib.sha256(staged['compatibility.json']).hexdigest()
    assert json.loads(staged['boot-clock.json'])['configuration_sha256'] == config_sha
    assert stage.read_bytes() == before

with tempfile.TemporaryDirectory() as tmp:
    check_boot_packet(tmp)
print('PASS: existing installations stage a verified boot package and preserve the retained archive and clock binding')

async def retry_network(lab=False):
    calls, delays = [], []
    async def executor(fn, *args): return fn(*args)
    obj = NS(closed=False, blocked_devices={}, state={'devices': {'device': {}}},
             root=Path(tmp), hass=NS(async_add_executor_job=executor))
    (obj.root / 'device').mkdir()
    (obj.root / 'device' / ('stock-lab-runtime.json' if lab else 'active-install.json')).write_text('{}')
    async def reconcile(device, initial):
        calls.append((device, initial))
        if len(calls) < 3: raise OSError('temporary network outage')
    async def sleep(delay):
        delays.append(delay)
        if len(calls) == 3: obj.closed = True
    clock = NS(CancelledError=asyncio.CancelledError, sleep=sleep)
    async def maintain(device, marker):
        assert marker == obj.root / device / 'stock-lab-runtime.json'
        await reconcile(device, False)
    obj._boot_reconcile = reconcile if not lab else None
    obj._maintain_stock_lab = maintain if lab else None
    old = ns['asyncio']; ns['asyncio'] = clock
    try: await ns['Manager']._watch(obj)
    finally: ns['asyncio'] = old
    assert calls == [('device', not lab), ('device', False), ('device', False)]
    assert delays == [30, 30, 30]
with tempfile.TemporaryDirectory() as tmp:
    asyncio.run(retry_network())
print('PASS: retained installations keep retrying after delayed Wi-Fi or HA startup without manual reload')
with tempfile.TemporaryDirectory() as tmp:
    asyncio.run(retry_network(lab=True))
print('PASS: a commissioned lab sidecar retries through its own path')
