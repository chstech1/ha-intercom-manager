"""Execute the real shell collector against a Linux metadata fixture, never a speaker."""
import hashlib,importlib.util,json,os,subprocess,sys,tempfile,time,types
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
component=ROOT/'custom_components/intercom_m3_poc'
package=types.ModuleType('tracker_fixture');package.__path__=[str(component)];sys.modules['tracker_fixture']=package
stub=types.ModuleType('tracker_fixture.speaker_deployment')
class PreflightError(ValueError):pass
stub.PreflightError=PreflightError;stub._run_fixed=None;sys.modules[stub.__name__]=stub
spec=importlib.util.spec_from_file_location('tracker_fixture.speaker_tracking',component/'speaker_tracking.py')
subject=importlib.util.module_from_spec(spec);spec.loader.exec_module(subject)
collector=ROOT/'diagnostics/speaker/collector.sh'
assert collector.read_bytes()==(component/'speaker_collector.sh').read_bytes()
assert hashlib.sha256(collector.read_bytes()).hexdigest()==subject.COLLECTOR_SHA256
boot='11111111-1111-4111-8111-111111111111'
other='22222222-2222-4222-8222-222222222222'
with tempfile.TemporaryDirectory(prefix='intercom-tracking-fixture.',dir='/tmp') as folder:
 root=Path(folder)
 def write(name,value):
  p=root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(value)
 write('.fixture','tracking-fixture-v1')
 write('proc/sys/kernel/random/boot_id',boot)
 write('proc/uptime','123.45 2\n');write('proc/meminfo','MemAvailable: 10000 kB\n');write('proc/loadavg','0.12 0.1 0.0 1/20 100\n')
 write('proc/net/wireless','wlan0: 0000 70. -47. -256\n')
 write('proc/net/route','Iface Destination Gateway Flags\nwlan0 00000000 00000000 0003\n')
 write('proc/net/tcp','sl local_address rem_address st\n0: 00000000:17A6 00000000:0000 0A\n')
 for key,value in {'carrier':1,'statistics/rx_bytes':100,'statistics/tx_bytes':200,'statistics/rx_errors':0,'statistics/tx_errors':1,'statistics/rx_dropped':2,'statistics/tx_dropped':3}.items():write('sys/class/net/wlan0/'+key,str(value))
 write('pids/linux-voice-assistant-cpp','42');write('proc/42/stat',' '.join(['42','(voice)','S']+['0']*18+['777'])+'\n')
 env=os.environ|{'INTERCOM_DIAGNOSTICS_ROOT':folder}
 def run(*args, timeout=12):return subprocess.run(['/bin/sh',str(collector),*args],env=env,capture_output=True,text=True,timeout=timeout)
 sampled=run('sample')
 if sampled.returncode:
  debug=subprocess.run(['/bin/sh','-x',str(collector),'sample'],env=env,capture_output=True,text=True)
  raise AssertionError(debug.stderr[-7000:])
 sample=json.loads(sampled.stdout);assert sample['voice']['pid']==42 and sample['voice']['start_ticks']==777
 assert sample['voice']['cpu_ticks']==0 and sample['voice']['rss_kb'] is None
 assert sample['wifi_signal_dbm']==-47 and sample['wifi_carrier']==1 and sample['default_route']
 assert sample['native_listener']==1 and sample['rx_drops']==2
 assert not sample['pulse_query'] and 'pcm' not in sample
 assert sample['alsa_capture_hw_ptr'] is None and sample['disk_free_kb'] is None
 assert len(sample)<=64
 write('proc/42/status','VmRSS: 2048 kB\nThreads: 3\n')
 write('proc/42/fd/0','');write('proc/42/fd/1','')
 write('proc/asound/card0/pcm2c/sub0/status','state: RUNNING\nhw_ptr: 1024\nappl_ptr: 1536\n')
 detailed=json.loads(run('sample').stdout)
 assert detailed['voice']['rss_kb']==2048 and detailed['voice']['threads']==3 and detailed['voice']['fd_count']==2
 assert detailed['alsa_capture_hw_ptr']==1024 and detailed['alsa_capture_app_ptr']==1536

 def start():
  latest=root/'tmp/intercom-diagnostics/latest.json'
  journal=root/'data/intercom-diagnostics/events.jsonl'
  prior_size=journal.stat().st_size if journal.exists() else 0
  previous_stamp=latest.stat().st_mtime_ns if latest.exists() else None
  p=subprocess.Popen(['/bin/sh',str(collector),'run'],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
  deadline=time.monotonic()+5
  while (not latest.exists() or latest.stat().st_mtime_ns==previous_stamp
         or b'"event":"transition"' not in journal.read_bytes()[prior_size:]
         or (root/'tmp/intercom-diagnostics/write.lock').exists()):
   if p.poll() is not None:raise AssertionError(p.stderr.read().decode())
   assert time.monotonic()<deadline
   time.sleep(.02)
  return p
 p=start();p.terminate();p.communicate(timeout=8)
 exported=run('export','none','0')
 if exported.returncode:
  debug=subprocess.run(['/bin/sh','-x',str(collector),'export','none','0'],env=env,capture_output=True,text=True)
  raise AssertionError(debug.stderr[-10000:])
 data=json.loads(exported.stdout);data.update(collector='installed',observed_uptime_ms=123450)
 validated=subject.parse_observation(json.dumps(data).encode(),None)
 assert validated['sample']['sample_age_ms']==0 and validated['boot']['event']=='boot'
 cursor=validated['cursor'];assert cursor['sequence']>=2
 # A collector restart in the same boot must not claim a new boot.
 oldcount=len([e for e in data['events'] if e['event']=='boot'])
 p=start();time.sleep(.1);p.terminate();p.communicate(timeout=8)
 again=json.loads(run('export',cursor['boot_id'],str(cursor['sequence'])).stdout)
 assert all(e['event']!='boot' for e in again['events'])
 # A real changed boot id creates durable evidence; never labels it power loss.
 # An interrupted sequence write must not prevent the collector from starting.
 write('data/intercom-diagnostics/sequence','')
 write('proc/sys/kernel/random/boot_id',other)
 p=start();time.sleep(.1);p.terminate();p.communicate(timeout=8)
 after=json.loads(run('export',cursor['boot_id'],str(cursor['sequence'])).stdout)
 assert after['boot']['boot_id']==other and after['boot']['data']['previous_boot_id']==boot
 assert after['boot']['sequence'] > cursor['sequence']
 assert after['boot']['data']['cause']=='unknown'
 sequences=[e['sequence'] for e in after['events']];assert sequences==sorted(set(sequences))
 # WPA association edges use device uptime, independent of the snapshot cadence.
 before_wifi = int((root/'data/intercom-diagnostics/sequence').read_text())
 assert run('wlan0', 'DISCONNECTED').returncode == 0
 assert run('wlan0', 'DISCONNECTED').returncode == 0
 write('proc/uptime', '127.95 2\n')
 assert run('wlan0', 'CONNECTED').returncode == 0
 wifi = json.loads(run('export', other, str(before_wifi)).stdout)
 wifi.update(collector='installed', observed_uptime_ms=127950)
 edges = subject.parse_observation(json.dumps(wifi).encode(), {'sequence': before_wifi})['events']
 assert [(edge['event'], edge['uptime_ms'], edge['data']) for edge in edges] == [
  ('wifi_disconnected', 123450, {'code': 'WPA_DISCONNECTED'}),
  ('wifi_reconnected', 127950, {'code': 'WPA_CONNECTED', 'outage_ms': 4500}),
 ]
 write('proc/uptime', '123.45 2\n')
 # More than one page replays in sequence without re-reading earlier boots forever.
 journal=root/'data/intercom-diagnostics/events.jsonl'
 rows=[json.loads(l) for l in journal.read_text().splitlines()]
 last=rows[-1]['sequence']
 rows += [rows[-1]|{'sequence':last+i+1} for i in range(40)]
 journal.write_text(''.join(json.dumps(r)+'\n' for r in rows))
 page=json.loads(run('export','none','0').stdout)
 assert page['more'] and len(page['events'])==12
 page2=json.loads(run('export',page['cursor']['boot_id'],str(page['cursor']['sequence'])).stdout)
 assert page2['events'][0]['sequence']>page['events'][-1]['sequence']
 # A truncated last line is not allowed to poison subsequent exports.
 with journal.open('a') as stream:stream.write('{truncated')
 recovered=run('export','none','0');assert recovered.returncode==0,recovered.stderr
 assert json.loads(recovered.stdout)['events']
 # The next event is readable even when the partial line omitted its newline.
 assert run('wlan0', 'DISCONNECTED').returncode == 0
 tail=json.loads(run('export',other,str(rows[-1]['sequence'])).stdout)
 assert tail['events'][-1]['event']=='wifi_disconnected'
 # A cursor beyond the retained sequence is an explicit reset, not an empty healthy history.
 reset=json.loads(run('export',other,'99999999').stdout)
 assert reset['reset'] and reset['gap'] and reset['events']

 # Metadata parser refuses secret payloads and repeated sequence numbers.
 for mutation in (lambda d:d['sample'].update(password='SECRET'),lambda d:d['sample'].update(boot_id='BAD'),lambda d:d.update(events=d['events']*2)):
  poisoned=json.loads(json.dumps(data));mutation(poisoned)
  try:subject.parse_observation(json.dumps(poisoned).encode(),None)
  except PreflightError:pass
  else:raise AssertionError('invalid remote metadata accepted')
 stale=json.loads(json.dumps(data));stale['observed_uptime_ms']+=40000
 assert subject.parse_observation(json.dumps(stale).encode(),None)['sample']['collector_stale']
 # Oversized collector journal rolls, preserving the old file.
 journal.write_text((json.dumps(rows[-1])+'\n') * (2097152//(len(json.dumps(rows[-1]))+1)+2))
 assert journal.stat().st_size>2097152
 marked=run('mark-reboot', timeout=45);assert marked.returncode==0,marked.stderr
 assert (root/'data/intercom-diagnostics/events.jsonl.1').exists()
 assert json.loads(journal.read_text())['event']=='software_reboot_requested'
 # Failed journal sequencing is reported from RAM, even without a health snapshot.
 (root/'data/intercom-diagnostics/sequence.new').mkdir()
 failed=run('mark-reboot');assert failed.returncode!=0
 assert (root/'tmp/intercom-diagnostics/last_fault').read_text().strip()=='SEQUENCE_WRITE_FAILED'
 (root/'tmp/intercom-diagnostics/latest.json').unlink()
 missing=json.loads(run('export','none','0').stdout)
 assert missing['sample']['sample_missing'] and missing['sample']['collector_fault_count']>=1
 assert missing['sample']['collector_fault_code']=='SEQUENCE_WRITE_FAILED'
 missing.update(collector='installed',observed_uptime_ms=123450)
 assert subject.parse_observation(json.dumps(missing).encode(),None)['sample']['sample_missing']
 # Unknown roots and untrusted symlink outputs never pass the helper's boundary.
 denied=subprocess.run(['/bin/sh',str(collector),'sample'],env=env|{'INTERCOM_DIAGNOSTICS_ROOT':'/tmp'},capture_output=True)
 assert denied.returncode==78
print('PASS: real shell sampling, durable boot identity, ordered catch-up, rotation, and metadata rejection')
