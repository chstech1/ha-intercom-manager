"""Durability, gaps, privacy, and managed-room observations without an HA/browser process."""
import asyncio
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace

root = Path(__file__).resolve().parents[1] / 'custom_components/intercom_m3_poc'
spec = importlib.util.spec_from_file_location('tracking_test_subject', root / 'tracking.py')
mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
Journal, Tracker = mod.Journal, mod.Tracker
ROOM = '11111111-1111-4111-8111-111111111111'

# Resource and build evidence remains scalar even before the journal directory exists.
with tempfile.TemporaryDirectory() as temp:
    resources=mod.host_resources(Path(temp)/'not-created'/'journal')
    assert resources['journal_free_bytes']>0 and resources['max_rss_kb']>0
    mod.clean(resources);mod.clean(mod.provenance())
valid_audio={'capture_frames':10,'capture_peak':.5,'track_live':True,'soft_muted':False,
             'sample_rate':48000,'input_kind':'microphone','echo_cancellation':None}
assert mod.browser_audio(valid_audio)==valid_audio
for invalid in (valid_audio|{'deviceId':'SECRET'},valid_audio|{'capture_peak':2},
                valid_audio|{'capture_peak':float('nan')},valid_audio|{'capture_frames':True},
                valid_audio|{'track_live':'yes'},valid_audio|{'input_kind':[]},
                valid_audio|{'samples':[0,1]}):
    assert mod.browser_audio(invalid) is None

