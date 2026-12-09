import assert from 'node:assert/strict';import {readFileSync} from 'node:fs';import vm from 'node:vm';import {TextEncoder} from 'node:util';
let oldStopped=0,oldCleared=0,gainDisconnected=0;const freshTrack={addEventListener(){},stop(){}};const stream={getTracks:()=>[freshTrack]};
class AudioContext{constructor(){this.sampleRate=48000;this.state='running';this.destination={};this.audioWorklet={addModule:async()=>{}}}async resume(){} async close(){} addEventListener(){} createMediaStreamSource(){return {connect(){},disconnect(){}}} createGain(){return {gain:{value:1,setTargetAtTime(value){this.value=value}},connect(node){this.connectedTo=node},disconnect(){gainDisconnected++}}}}
class AudioWorkletNode{constructor(){this.port={postMessage(){}}}addEventListener(){}connect(node){this.connectedTo=node}disconnect(){}}
const c=vm.createContext({TextEncoder,performance:{now:()=>10000},HTMLElement:class{},setTimeout,clearTimeout,clearInterval,isSecureContext:true,location:{protocol:'https:'},document:{visibilityState:'visible'},navigator:{mediaDevices:{getUserMedia:async()=>stream}},AudioContext,AudioWorkletNode});
vm.runInContext(readFileSync(new URL('../custom_components/intercom_m3_poc/frontend/panel.js',import.meta.url),'utf8'),c);const P=c.IntercomM3FrontendTest.IntercomM3PocPanel,p=Object.create(P.prototype),nodes=new Map();p.shadowRoot={innerHTML:'',querySelector(s){if(!nodes.has(s))nodes.set(s,{setAttribute(){}});return nodes.get(s)}};let requests=[];
Object.assign(p,{panelConfig:{simulation:false},metrics:{simulation:false,backend:'ACTIVE_FULL',callMode:'full_duplex',server:{}},callMode:'full_duplex',rooms:[{deviceId:'room',name:'Room',available:true,busy:false}],selectedDeviceId:'room',micSensitivity:150,roomLevel:125,status:'Connected',callId:'old-call',ownerGeneration:'old-owner',browserId:'browser',inflight:true,attempt:1,softMuted:false,intervals:[],cleaning:false,playbackPending:[{old:true}],node:{port:{postMessage(x){if(x.type==='clear')oldCleared++}},disconnect(){}},stream:{getTracks:()=>[{stop(){oldStopped++}}]},_hass:{auth:{data:{access_token:'test-only'}},connection:{sendMessagePromise:async req=>{requests.push(req);return {call_id:'fresh-call',owner_generation:'fresh-owner',mode_generation:0}}}},subscribe:async()=>{},openMedia:async()=>{},inspectOutputs:async()=>{}});
await p.cleanup('Call ended: ENDPOINT_END_11',false);assert.equal(oldStopped,1);assert.equal(oldCleared,1);assert.equal(p.playbackPending.length,0);assert.equal(requests.length,0);assert.equal(p.callId,null);
p.rooms[0].available=false;await nodes.get('#call').onclick();assert.equal(requests.length,0,'offline room must not start');p.rooms[0].available=true;await nodes.get('#call').onclick();assert.equal(requests.length,2);assert.equal(requests[1].type,'intercom_native/call_diagnostic');assert.equal(requests[1].call_id,'fresh-call');assert.equal(requests[0].type,'intercom_native/start');assert.equal(requests[0].device_id,'room');assert.equal(requests[0].mode,'full_duplex');assert.equal('call_id' in requests[0],false);assert.equal('owner_generation' in requests[0],false);assert.equal(p.callId,'fresh-call');assert.equal(p.ownerGeneration,'fresh-owner');
assert.equal(p.micGain.gain.value,1.5);
assert.equal(p.roomGain.gain.value,1.25);
assert.equal(p.micGain.connectedTo,p.node);
assert.equal(p.node.connectedTo,p.roomGain);
assert.equal(p.roomGain.connectedTo,p.ctx.destination);
const sensitivity=nodes.get('#mic-sensitivity');
Object.assign(sensitivity,{value:'75',valueAsNumber:75});
sensitivity.oninput();
assert.equal(p.micGain.gain.value,.75,'active capture gain follows sensitivity');
const roomLevel=nodes.get('#room-level');
Object.assign(roomLevel,{value:'200',valueAsNumber:200});
roomLevel.oninput();
assert.equal(p.roomGain.gain.value,2,'incoming room audio follows the room slider');
assert.equal(p.micGain.gain.value,.75,'room slider does not change the phone mic');
await p.cleanup('USER_HANGUP',false);
assert.equal(gainDisconnected,2);
assert.equal(p.roomGain,null);
assert.equal(p.micGain,null);
console.log('PASS: explicit retry clears old stream/PCM, checks room, issues normal fresh start with retained room/mode and no prior owner');
