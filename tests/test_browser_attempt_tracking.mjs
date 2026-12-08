import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
import {TextEncoder} from 'node:util';
const requests=[];
const context=vm.createContext({TextEncoder,HTMLElement:class{},setTimeout,clearTimeout,clearInterval,
 performance:{now:()=>100},isSecureContext:false,location:{protocol:'http:'},
 document:{visibilityState:'visible'}});
const source=readFileSync(new URL('../custom_components/intercom_m3_poc/frontend/panel.js',import.meta.url),'utf8');
vm.runInContext(source+'\nglobalThis.Subject=IntercomM3PocPanel;',context);
const panel=Object.create(context.Subject.prototype);
Object.assign(panel,{browserId:'A'.repeat(22),selectedDeviceId:'11111111-1111-4111-8111-111111111111',
 _hass:{connection:{sendMessagePromise:async m=>{requests.push(m);return {accepted:true}}}},render(){}});
await panel.call(false);await new Promise(setImmediate);
assert.equal(requests.at(-1).code,'SECURE_HTTPS_REQUIRED');
assert.ok(requests.every(r=>r.type==='intercom_native/browser_attempt'));
assert.equal(panel.status,'Secure HTTPS ingress is required for audio testing.');
assert.equal(requests.at(-1).secure_context,false);
assert.equal(requests.at(-1).attempt_id,'A'.repeat(22)+'.1');
context.isSecureContext=true;context.location.protocol='https:';context.document.visibilityState='hidden';
await panel.call(true);await new Promise(setImmediate);
assert.equal(requests.at(-1).code,'PAGE_HIDDEN');
assert.equal(requests.at(-1).synthetic_silence,true);
assert.equal(requests.at(-1).attempt_id,'A'.repeat(22)+'.2');
assert.ok(!JSON.stringify(requests).includes('http:'));
console.log('PASS: early HTTP/hidden-page attempts are recorded without requesting microphone access or logging URLs');
