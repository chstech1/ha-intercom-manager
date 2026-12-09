"""Cross-layer polling/cursor/time correlation without using a network or enrollment secrets."""
import asyncio,errno,importlib.util,sys,types
from pathlib import Path
from types import SimpleNamespace
import tempfile
ROOT=Path(__file__).resolve().parents[1]/'custom_components/intercom_m3_poc'
pkg=types.ModuleType('poll_fixture');pkg.__path__=[str(ROOT)];sys.modules[pkg.__name__]=pkg
spec=importlib.util.spec_from_file_location('poll_fixture.tracking',ROOT/'tracking.py')
module=importlib.util.module_from_spec(spec);sys.modules[spec.name]=module;spec.loader.exec_module(module)
stub=types.ModuleType('poll_fixture.speaker_tracking');sys.modules[stub.__name__]=stub
ROOM='11111111-1111-4111-8111-111111111111';BOOT='22222222-2222-4222-8222-222222222222';NEW='33333333-3333-4333-8333-333333333333'
class Store:
 async def async_save(self,value):self.saved=value
async def main():
 with tempfile.TemporaryDirectory() as folder:
  controller=SimpleNamespace(targets={ROOM:SimpleNamespace(host='fixture-never-connected')},has_reserved_host=lambda host:False,
      _enrollment=lambda rid:('FAKE_TARGET','PRIVATE_PASSWORD_SENTINEL'))
  async def executor(fn,*args):return fn(*args)
  manager=SimpleNamespace(hass=SimpleNamespace(config=SimpleNamespace(path=lambda *args:folder),async_add_executor_job=executor),
      entry=SimpleNamespace(entry_id='test'),legacy=SimpleNamespace(component=SimpleNamespace(deployment=controller)))
  tracker=module.Tracker(manager);tracker.config={'speaker_device_ids':[ROOM]};tracker.cursor_store=Store()
  observed={'schema':1,'collector':'installed','sample':{'boot_id':BOOT,'uptime_ms':120000},'observed_uptime_ms':120000,
      'received_utc':'2026-12-08T13:17:00+00:00','elapsed_ms':100,'cursor':{'boot_id':BOOT,'sequence':1},
      'events':[{'schema':1,'boot_id':BOOT,'sequence':1,'uptime_ms':0,'event':'boot','data':{'cause':'unknown'}}],
      'more':False,'gap':False,'boot':None}
  failed=False
  async def read(target,credentials,cursor):
   assert credentials=='PRIVATE_PASSWORD_SENTINEL'
   tracker.stopping=True
   if failed:
    raise OSError(errno.ENETUNREACH, 'PRIVATE_SSH_FAILURE_TEXT')
   return observed
  stub.read_tracking=read
  # Avoid the normal 30-second inter-poll sleep in the fixture only.
  real_sleep=module.asyncio.sleep
  async def no_sleep(*args):return None
  module.asyncio.sleep=no_sleep
  try:await tracker.speakers()
  finally:module.asyncio.sleep=real_sleep
  assert not tracker.journal.rejected
  assert tracker.previous_boot[ROOM]==BOOT
  event=next(row for row in tracker.journal.recent if row['event']=='speaker.event')
  assert event['data']['source_time_utc']=='2026-12-08T13:15:00+00:00'
  assert tracker.cursor_store.saved[ROOM]['anchor_uptime_ms']==120000
  failed=True;tracker.stopping=False;module.asyncio.sleep=no_sleep
  try:await tracker.speakers()
  finally:module.asyncio.sleep=real_sleep
  offline=tracker.journal.recent[-1]
  assert offline['event']=='speaker.poll_failed' and offline['room_id']==ROOM
  assert offline['data']['errno']==errno.ENETUNREACH
  assert 'PRIVATE_SSH_FAILURE_TEXT' not in str(offline)
  assert tracker.speaker_cursor[ROOM]['sequence']==1
  failed=False
  observed.update(sample={'boot_id':NEW,'uptime_ms':1000},observed_uptime_ms=1000,
      cursor={'boot_id':NEW,'sequence':2},events=[observed['events'][0]|{'boot_id':NEW,'sequence':2}],
      received_utc='2026-12-08T13:20:00+00:00')
  tracker.stopping=False;module.asyncio.sleep=no_sleep
  try:await tracker.speakers()
  finally:module.asyncio.sleep=real_sleep
  assert any(r['event']=='speaker.reboot' for r in tracker.journal.recent)
  assert 'PRIVATE_PASSWORD_SENTINEL' not in str(list(tracker.journal.recent))
  assert not tracker.journal.rejected
 print('PASS: read-only poll lifecycle, persistent cursors, reboot correlation, timestamp mapping and no credential logging')
asyncio.run(main())
