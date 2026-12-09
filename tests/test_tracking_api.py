"""Trace endpoints enforce room permission, strict input, bounded rate and admin export."""
import ast,asyncio,importlib.util,sys,types
from pathlib import Path
from types import SimpleNamespace
ROOT=Path(__file__).resolve().parents[1]/'custom_components/intercom_m3_poc'
pkg=types.ModuleType('tracking_api_fixture');pkg.__path__=[str(ROOT)];sys.modules[pkg.__name__]=pkg
class Refused(ValueError):pass
ns={'__name__':'tracking_api_fixture.manager_api','__package__':'tracking_api_fixture','Refused':Refused,
    'admin':lambda user:None if user.is_admin else (_ for _ in ()).throw(Refused('NOT_AUTHORIZED'))}
source=ast.parse((ROOT/'manager_api.py').read_text());names={'tracking_query','tracking_configure','browser_attempt','reconnect_room'}
exec(compile(ast.Module(body=[n for n in source.body if isinstance(n,ast.AsyncFunctionDef) and n.name in names],type_ignores=[]),'manager_api.py','exec'),ns)
ROOM='11111111-1111-4111-8111-111111111111'
class Tracker:
 def __init__(self):self.events=[]
 def emit(self,*args,**kw):self.events.append((args,kw))
async def main():
 tracker=Tracker();manager=SimpleNamespace(tracking=tracker,permitted=lambda u,r:False,runtimes={ROOM:object()})
 user=SimpleNamespace(is_admin=False,id='user')
 msg={'room_id':ROOM,'attempt_id':'A'*22+'.1','code':'SECURE_HTTPS_REQUIRED','elapsed_ms':10,
      'secure_context':False,'visible':True,'synthetic_silence':False,
      'frontend_build':'0.5.0b8-tracking-r2-home-lab'}
 try:await ns['browser_attempt'](manager,user,None,None,msg)
 except Refused as e:assert str(e)=='NOT_AUTHORIZED'
 else:raise AssertionError('nonpermitted writer')
 user.is_admin=True
 accepted=await ns['browser_attempt'](manager,user,None,None,msg);assert accepted['accepted']
 assert tracker.events[-1][1]['code']=='SECURE_HTTPS_REQUIRED'
 assert tracker.events[-1][1]['frontend_build']==msg['frontend_build']
 for i in range(59):await ns['browser_attempt'](manager,user,None,None,msg)
 assert not (await ns['browser_attempt'](manager,user,None,None,msg))['accepted']
 assert len(tracker.events)==60 and len(tracker.browser_rates)==1
 for bad in (msg|{'code':'password SECRET'},msg|{'attempt_id':'SECRET'},msg|{'elapsed_ms':-1}):
  try:await ns['browser_attempt'](manager,user,None,None,bad)
  except Refused:pass
  else:raise AssertionError('invalid browser report')
 user.is_admin=False
 for name,payload in [('tracking_query',{'after':'2026-12-08T08:00:00-05:00','before':'2026-12-08T08:30:00-05:00'}),('tracking_configure',{'speaker_device_ids':[]})]:
  try:await ns[name](manager,user,None,None,payload)
  except Refused as e:assert str(e)=='NOT_AUTHORIZED'
  else:raise AssertionError('nonadmin export/configuration')
 async def reconnect(room_id):
  assert room_id==ROOM
  return {'room_id':room_id,'ready':True}
 manager.reconnect_room=reconnect
 try:await ns['reconnect_room'](manager,user,None,None,{'room_id':ROOM})
 except Refused as e:assert str(e)=='NOT_AUTHORIZED'
 else:raise AssertionError('nonadmin speaker reconnect')
 user.is_admin=True
 assert (await ns['reconnect_room'](manager,user,None,None,{'room_id':ROOM}))['ready']
 print('PASS: permission boundary, rate limits, invalid metadata and admin-only export/configuration')
asyncio.run(main())
# PCM scalars discriminate silence, live levels and clipping without retaining audio.
spec=importlib.util.spec_from_file_location('level_fixture',ROOT/'endpoint.py');module=importlib.util.module_from_spec(spec);sys.modules[spec.name]=module;spec.loader.exec_module(module)
import struct
levels=module.AudioLevels();levels.observe(bytes(1024));assert levels.summary()['nonzero_frames']==0
levels.observe(struct.pack('<512h',*([1000,-1000]*256)));assert levels.summary()['last_rms']==1000
levels.observe(struct.pack('<512h',*([32767,-32768]*256)));assert levels.summary()['clipped_samples']==512
assert levels.summary()['nonzero_frames']==2 and levels.summary()['frames']==3
assert all(isinstance(v,(int,float)) for v in levels.summary().values())
print('PASS: numeric silence/nonzero/clipping summaries, no stored samples')