async def main():
    with tempfile.TemporaryDirectory() as temp:
        journal = Journal(Path(temp) / 'journal')
        journal.writer = asyncio.create_task(journal.run())
        journal.emit('ha.started', code='STARTED')
        journal.emit('room.transition', room_id=ROOM, state='online')
        journal.emit('room.transition', room_id=ROOM, state='offline')
        try:
            raise OSError(5, 'PASSWORD_SENTINEL https://secret.example/key')
        except OSError as error:
            journal.emit('ha.task_failed', **mod.fault(error))
        for field in ('password','pcm','authorization','access_token','nested'):
            journal.emit('poison', **{field: {'private_key': 'SENTINEL'} if field=='nested' else 'SENTINEL'})
        journal.emit('poison', detail='https://private.example/SECRET')
        assert journal.rejected == 6
        await journal.close()
        text = (Path(temp) / 'journal/events.jsonl').read_text()
        assert 'SENTINEL' not in text and 'secret.example' not in text
        rows = [json.loads(line) for line in text.splitlines()]
        assert len(rows) == 4 and rows[-1]['data']['errno'] == 5
        assert rows[-1]['data']['frames'] and rows[-1]['data']['error_type'] == 'OSError'
        restarted = Journal(Path(temp) / 'journal')
        page = restarted.query('2000','2100',2,ROOM)
        assert [r['data']['state'] for r in page['events']] == ['online','offline']
        all_rows = restarted.query('2000','2100',2)
        assert all_rows['more']
        second = restarted.query('2000','2100',2,cursor=all_rows['next_cursor'])
        assert not second['more'] and second['events'][0]['sequence'] == 3
        # Cursor order works even if wall time jumps backwards or repeats exactly.
        rows[1]['utc'] = rows[0]['utc']; rows[2]['utc'] = '2020-01-01T00:00:00+00:00'
        (Path(temp) / 'journal/events.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in rows))
        page = restarted.query('2000','2100',2)
        second = restarted.query('2000','2100',2,cursor=page['next_cursor'])
        assert [r['sequence'] for r in second['events']] == [3,4]
        missing = restarted.query('2000','2100',2,cursor={'ha_session':'0'*32,'sequence':9})
        assert not missing['cursor_found'] and not missing['events']
        assert (Path(temp) / 'journal').stat().st_mode & 0o777 == 0o700
        assert (Path(temp) / 'journal/events.jsonl').stat().st_mode & 0o777 == 0o600
        # Interrupted final line is diagnosed; preceding evidence survives.
        with (Path(temp) / 'journal/events.jsonl').open('a') as f: f.write('{broken\n')
        assert restarted.query('2000','2100',10)['invalid_lines'] == 1
        # Rotation retains a hard cap, and the archive can still be queried.
        rotate = Journal(Path(temp) / 'rotate', max_bytes=700, backups=2)
        for n in range(12):
            rotate.emit('room.heartbeat', room_id=ROOM, count=n)
        rotate.append(list(rotate.pending))
        paths = list((Path(temp) / 'rotate').iterdir())
        assert len(paths)==3 and all(p.stat().st_size<=700 for p in paths)
        retained = rotate.query('2000','2100',100)
        assert retained['events'][-1]['data']['count']==11 and len(retained['events'])<12
        # Slow storage never blocks producers; overflow is explicit and sequenced.
        overflow = Journal(Path(temp)/'overflow', queue_limit=2)
        for n in range(5): overflow.emit('room.heartbeat', count=n)
        assert overflow.dropped==3 and len(overflow.pending)==2
        # A failed write is visible, and the writer recovers on the next batch.
        failed = Journal(Path(temp)/'failure')
        real = failed.append
        def bad(batch): raise OSError('SECRET_DISK_MESSAGE')
        failed.append=bad; failed.writer=asyncio.create_task(failed.run())
        failed.emit('ha.started', code='STARTED'); await asyncio.sleep(.05)
        assert failed.write_failures==1 and failed.dropped==1
        failed.append=real; failed.emit('ha.recovered', code='STORAGE_RECOVERED')
        await failed.close(); assert 'STORAGE_RECOVERED' in (Path(temp)/'failure/events.jsonl').read_text()
        # A symlink never writes outside the private evidence directory.
        outside=Path(temp)/'outside';outside.write_text('keep')
        (Path(temp)/'symlink').mkdir();(Path(temp)/'symlink/events.jsonl').symlink_to(outside)
        unsafe=Journal(Path(temp)/'symlink');unsafe.emit('ha.started',code='STARTED')
        try: unsafe.append(list(unsafe.pending))
        except OSError: pass
        else: raise AssertionError('unsafe symlink accepted')
        assert outside.read_text()=='keep'
        # Crucial regression: the actual managed room gets sampled without an open page.
        runtime=SimpleNamespace(state='IDLE',reason='NONE',backend='real_endpoint',last_metrics={},
            session=SimpleNamespace(owner=None,clock=lambda:0),_notify_status=lambda:None,
            report_age_ms=lambda:0)
        present=True
        async def availability(): return present
        runtime.availability=availability
        runtime.room_status=lambda:{'busy':False,'muted':None}
        client=SimpleNamespace(closed=False,clock=SimpleNamespace(fresh=lambda now:True))
        task=SimpleNamespace(done=lambda:False)
        pool=SimpleNamespace(entries={ROOM:(client,[task])},last_errors={})
        manager=SimpleNamespace(hass=SimpleNamespace(config=SimpleNamespace(path=lambda *args:str(Path(temp)/'tracker'))),
            entry=SimpleNamespace(entry_id='test'),runtimes={ROOM:runtime},calls={},endpoint_pool=pool,notify=lambda:None)
        tracker=Tracker(manager)
        await tracker.sample();assert tracker.rooms[ROOM]['state']=='online'
        # The pool can retain the old entry briefly while the watchdog reconnects.
        task.done=lambda:True;pool.last_errors[ROOM]='ENDPOINT_PEER_EOF'
        present=False;await tracker.sample();assert tracker.rooms[ROOM]['state']=='offline'
        offline=tracker.rooms[ROOM]
        assert (offline['connection_present'],offline['clock_fresh'],offline['endpoint_code'])==(False,False,'ENDPOINT_PEER_EOF')
        pool.entries[ROOM]=(client,[]);pool.last_errors.clear()
        present=True;await tracker.sample();assert tracker.rooms[ROOM]['state']=='online'
        transitions=[r for r in tracker.journal.recent if r['event']=='room.transition']
        assert [r['data']['state'] for r in transitions]==['online','offline','online']
        assert all(r['room_id']==ROOM for r in transitions)
        async def broken():raise RuntimeError('PRIVATE_CONFIGURATION_SENTINEL')
        runtime.availability=broken;await tracker.sample()
        assert tracker.rooms[ROOM]['state']=='unknown'
        assert 'PRIVATE_CONFIGURATION' not in json.dumps(list(tracker.journal.recent))
        manager.runtimes.clear();await tracker.sample()
        assert ROOM not in tracker.rooms and tracker.journal.recent[-1]['event']=='room.removed'
        # A delayed speaker upload is searchable by HA-derived source time, with uncertainty.
        tracker.speaker_anchors[ROOM] = {'boot': {'utc':'2026-12-08T14:00:00+00:00',
            'uptime_ms':3600000, 'uncertainty_ms':100}}
        timing = tracker.source_time(ROOM, {'boot_id':'boot','uptime_ms':900000})
        assert timing['source_time_utc']=='2026-12-08T13:15:00+00:00'
        assert timing['source_time_uncertainty_ms']>=100
        assert tracker.source_time(ROOM, {'boot_id':'missing','uptime_ms':10})['timing']=='unmapped_boot'
        tracker.journal.emit('speaker.event', room_id=ROOM, **timing, code='NETWORK_OFFLINE')
        tracker.journal.append(list(tracker.journal.pending))
        window=tracker.journal.query('2026-12-08T13:00:00+00:00','2026-12-08T13:30:00+00:00',100,ROOM)
        assert any(e['data'].get('code')=='NETWORK_OFFLINE' for e in window['events'])
        # Call start/end UTC and duration survive a wall-clock correction.
        actual_monotonic=mod.time.monotonic
        try:
            mod.time.monotonic=lambda:100
            item={'call_id':'A'*22,'type':'browser','room_ids':[ROOM],
                  'started_at':1000,'ended_at':None,'duration_seconds':None,'outcome':'unfinished','reason':'IN_PROGRESS','timing':'in_progress'}
            tracker.call_log('started', item)
            mod.time.monotonic=lambda:102.5
            end=item|{'ended_at':1150,'duration_seconds':150,'outcome':'ended','reason':'OWNER_STOPPED','timing':'measured'}
            tracker.call_log('ended', end)
            logged=tracker.journal.recent[-1]
            assert logged['event']=='call.ended' and logged['data']['duration_seconds']==2.5
            assert end['duration_seconds']==2.5 and logged['data']['wall_duration_seconds']==150
            assert logged['data']['ended_at_utc'] and logged['data']['started_at_utc']
        finally:
            mod.time.monotonic=actual_monotonic

    print('PASS: durable timeline, rotation/cursors/gaps, privacy, disk failure, and managed-room tracking')

asyncio.run(main())
