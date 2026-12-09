import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const mediaDevices = {};
const ctx = vm.createContext({TextEncoder, HTMLElement:class {}, navigator:{mediaDevices}, performance, setTimeout, clearTimeout});
vm.runInContext(readFileSync(new URL('../custom_components/intercom_m3_poc/frontend/panel.js', import.meta.url), 'utf8'), ctx);
const Panel = ctx.IntercomM3FrontendTest.IntercomM3PocPanel;
const speaker = {kind:'audioinput', label:'Speakerphone', deviceId:'speakerphone-id'};
const listedDefault = {kind:'audioinput', label:'Speakerphone', deviceId:'default'};

async function setup({android = true, webView = false, preference = 'speaker', devices = [listedDefault, speaker], rejectSpeaker = false, rejectMedia = false, mode = 'full_duplex'} = {}) {
  const panel = Object.assign(Object.create(Panel.prototype), {
    androidAudio:android, androidWebView:webView, phoneAudio:preference, callMode:mode, inflight:true, attempt:1, metrics:{},
  });
  const requests = [], stopped = [];
  mediaDevices.enumerateDevices = async () => devices;
  mediaDevices.getUserMedia = async ({audio}) => {
    const index = requests.push(audio);
    if ((audio.deviceId && rejectSpeaker) || (!audio.echoCancellation && rejectMedia)) throw Object.assign(new Error('gone'), {name:'NotFoundError'});
    if (index > 1) assert.deepEqual(stopped, webView ? [] : [1], 'Release the old microphone before starting a new one');
    return {index, getTracks:() => [{stop:() => stopped.push(index)}]};
  };
  await panel.openMicrophone(1);
  return {panel, requests, stopped};
}

const companion = await setup({webView:true});
assert.equal(companion.requests.length, 1, 'WebView loudspeaker must not first open a processed mic');
assert.equal(companion.requests[0].echoCancellation, false);
assert.equal(companion.requests[0].noiseSuppression, false);
assert.equal(companion.requests[0].autoGainControl, false);
assert.equal(companion.panel.metrics.outputRoute, 'android_media_audio_requested');
const companionFallback = await setup({webView:true, rejectMedia:true});
assert.equal(companionFallback.requests.length, 2);
assert.equal(companionFallback.requests[1].echoCancellation, true);
assert.equal(companionFallback.panel.metrics.outputRoute, 'android_system_fallback');
const paired = await setup();
assert.equal(paired.requests[1].deviceId.exact, speaker.deviceId);
assert.equal(paired.requests[1].echoCancellation, true);
assert.equal(paired.panel.stream.index, 2);
for (const fallback of [{devices:[listedDefault]}, {rejectSpeaker:true}]) {
  const result = await setup(fallback);
  const audio = result.requests.at(-1);
  assert.equal(audio.echoCancellation, false);
  assert.equal(audio.noiseSuppression, false);
  assert.equal(audio.autoGainControl, false);
  assert.equal(result.panel.stream.index, result.requests.length);
}
const systemFallback = await setup({devices:[], rejectMedia:true});
assert.equal(systemFallback.requests.length, 3);
assert.equal(systemFallback.requests[2].echoCancellation, true);
assert.equal(systemFallback.panel.stream.index, 3);
for (const original of [{android:false}, {preference:'system'}, {webView:true, preference:'system'}, {webView:true, mode:'speaker_only'}, {mode:'speaker_only'}]) {
  const result = await setup(original);
  assert.equal(result.requests.length, 1);
  assert.equal(result.requests[0].echoCancellation, true);
  assert.deepEqual(result.stopped, []);
}
const cancelled = Object.assign(Object.create(Panel.prototype), {attempt:1, inflight:true, render() {}});
let resolvePermission, released = false;
mediaDevices.getUserMedia = () => new Promise(resolve => { resolvePermission = resolve; });
const pending = cancelled.requestMicrophone(1, {});
cancelled.attempt++;
cancelled.inflight = false;
resolvePermission({getTracks:() => [{stop:() => { released = true; }}]});
await assert.rejects(pending, /CALL_ABORTED/);
assert.equal(released, true);
assert.equal(cancelled.stream, undefined);

console.log('PASS Android speakerphone and media routes, system/iPhone capture, and release after cancelled permission');

const originalOutput = {};
let stoppedOutputTracks = 0;
const outputBridge = {stream:{getTracks:() => [{stop:() => stoppedOutputTracks++}]}};
const outputs = new Set([originalOutput]);
const playback = {
  muted:false, currentTime:0, readyState:2, volume:1,
  setAttribute(){}, pause(){}, remove(){},
  events:{}, addEventListener(type, handler){this.events[type] = handler;},
};
ctx.document = {createElement:() => playback};
const playerPanel = Object.assign(Object.create(Panel.prototype), {
  attempt:1, callId:'test', inflight:true, metrics:{},
  ctx:{destination:originalOutput, createMediaStreamDestination:() => outputBridge},
  roomGain:{connect:destination => outputs.add(destination), disconnect:destination => outputs.delete(destination)},
  append(){}, render(){}, updateConnected(){},
});

let startPlayer;
playback.play = () => new Promise(resolve => { startPlayer = resolve; });
const switching = playerPanel.useAudioElement();
assert.equal(playback.muted, true);
assert.equal(outputs.has(originalOutput), true, 'original playout continues during startup');
startPlayer();
await switching;
assert.deepEqual([...outputs], [outputBridge]);
assert.equal(playback.muted, false);
playback.events.ended();
assert.deepEqual([...outputs], [originalOutput], 'a stopped player restores playout during the same call');
assert.equal(stoppedOutputTracks, 1);
assert.equal(playerPanel.outputAudio, null);
playback.play = async () => { throw new Error('play blocked'); };
await playerPanel.useAudioElement();
assert.deepEqual([...outputs], [originalOutput], 'a failed player leaves playout connected');
assert.equal(stoppedOutputTracks, 2);
assert.equal(playerPanel.callId, 'test');

console.log('PASS media player handoff, restoration, and startup failure without ending the call');
