const TYPES = { ATTACH: 1, ATTACH_OK: 2, AUDIO: 3, READY: 4, PING: 5, PONG: 6, TERMINATE: 7, ERROR: 8 };
const LENGTHS = new Map([[1, 72], [2, 26], [3, 1042], [4, 8], [5, 16], [6, 32], [7, 2], [8, 2]]);
const FRAME_BYTES = 1046;
const MAX_BUFFERED = FRAME_BYTES * 3;
const text = new TextEncoder();

// A nonresponsive HA command has no public cancellation API. Keep at most one
// diagnostic request per connection, across panels and calls, until it settles.
const diagnosticConnections = globalThis[Symbol.for("intercom_m3_poc.diagnosticConnections")] ||= new WeakSet();
const diagnosticQueued = globalThis[Symbol.for("intercom_m3_poc.diagnosticQueued")] ||= new WeakMap();
function sendCallDiagnostic(connection, message, priority = false) {
  if (!connection) return;
  if (diagnosticConnections.has(connection)) {
    const previous=diagnosticQueued.get(connection);
    if ((message.terminal || priority || !Object.prototype.hasOwnProperty.call(message,"playback_frames")) && (!previous?.terminal || message.terminal)) diagnosticQueued.set(connection,message);
    return;
  }
  diagnosticConnections.add(connection);
  const release=()=>{diagnosticConnections.delete(connection);const queued=diagnosticQueued.get(connection);diagnosticQueued.delete(connection);if(queued)sendCallDiagnostic(connection,queued,true);};
  try {
    Promise.resolve(connection.sendMessagePromise(message)).then(
      release, release);
  } catch { release(); }
}

// Attempt metadata also covers failures before microphone permission or call admission.
// Shared coalescing bounds a nonresponsive HA connection; no URL, UA or exception text is sent.
function reportAttempt(panel, code, silent) {
  if (!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(panel.selectedDeviceId || "") ||
      !/^[A-Za-z0-9_-]{22}\.[0-9]{1,10}$/.test(panel.attemptTrace || "")) return;
  const elapsed = Math.min(3600000, Math.max(0, Math.round(performance.now() - panel.attemptTraceStart)));
  const message = {type:"intercom_native/browser_attempt", room_id:panel.selectedDeviceId,
    attempt_id:panel.attemptTrace, code, elapsed_ms:elapsed, frontend_build:"0.5.0b8-tracking-r2-home-lab",
    secure_context: Boolean(isSecureContext && location.protocol === "https:"),
    visible:document.visibilityState === "visible", synthetic_silence:Boolean(silent)};
  sendCallDiagnostic(panel._hass?.connection, message, true);
}

function browserAudio(panel) {
  const track = panel.stream?.getAudioTracks?.()[0];
  let settings = {}; try { settings = track?.getSettings?.() || {}; } catch {}
  const count = key => Number.isSafeInteger(panel.metrics[key]) && panel.metrics[key] >= 0 ? panel.metrics[key] : 0;
  const ms = value => Number.isFinite(value) ? Math.min(60000, Math.max(0, Math.round(value * 1000))) : 0;
  return {capture_frames:count("captureFrames"), nonzero_capture_frames:count("nonzeroCaptureFrames"),
    rendered_frames:count("renderedFrames"), tx_drops:count("txDrops"), rx_drops:count("rxDrops"),
    capture_peak:Number.isFinite(panel.metrics.capturePeak) ? Math.min(1, Math.max(0, panel.metrics.capturePeak / 32768)) : 0,
    sample_rate:panel.ctx?.sampleRate || 0, output_latency_ms:ms(panel.ctx?.outputLatency),
    base_latency_ms:ms(panel.ctx?.baseLatency), socket_buffer_bytes:panel.ws?.bufferedAmount || 0,
    soft_muted:Boolean(panel.softMuted), track_enabled:track ? Boolean(track.enabled) : null,
    track_muted:track ? Boolean(track.muted) : null, track_live:track ? track.readyState === "live" : null,
    echo_cancellation:typeof settings.echoCancellation === "boolean" ? settings.echoCancellation : null,
    noise_suppression:typeof settings.noiseSuppression === "boolean" ? settings.noiseSuppression : null,
    automatic_gain:typeof settings.autoGainControl === "boolean" ? settings.autoGainControl : null,
    output_ready:Boolean(panel.outputReady()), using_output_element:Boolean(panel.outputAudio),
    input_kind:["microphone","synthetic_silence"].includes(panel.metrics.callerInput) ? panel.metrics.callerInput : "unknown"};
}

function b64url(value, bytes) {
  if (typeof value !== "string" || value.length !== Math.ceil(bytes * 4 / 3) || !/^[A-Za-z0-9_-]+$/.test(value)) throw new Error("INVALID_IDENTITY");
  const raw = atob(value.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((value.length + 3) % 4));
  if (raw.length !== bytes) throw new Error("INVALID_IDENTITY");
  const decoded = Uint8Array.from(raw, c => c.charCodeAt(0));
  const canonical = btoa(String.fromCharCode(...decoded)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  if (canonical !== value) throw new Error("INVALID_IDENTITY");
  return decoded;
}

function randomId() {
  const raw = crypto.getRandomValues(new Uint8Array(16));
  return btoa(String.fromCharCode(...raw)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function generation(value) {
  if (typeof value !== "string" || !/^[0-9a-f]{16}$/.test(value)) throw new Error("INVALID_GENERATION");
  return BigInt(`0x${value}`);
}

function frame(type, payload) {
  if (payload.byteLength !== LENGTHS.get(type)) throw new Error("INVALID_FRAME");
  const out = new Uint8Array(payload.byteLength + 4);
  const view = new DataView(out.buffer);
  view.setUint8(0, type); view.setUint8(1, 1); view.setUint16(2, payload.byteLength, true);
  out.set(new Uint8Array(payload.buffer, payload.byteOffset, payload.byteLength), 4);
  return out;
}

function parseFrame(data) {
  if (!(data instanceof ArrayBuffer) || data.byteLength < 4) throw new Error("INVALID_FRAME");
  const view = new DataView(data);
  const type = view.getUint8(0), length = view.getUint16(2, true);
  if (view.getUint8(1) !== 1 || LENGTHS.get(type) !== length || data.byteLength !== length + 4) throw new Error("INVALID_FRAME");
  return { type, view: new DataView(data, 4), bytes: new Uint8Array(data, 4) };
}

function writeU64(view, offset, value) { view.setBigUint64(offset, BigInt(value), true); }
function nowUs() { return BigInt(Math.floor(performance.now() * 1000)); }
function canQueueAudio(bufferedAmount) { return bufferedAmount + FRAME_BYTES <= MAX_BUFFERED; }
function mediaCloseReason(reason) { return typeof reason==="string"&&/^[A-Z][A-Z0-9_]{0,63}$/.test(reason) ? `Call ended: ${reason}` : "Media connection closed."; }
function safeServerMetrics(value) {
  const source=value&&typeof value==="object"?value:{};
  const result={};
  for(const key of ["uplink_frames","downlink_frames","stale_drops","queue_drops","endpoint_sink_frames","endpoint_capture_frames","endpoint_audio_prior_age_max_ms","endpoint_audio_transit_age_max_ms","endpoint_clock_uncertainty_ms","endpoint_audio_stale_drops","browser_uplink_age_max_ms","endpoint_tx_queue_hold_max_ms","browser_downlink_queue_hold_max_ms","browser_downlink_age_max_ms","browser_clock_rejected_samples","browser_clock_rejected_uncertainty_max_ms","endpoint_clock_rejected_samples","endpoint_clock_rejected_uncertainty_max_ms"]){if(Number.isSafeInteger(source[key])&&source[key]>=0)result[key]=source[key];}
  if(typeof source.simulation==="boolean")result.simulation=source.simulation;
  if(typeof source.room_mic_muted==="boolean")result.room_mic_muted=source.room_mic_muted;
  return result;
}
function audioPreference(key, value) {
  try {
    if (value === undefined) return localStorage.getItem(`intercom.${key}`);
    localStorage.setItem(`intercom.${key}`, String(value));
  } catch { /* The settings still work when browser storage is unavailable. */ }
}
function audioLevel(key) {
  const level = Number(audioPreference(key));
  return level >= 25 && level <= 300 ? level : 100;
}
function levelSlider(id, value, label, help) {
  return `<div class="sensitivity"><label for="${id}">${label}</label><span id="${id}-value" aria-hidden="true">${value}%</span></div>
    <input id="${id}" type="range" min="25" max="300" step="5" value="${value}" aria-valuetext="${value} percent" aria-describedby="${id}-help">
    <small id="${id}-help">${help}</small>`;
}
function bounded(promise, ms, reason) { let timer; return Promise.race([promise, new Promise((_, reject) => { timer = setTimeout(() => reject(new Error(reason)), ms); })]).finally(() => clearTimeout(timer)); }

class ClockRelation {
  constructor(clock = () => performance.now()) { this.now = clock; this.pending = new Map(); this.updated = 0; this.offset = 0; this.uncertainty = Infinity; this.lastT1 = 0n; this.lastT2 = 0n; this.lastPeerSend = -Infinity; this.rejectedSamples=0; this.rejectedUncertaintyMax=0; }
  ping(challenge = null) {
    const payload = new ArrayBuffer(16), view = new DataView(payload), random = challenge === null ? crypto.getRandomValues(new Uint8Array(8)) : null, nonce = challenge === null ? new DataView(random.buffer).getBigUint64(0, true) : BigInt(`0x${challenge}`), t1 = BigInt(Math.floor(this.now() * 1000));
    if (this.pending.has(nonce.toString())) throw new Error("CLOCK_INVALID");
    writeU64(view, 0, nonce); writeU64(view, 8, t1); this.pending.set(nonce.toString(), t1); while (this.pending.size > 3) this.pending.delete(this.pending.keys().next().value); return frame(TYPES.PING, new Uint8Array(payload));
  }
  pong(view) {
    const nonce = view.getBigUint64(0, true), t1 = view.getBigUint64(8, true), t2 = view.getBigUint64(16, true), t3 = view.getBigUint64(24, true), t4 = BigInt(Math.floor(this.now() * 1000));
    if (this.pending.get(nonce.toString()) !== t1 || t3 < t2 || t4 < t1 || t1 < this.lastT1 || t2 < this.lastT2) throw new Error("CLOCK_INVALID");
    this.pending.delete(nonce.toString());
    const rtt = Number((t4 - t1) - (t3 - t2));
    if (rtt < 0) throw new Error("CLOCK_INVALID");
    const candidateOffset = (Number(t2 - t1) + Number(t3 - t4)) / 2;
    const resolution = 1000; // Conservative 1 ms browser timer-resolution bound.
    const candidateUncertainty = Math.max(rtt / 2, resolution) + Math.ceil((rtt + 3_000_000) * 0.0002) + resolution;
    if(candidateUncertainty>500000){this.rejectedSamples++;this.rejectedUncertaintyMax=Math.max(this.rejectedUncertaintyMax,candidateUncertainty);return false;}
    this.offset = candidateOffset; this.uncertainty = candidateUncertainty;
    this.lastT1 = t1; this.lastT2 = t2; this.updated = this.now();
    return true;
  }
  fresh() { return this.updated > 0 && this.now() - this.updated <= 3000; }
  ageUpper(sent, prior, jitterUs) {
    if (!this.fresh()) throw new Error("CLOCK_STALE");
    const peerSend=Number(sent), mapped = peerSend - this.offset, localNow = this.now() * 1000, transit = localNow - mapped;
    if (peerSend < this.lastPeerSend || transit < -this.uncertainty || mapped < 0) throw new Error("CLOCK_INVALID");
    this.lastPeerSend=peerSend;
    return Number(prior) + Math.max(0, transit) + this.uncertainty + jitterUs;
  }
}

class IntercomM3PocPanel extends HTMLElement {
  constructor() {
    super(); this.attachShadow({ mode: "open" }); this.browserId = randomId(); this.panelConfig={simulation:true,backend:"simulation"}; this.status = "Ready"; this.softMuted = false; this.callMode="full_duplex"; this.metrics = this.emptyMetrics(); this.rooms=[]; this.selectedDeviceId=""; this.roomLoad="unknown"; this.attempt = 0; this.inflight = false; this.cleaning = false;
    this.micSensitivity = audioLevel("micSensitivity");
    this.roomLevel = audioLevel("roomLevel");
    this.androidAudio = /Android/i.test(navigator.userAgent) && /Chrome\//i.test(navigator.userAgent);
    this.androidWebView = this.androidAudio && /Home Assistant\/|; wv\)/i.test(navigator.userAgent);
    this.phoneAudio = audioPreference("phoneAudio") === "system" ? "system" : "speaker";
    this.render();
    this.onPageHide = () => this.cleanup("PAGE_HIDDEN", true);
    this.onVisibility = () => { if (document.visibilityState !== "visible") this.cleanup("PAGE_HIDDEN", true); };
  }
  emptyMetrics() { return { pocVersion: this.panelConfig?.version || "0.4.10", frontendBuild:"0.4.10", callerInput:"unknown", callMode:this.callMode||"full_duplex", admissionAvailable:null, admissionBusy:null, simulation: this.panelConfig?.simulation!==false, endpointBackend:this.panelConfig?.backend||"simulation", path: "unknown", audioAgeLimitUs: 2000000, captureFrames: 0, capturePeak: 0, nonzeroCaptureFrames: 0, renderedFrames: 0, txDrops: 0, rxDrops: 0, staleDrops: 0, clockStaleDrops: 0, browserClockRejectedSamples: 0, browserClockRejectedUncertaintyMaxUs: 0, admissionExpiredDrops: 0, mainQueueDrops: 0, workletQueueDrops: 0, workletDeadlineDrops: 0, receivedMediaAgeMaxUs: 0, workletQueueResidenceMaxUs: 0, clockUncertaintyUs: 0, outputLeadUs: 0, baseLatencyUs: 0, outputLatencyUs: 0, clockFresh: false, backend: "IDLE", server: {}, physicalIoLatency: "unproven", acousticLatency: "unproven", outputRoute: "unknown" }; }
  setConfig(config) { if(this.callId||this.inflight||this.cleaning){this.pendingConfig={...this.pendingConfig,...config};return;} const previousDeviceId=this.panelConfig.device_id; this.panelConfig={...this.panelConfig,...config}; this.metrics=this.emptyMetrics(); if(config?.device_id&&config.device_id!==previousDeviceId)this.selectedDeviceId=String(config.device_id); this.render(); }
  set panel(value) { if (!this.callId && !this.inflight) this.setConfig(value?.config || {}); }
  set hass(value) {
    const previous = this._hass?.connection, next = value?.connection;
    this._hass = value;
    if (previous === next) return;
    this.roomRequest = Symbol();
    if (previous) this.rooms = [];
    this.roomLoad = "unknown";
    if (previous && this.roomControlLost) previous.removeEventListener?.("disconnected", this.roomControlLost);
    this.roomControlLost = () => {
      this.roomRequest = Symbol();
      this.rooms = [];
      this.roomLoad = "failed";
      this.render();
    };
    next?.addEventListener?.("disconnected", this.roomControlLost);
    this.render();
    if (this.isConnected) this.refreshRooms();
  }
  connectedCallback() { if(this.roomControlLost)this._hass?.connection?.addEventListener?.("disconnected",this.roomControlLost);addEventListener("pagehide", this.onPageHide); document.addEventListener("visibilitychange", this.onVisibility); this.render(); this.refreshRooms();if(!this.roomInterval)this.roomInterval=setInterval(()=>{if(document.visibilityState==="visible"&&!this.inflight&&!this.cleaning)this.refreshRooms();},5000); }
  disconnectedCallback() { this.roomRequest=Symbol();removeEventListener("pagehide", this.onPageHide); document.removeEventListener("visibilitychange", this.onVisibility);if(this.roomInterval)clearInterval(this.roomInterval);this.roomInterval=null;if(this._hass?.connection&&this.roomControlLost)this._hass.connection.removeEventListener?.("disconnected",this.roomControlLost);this.rooms=[];this.roomLoad="unknown";this.cleanup("PANEL_REMOVED", true); }
  roomEntry(value) { if(!value?.device_id)return null; const boolean=key=>typeof value[key]==="boolean"?value[key]:null; return {deviceId:String(value.device_id),name:String(value.room_name||value.name||this.panelConfig.room_name||"Intercom room").slice(0,80),available:boolean("available"),busy:boolean("busy"),muted:boolean("muted")}; }
  async refreshRooms() {
    if(this.panelConfig.announcement_only||!this._hass?.connection||this.inflight||this.cleaning)return;
    const request=Symbol();
    this.roomRequest=request;
    if (this.roomLoad !== "complete") {
      this.roomLoad = "checking";
      this.render();
    }
    try{const result=await bounded(this._hass.connection.sendMessagePromise({type:"intercom_native/list_devices"}),5000,"CONTROL_TIMEOUT");if(this.roomRequest!==request||this.inflight)return;const values=Array.isArray(result)?result:result?.devices;this.rooms=(Array.isArray(values)?values:[]).map(value=>this.roomEntry(value)).filter(Boolean);if(!this.callId&&!this.rooms.some(room=>room.deviceId===this.selectedDeviceId))this.selectedDeviceId="";this.roomLoad="complete";}
    catch{if(this.roomRequest===request){this.rooms=[];this.roomLoad="failed";}}
    finally{if(this.roomRequest===request)this.render();}
  }
  render() {
    const previousDetails=this.shadowRoot.querySelector("#diagnostics"),detailsOpen=typeof previousDetails?.open==="boolean"?previousDetails.open:Boolean(this.detailsOpen),activeId=this.shadowRoot.activeElement?.id;this.detailsOpen=detailsOpen;
    const simulated=this.metrics?.simulation!==false, target=simulated?"simulated endpoint":"authenticated room endpoint";
    const room=this.rooms.find(value=>value.deviceId===this.selectedDeviceId), available=room?.available===true?"Online":room?.available===false?"Offline":"Unknown", ownCall=Boolean(room&&(this.callId||this.inflight)), busy=ownCall?"Busy — this call":room?.busy===true?"Busy":room?.busy===false?"Free":"Unknown";
    const roomMuted=ownCall&&typeof this.metrics.server?.room_mic_muted==="boolean"?this.metrics.server.room_mic_muted:room?.muted;
    const unavailable=this.callId || this.inflight || this.cleaning || this.permissionPending, cannotCall=unavailable||!room||room.available===false||room.busy===true;
    const roomMessage=this.panelConfig.announcement_only?"":!room&&this.roomLoad==="checking"?"Checking rooms…":this.roomLoad==="failed"?"Room status unavailable. Try again.":!room?(this.rooms.length?"Choose an available room.":"No enrolled room available."):"";
    if (!this.audioSettings) {
      this.shadowRoot.innerHTML = `<article><div id="call-view"><style>[hidden]{display:none!important}:host{display:block;padding:16px;max-width:760px;margin:auto;font:16px system-ui;color:var(--primary-text-color,#222)}article{border:1px solid var(--divider-color,#bbb);border-radius:14px;padding:20px;background:var(--card-background-color,#fff)}h1{font-size:1.5rem;margin-top:0}label{display:block;font-weight:700;margin:12px 0 6px}select,button{font:inherit;min-height:52px;border-radius:9px}select{box-sizing:border-box;width:100%;padding:0 12px}.state{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin:16px 0}.state div{padding:10px;border-radius:8px;background:rgba(127,127,127,.1)}.state strong{display:block;font-size:.8rem}.actions{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}.actions button{font-weight:700}#call{background:#1976d2;color:#fff}#mute{background:#f2b705;color:#111}#hang{background:#b00020;color:#fff}button:disabled{opacity:.5}#status{padding:12px;border-left:5px solid #1976d2;background:rgba(25,118,210,.08)}details{margin-top:18px}details button{margin:6px}#phone-player-controls{margin-top:12px}#phone-player{padding:0 14px;color:inherit;background:var(--card-background-color,#fff);border:1px solid var(--divider-color,#777)}#audio-settings summary{cursor:pointer;min-height:44px;display:list-item;box-sizing:border-box;padding:11px 0}#audio-settings small{margin:2px 0 12px}.sensitivity{display:flex;justify-content:space-between;align-items:baseline;gap:12px}.sensitivity span{font-variant-numeric:tabular-nums}#audio-settings input[type=range]{display:block;box-sizing:border-box;width:100%;min-height:44px;margin:0;accent-color:var(--primary-color,#1976d2)}#audio-settings :focus-visible{outline:2px solid var(--primary-color,#1976d2);outline-offset:2px}small{display:block;margin:12px 0;line-height:1.45}pre{white-space:pre-wrap;font-size:.8rem;max-height:20rem;overflow:auto}@media(max-width:520px){.actions,.state{grid-template-columns:1fr}}</style><style id="compact-call-style"></style>
        <h1>Intercom Lab</h1>
        <label for="room">Room</label><select id="room"></select>
        <p id="room-message" hidden></p>
        <label for="mode">Call mode</label>
        <select id="mode"><option value="full_duplex">Talk and listen</option><option value="speaker_only">Speak to room only</option></select>
        <div id="call-state"></div>
      </div>
        <div id="phone-player-controls" hidden>
          <button type="button" id="phone-player">Try media player</button>
          <small id="phone-player-status" role="status"></small>
        </div>
        <details id="audio-settings"><summary>Audio settings</summary>
          ${levelSlider("mic-sensitivity", this.micSensitivity ?? 100, "Phone microphone", "How loud you sound to the room.")}
          <div id="room-audio-settings">
            ${levelSlider("room-level", this.roomLevel ?? 100, "Room microphone level", "How loud the room sounds on this phone. The speaker’s mic settings stay the same.")}
          </div>
          <div id="phone-audio-settings"><label for="phone-audio">Phone audio</label>
            <select id="phone-audio" aria-describedby="phone-audio-help"><option value="speaker">Loudspeaker</option><option value="system">System default</option></select>
            <small id="phone-audio-help">Set before calling. If you hear echo on loudspeaker, try System default.</small>
          </div>
        </details><div id="call-diagnostics"></div></article>`;
      const roomPicker = this.shadowRoot.querySelector("#room");
      roomPicker.onchange = () => {
        if (!roomPicker.disabled && this.rooms.some(room => room.deviceId === roomPicker.value)) {
          this.selectedDeviceId = roomPicker.value;
        }
        this.render();
      };
      const modePicker = this.shadowRoot.querySelector("#mode");
      modePicker.onchange = () => {
        if (!["full_duplex", "speaker_only"].includes(modePicker.value)) return;
        this.callMode = modePicker.value;
        this.metrics.callMode = this.callMode;
        this.render();
      };
      this.audioSettings = this.shadowRoot.querySelector("#audio-settings");
      this.shadowRoot.querySelector("#phone-player").onclick = () => {
        if (this.outputAudio) this.restoreOutput("");
        else this.useAudioElement();
      };
      for (const [id, key, node] of [["mic-sensitivity", "micSensitivity", "micGain"], ["room-level", "roomLevel", "roomGain"]]) {
        const slider = this.shadowRoot.querySelector(`#${id}`);
        const value = this.shadowRoot.querySelector(`#${id}-value`);
        slider.oninput = () => {
          this[key] = slider.valueAsNumber;
          value.textContent = `${slider.value}%`;
          slider.setAttribute("aria-valuetext", `${slider.value} percent`);
          if (this[node]) this[node].gain.setTargetAtTime(this[key] / 100, this.ctx.currentTime, 0.015);
        };
        slider.onchange = () => audioPreference(key, this[key]);
      }
      const phoneAudio = this.shadowRoot.querySelector("#phone-audio");
      phoneAudio.value = this.phoneAudio || "speaker";
      phoneAudio.onchange = () => {
        this.phoneAudio = phoneAudio.value;
        audioPreference("phoneAudio", this.phoneAudio);
      };
    }
    const { compact, announcement_only: announcement } = this.panelConfig;
    const heading = this.shadowRoot.querySelector("h1");
    const title = compact ? this.panelConfig.title || room?.name || "Intercom" :
      announcement ? "Live announcement microphone" : "Intercom Lab";
    if (heading.textContent !== title) heading.textContent = title;
    const compactStyle = this.shadowRoot.querySelector("#compact-call-style");
    const compactCss = compact ? ":host{padding:0}.actions{display:flex;gap:12px}.actions button{flex:1;min-height:72px;font-size:1.4rem}#call{background:#216e39}#hang{order:0}#mute{order:1}#status{border:0;padding:0;background:none}button:focus-visible{outline:3px solid var(--primary-color,#1769aa);outline-offset:3px}" : "";
    if (compactStyle.textContent !== compactCss) compactStyle.textContent = compactCss;

    // Keep the native selects and their options mounted during status refreshes.
    const roomPicker = this.shadowRoot.querySelector("#room");
    const options = this.rooms.map(value =>
      `<option value="${this.escape(value.deviceId)}">${this.escape(value.name)}</option>`).join("");
    const optionsChanged = this.roomOptions !== options;
    if (optionsChanged) {
      roomPicker.innerHTML = '<option value="" disabled hidden>Choose a room</option>' + options;
      this.roomOptions = options;
    }
    const selectedRoom = room?.deviceId || "";
    if (optionsChanged || this.renderedRoom !== selectedRoom) {
      roomPicker.value = selectedRoom;
      this.renderedRoom = selectedRoom;
    }
    const modePicker = this.shadowRoot.querySelector("#mode");
    if (this.renderedMode !== this.callMode) {
      modePicker.value = this.callMode;
      this.renderedMode = this.callMode;
    }
    for (const picker of [roomPicker, modePicker]) {
      if (picker.disabled !== Boolean(unavailable)) picker.disabled = Boolean(unavailable);
      if (picker.hidden !== Boolean(compact || announcement)) picker.hidden = Boolean(compact || announcement);
    }
    for (const selector of ["label[for=room]", "label[for=mode]"]) {
      this.shadowRoot.querySelector(selector).hidden = Boolean(compact || announcement);
    }
    const roomNotice = this.shadowRoot.querySelector("#room-message");
    if (roomNotice.textContent !== roomMessage) roomNotice.textContent = roomMessage;
    roomNotice.hidden = !roomMessage;

    this.audioSettings.hidden = Boolean(this.panelConfig.announcement_only);
    this.shadowRoot.querySelector("#room-audio-settings").hidden = this.callMode !== "full_duplex";
    this.shadowRoot.querySelector("#phone-audio-settings").hidden = !this.androidAudio || this.callMode !== "full_duplex";
    this.shadowRoot.querySelector("#phone-audio").disabled = Boolean(unavailable);
    const playerControls = this.shadowRoot.querySelector("#phone-player-controls");
    playerControls.hidden = !(this.androidAudio && this.callMode === "full_duplex" && this.mediaWasActive && this.callId && this.inflight);
    const player = this.shadowRoot.querySelector("#phone-player");
    player.disabled = Boolean(this.routingPending);
    const playerLabel = this.routingPending ? "Switching audio…" : this.outputAudio ? "Use original player" : "Try media player";
    if (player.textContent !== playerLabel) player.textContent = playerLabel;
    const routeStatus = this.shadowRoot.querySelector("#phone-player-status");
    const routeMessage = this.routeMessage || "";
    if (routeStatus.textContent !== routeMessage) routeStatus.textContent = routeMessage;
    routeStatus.hidden = !routeMessage;
    this.shadowRoot.querySelector("#call-state").innerHTML = `<small>Speak to room only sends phone audio to the room and does not transmit the room microphone.</small><div class="state" aria-label="Room and call status"><div><strong>Available</strong>${available}</div><div><strong>Busy</strong>${busy}</div><div><strong>Room microphone</strong>${roomMuted===true?"Muted":roomMuted===false?(this.callId&&this.inflight&&this.metrics.backend==="ACTIVE_FULL"?"On":this.callId&&this.inflight&&this.metrics.backend==="ACTIVE_SPEAKER_ONLY"&&!this.resumeMessage?"Unmuted — not transmitting":"Unmuted — transmission unconfirmed"):"Unknown"}</div><div><strong>Call</strong>${this.escape(this.metrics.backend==="IDLE"&&!this.inflight?"Idle":this.metrics.backend)}</div></div><p id="status" role="status" aria-live="polite">${this.escape(this.status)}</p><div class="actions"><button id="call" ${cannotCall?"disabled":""}>${this.retryOffered?"RETRY CALL":"CALL"}</button><button id="mute" ${this.callId?"":"disabled"}>${this.softMuted?"UNMUTE MY MIC":"MUTE MY MIC"}</button><button id="hang" ${this.callId||this.inflight?"":"disabled"}>HANG UP</button></div>${this.metrics.callMode==="full_duplex"&&((this.metrics.backend==="ACTIVE_SPEAKER_ONLY"&&(this.metrics.server?.room_mic_muted===false||this.resumeMessage))||(this.metrics.backend==="CONNECTING"&&this.resumeMessage))?`<p role="status" aria-live="polite">${this.escape(this.resumeMessage||"Room microphone is unmuted but not transmitting. Automatic recovery is pending or unavailable.")}</p>`:""}`;
    this.shadowRoot.querySelector("#call-diagnostics").innerHTML = `<details id="diagnostics" ${detailsOpen?"open":""}><summary>Diagnostics and connection test</summary><p><strong>${simulated?"Simulation":"Real endpoint"}:</strong> ${simulated?"Synthetic endpoint; no physical hardware proof.":"Connected status requires endpoint answer, fresh clock, browser media, endpoint capture, and sink progress."}</p><button id="silent" ${cannotCall?"disabled":""}>TEST connection (silent uplink)</button><button id="speaker" ${!this.callId||!this.speakerOutput()||this.outputAudio?"disabled":""}>Use speaker (test)</button><button id="outputs">Check audio outputs</button><button id="copy">Copy metadata report</button><p><a href="/config/integrations/integration/intercom_m3_poc">Setup and removal</a></p><small>CALL requests microphone permission. Silent testing does not test the phone microphone or physical speech. Hiding the app, losing control, or any media failure ends the call and releases its audio input.</small><pre>${this.escape(JSON.stringify(this.metrics,null,2))}</pre></details>`;
    if(this.panelConfig.announcement_only){
      for(const selector of ["#call","#silent","#speaker"])this.shadowRoot.querySelector(selector).hidden=true;
      this.shadowRoot.querySelector("small").textContent="Your microphone sends only to accepted destinations. End or leave this screen to release it. Destination microphones stay closed.";
      this.shadowRoot.querySelector(".state").innerHTML=`<div><strong>Source</strong>Foreground browser microphone</div><div><strong>Delivery</strong>${this.escape(this.metrics.backend)}</div>`;
    }
    if(this.panelConfig.compact){
      for(const selector of ["#call-view small",".state","#diagnostics"])this.shadowRoot.querySelector(selector).hidden=true;
      const calling=Boolean(this.callId||this.inflight||this.cleaning);
      const call=this.shadowRoot.querySelector("#call"),hang=this.shadowRoot.querySelector("#hang"),mute=this.shadowRoot.querySelector("#mute");
      call.hidden=calling;call.textContent=this.retryOffered?"Retry call":"Call";
      hang.hidden=!calling;hang.textContent="Hangup";
      mute.hidden=!this.callId;mute.textContent=this.softMuted?"Unmute":"Mute";
      mute.setAttribute("aria-label",this.softMuted?"Unmute my microphone":"Mute my microphone");
      mute.setAttribute("aria-pressed",String(Boolean(this.softMuted)));
      const status=this.shadowRoot.querySelector("#status");
      if(this.status.startsWith("CONNECTED"))status.textContent=this.softMuted?"Connected · your microphone is muted":"Connected";
      else if(["Ready","USER_HANGUP","PANEL_REMOVED","LEFT_CALL_SCREEN"].includes(this.status))status.textContent=room?.available===false?"Speaker offline":room?.busy?"Speaker busy":room?"Ready to call":"Checking speaker…";
    }
    this.shadowRoot.querySelector("#call").onclick = () => this.call(); this.shadowRoot.querySelector("#silent").onclick = () => this.call(true); this.shadowRoot.querySelector("#hang").onclick = () => this.cleanup("USER_HANGUP", true); this.shadowRoot.querySelector("#mute").onclick = () => this.toggleMute(); this.shadowRoot.querySelector("#copy").onclick = () => this.copyReport(); this.shadowRoot.querySelector("#outputs").onclick = () => this.inspectOutputs(); this.shadowRoot.querySelector("#speaker").onclick = () => this.useSpeaker();const details=this.shadowRoot.querySelector("#diagnostics");details.open=detailsOpen;details.ontoggle=()=>{this.detailsOpen=details.open;};const focus=activeId&&this.shadowRoot.querySelector(`#${activeId}`);if(focus&&focus!==this.shadowRoot.activeElement&&!focus.disabled)try{focus.focus({preventScroll:true});}catch{focus.focus();}
  }
  escape(value) { return String(value).replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c])); }
  fail(reason) { this.status = reason; this.render(); }
  assertAttempt(attempt) { if (attempt !== this.attempt || !this.inflight) throw new Error("CALL_ABORTED"); }
  async requestMicrophone(attempt, audio) {
    const permission = navigator.mediaDevices.getUserMedia({ audio, video: false });
    this.permissionPending = true;
    permission.then(stream => {
      if (attempt !== this.attempt || !this.inflight) stream.getTracks().forEach(track => track.stop());
    }, () => {}).finally(() => {
      this.permissionPending = false;
      if (!this.inflight) this.render();
    });
    const stream = await bounded(permission, 15000, "MICROPHONE_TIMEOUT");
    this.assertAttempt(attempt);
    this.stream = stream;
  }
  async openMicrophone(attempt) {
    const audio = { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true };
    const loudspeaker = this.androidAudio && this.phoneAudio !== "system" && this.callMode === "full_duplex";
    const routeError = error => ["AbortError", "NotFoundError", "NotReadableError", "OverconstrainedError"].includes(error?.name);
    const openMediaAudio = async () => {
      await this.requestMicrophone(attempt, { channelCount: 1, echoCancellation: false, noiseSuppression: false, autoGainControl: false });
      this.assertAttempt(attempt);
      this.metrics.outputRoute = "android_media_audio_requested";
    };
    // Open the first input without processing in WebView. A successful
    // Speakerphone device request can still leave its playout on the earpiece.
    if (loudspeaker && this.androidWebView) {
      try { return await openMediaAudio(); }
      catch (error) {
        this.assertAttempt(attempt);
        if (!routeError(error)) throw error;
        await this.requestMicrophone(attempt, audio);
        this.assertAttempt(attempt);
        this.metrics.outputRoute = "android_system_fallback";
        return;
      }
    }

    await this.requestMicrophone(attempt, audio);
    this.assertAttempt(attempt);
    if (!loudspeaker) return;
    // Chromium on Android can expose a paired loudspeaker route as an input.
    const devices = await bounded(navigator.mediaDevices.enumerateDevices?.() ?? [], 1500, "DEVICE_LIST_TIMEOUT").catch(() => []);
    this.assertAttempt(attempt);
    const speaker = devices.find(device => device.kind === "audioinput" && device.deviceId && device.deviceId !== "default" && /^speakerphone$/i.test(device.label.trim()));
    this.stream.getTracks().forEach(track => track.stop());
    this.stream = null;
    if (speaker) {
      try {
        await this.requestMicrophone(attempt, { ...audio, deviceId: { exact: speaker.deviceId } });
        this.assertAttempt(attempt);
        this.metrics.outputRoute = "android_speakerphone_requested";
        return;
      } catch (error) {
        this.assertAttempt(attempt);
        if (!routeError(error)) throw error;
      }
    }
    try { await openMediaAudio(); }
    catch (error) {
      this.assertAttempt(attempt);
      if (!routeError(error)) throw error;
      await this.requestMicrophone(attempt, audio);
      this.assertAttempt(attempt);
      this.metrics.outputRoute = "android_system_fallback";
    }
  }
  async call(silent=false, announcement=null) {
    if (this.callId || this.inflight || this.cleaning || this.permissionPending) return;
    this.attemptTraceStart = performance.now();
    this.attemptTrace = `${this.browserId}.${this.attemptTraceSequence = (this.attemptTraceSequence || 0) + 1}`;
    const trace = this.attemptTrace;
    reportAttempt(this, "ATTEMPT", silent);
    const reject = (code, message) => { reportAttempt(this, code, silent); return this.fail(message); };
    if (!isSecureContext || location.protocol !== "https:") return reject("SECURE_HTTPS_REQUIRED", "Secure HTTPS ingress is required for audio testing.");
    if (document.visibilityState !== "visible") return reject("PAGE_HIDDEN", "Bring this panel to the foreground before calling.");
    if (!this._hass?.connection || !this._hass?.auth?.data?.access_token) return reject("AUTH_UNAVAILABLE", "Home Assistant authenticated frontend access is unavailable.");
    if (!globalThis.AudioContext || !globalThis.AudioWorkletNode || (!silent&&!navigator.mediaDevices?.getUserMedia)) return reject("AUDIO_UNSUPPORTED", "This browser cannot provide the required audio path.");
    const device=announcement?{available:null,busy:null}:this.rooms.find(value=>value.deviceId===this.selectedDeviceId);if(!device)return reject("NO_ROOM", "Select an enrolled room.");if(device.available===false||device.busy===true)return reject("ROOM_UNAVAILABLE", "Room is offline or busy.");
    if(announcement)this.callMode="speaker_only";
    const attempt = ++this.attempt; this.retryOffered=false; this.inflight = true; this.roomRequest=Symbol();this.softMuted=false; this.captureEpoch=null; this.routeMessage=""; this.metrics=this.emptyMetrics();this.metrics.callerInput=silent?"synthetic_silence":"microphone";this.metrics.admissionAvailable=device.available;this.metrics.admissionBusy=device.busy; this.resumeMessage="";this.mediaStarted=0; this.outputDevices=[]; this.lastCapture=0; this.lastPlayed=0; this.lastOutputProgress=0; this.mediaWasActive=false; this.lastActiveMode=null; this.fullModeStarted=0; this.status = silent?"Starting connection test with synthetic silence — microphone not tested":"Requesting microphone permission…"; this.render();
    this.controlLost = () => this.cleanup("Home Assistant control connection lost.", false);
    this._hass.connection.addEventListener?.("disconnected", this.controlLost);
    try {
      this.ctx = new AudioContext({ latencyHint: "interactive" });
      await bounded(this.ctx.resume(), 3000, "AUDIO_CONTEXT_TIMEOUT"); this.assertAttempt(attempt);
      if(!silent){
        reportAttempt(this, "MICROPHONE_REQUESTED", silent);
        await this.openMicrophone(attempt);
        this.assertAttempt(attempt);
        reportAttempt(this, "MICROPHONE_GRANTED", silent);
        this.stream.getTracks().forEach(track => track.addEventListener("ended", () => this.cleanup("Microphone stopped.", true), { once: true }));
      }
      if (document.visibilityState !== "visible") throw new Error("PAGE_HIDDEN");
      await bounded(this.ctx.audioWorklet.addModule("/intercom_m3_poc/worklet.js?v=0.4.10-r3"), 5000, "WORKLET_LOAD_TIMEOUT"); this.assertAttempt(attempt);
      if (this.ctx.sampleRate < 16000) throw new Error("CAPTURE_RATE_UNSUPPORTED");
      this.node = new AudioWorkletNode(this.ctx, "intercom-m3-poc", { numberOfInputs: 1, numberOfOutputs: 1, outputChannelCount: [1] });
      this.node.addEventListener("processorerror", () => this.cleanup("Audio processing failed.", true), { once: true });
      this.ctx.addEventListener("statechange", () => { if (this.inflight && this.ctx?.state !== "running") this.cleanup("Audio context stopped.", true); });
      if(silent){if(!this.ctx.createConstantSource)throw new Error("SILENT_INPUT_UNSUPPORTED");this.silenceSource=this.ctx.createConstantSource();this.silenceSource.offset.value=0;this.source=this.silenceSource;this.source.connect(this.node);this.source.start();}
      else {
        this.source = this.ctx.createMediaStreamSource(this.stream);
        this.micGain = this.ctx.createGain();
        this.micGain.gain.value = (this.micSensitivity ?? 100) / 100;
        this.source.connect(this.micGain);
        this.micGain.connect(this.node);
      }
      this.roomGain = this.ctx.createGain();
      this.roomGain.gain.value = (this.roomLevel ?? 100) / 100;
      this.node.connect(this.roomGain);
      this.roomGain.connect(this.ctx.destination);
      const callNode=this.node;
      callNode.port.onmessage = event => { if(attempt===this.attempt && this.inflight && this.node===callNode) this.onWorklet(event.data); };
      const request=announcement?{...announcement,type:"intercom_native/start_announcement",source:{kind:"live",browser_instance_id:this.browserId}}:{type:"intercom_native/start",device_id:device.deviceId,browser_instance_id:this.browserId,mode:this.callMode,attempt_id:trace};
      const rawStart=this._hass.connection.sendMessagePromise(request); this.pendingStart=rawStart; rawStart.then(started=>{if(started.call_id&&(attempt!==this.attempt||!this.inflight))this._hass?.connection?.sendMessagePromise({type:"intercom_native/stop",call_id:started.call_id,owner_generation:started.owner_generation}).catch(()=>{});},()=>{}).finally(()=>{if(this.pendingStart===rawStart)this.pendingStart=null;});
      const started = await bounded(rawStart, 5000, "CONTROL_TIMEOUT"); this.assertAttempt(attempt); this.pendingStart=null;
      if(announcement)this.dispatchEvent(new CustomEvent("announcement-result",{detail:started}));
      if(!started.call_id)throw new Error("NO_ACCEPTED_DESTINATIONS");
      reportAttempt(this, "ADMITTED", silent);
      this.callId = started.call_id; this.ownerGeneration = started.owner_generation; this.modeGeneration = started.mode_generation ?? 0;
      this.lastDiagnostic=performance.now();
      const context=["running","suspended","interrupted","closed"].includes(this.ctx?.state)?this.ctx.state:"unknown";
      this.metrics.watchdog={frontendBuild:"0.4.10",captureStalled:false,outputStalled:false,contextRunning:context==="running",captureAgeMs:null,outputAgeMs:null,contextState:context,backendState:"PREPARING",callMode:this.callMode,lastActiveMode:"unknown",roomMuted:null,expectRoomPlayback:false};
      sendCallDiagnostic(this._hass?.connection,{type:"intercom_native/call_diagnostic",call_id:this.callId,owner_generation:this.ownerGeneration,snapshot:this.metrics.watchdog});
      await bounded(this.subscribe(attempt), 5000, "SUBSCRIBE_TIMEOUT"); this.assertAttempt(attempt);
      await bounded(this.openMedia(attempt), 10000, "MEDIA_SETUP_TIMEOUT"); this.assertAttempt(attempt); await this.inspectOutputs();
    } catch (error) {
      const codes = new Set(["AUDIO_CONTEXT_TIMEOUT","MICROPHONE_TIMEOUT","WORKLET_LOAD_TIMEOUT",
        "CAPTURE_RATE_UNSUPPORTED","SILENT_INPUT_UNSUPPORTED","CONTROL_TIMEOUT","MEDIA_SETUP_TIMEOUT",
        "SUBSCRIBE_TIMEOUT","NO_ACCEPTED_DESTINATIONS","CALL_ABORTED","PAGE_HIDDEN"]);
      const code = error?.name === "NotAllowedError" ? "MICROPHONE_DENIED" :
        ["NotFoundError","NotReadableError"].includes(error?.name) ? "MICROPHONE_UNAVAILABLE" :
        codes.has(error?.message) ? error.message : "ERROR";
      if (this.attemptTrace === trace) reportAttempt(this, code, silent);
      if (attempt !== this.attempt || !this.inflight) return;
      const failures={MICROPHONE_TIMEOUT:"Microphone did not start. Check permission and try again.",ENDPOINT_UNAVAILABLE:"Room is offline or busy.",CONTROL_TIMEOUT:"Home Assistant did not respond.",MEDIA_SETUP_TIMEOUT:"Media connection did not start.",SUBSCRIBE_TIMEOUT:"Call status did not start."};
      const denied = error?.name === "NotAllowedError" ? "Microphone permission was denied. Allow it in your browser or Home Assistant app settings, then use CALL again." : failures[error?.message]||`Call unavailable: ${error?.message || "UNKNOWN_ERROR"}`;
      await this.cleanup(denied, true);
    }
  }
  async subscribe(attempt) {
    const unsubscribe = await this._hass.connection.subscribeMessage(event => {
      if (!event || event.call_id !== this.callId || event.owner_generation !== this.ownerGeneration) return;
      const recovery = /^RECOVERY_(PAUSE|INPUT|READY)_([0-9A-F]{16})$/.exec(event.reason || "");
      if (recovery && event.state === "CONNECTING") {
        const [, phase, challenge] = recovery;
        if (phase === "PAUSE" && !this.recovery && (!this.recoveryUsed || (!this.recoveryUsed.has(challenge) && this.recoveryUsed.size < 64)) && this.inflight && this.callMode === "full_duplex" && this.node && this.ws?.readyState === WebSocket.OPEN) {
          this.recovery = {challenge, stage:"clearing", callId:this.callId, owner:this.ownerGeneration, attempt:this.attempt};
          (this.recoveryUsed ||= new Set()).add(challenge);
          this.recoveryHealth = false;
          this.playbackPending = [];
          this.node.port.postMessage({type:"clear", challenge});
          this.resumeMessage = "Reconnecting audio; the room will indicate before its microphone resumes.";
        } else if (this.recovery?.challenge === challenge && this.recovery.callId === this.callId && this.recovery.owner === this.ownerGeneration && this.recovery.attempt === this.attempt) {
          if (phase === "INPUT" && this.recovery.stage === "fenced") {
            // A capture already queued on the worklet port may arrive after
            // this independent control message. Only the reset epoch can send.
            this.captureEpoch = challenge;
            this.node.port.postMessage({type:"capture-reset", challenge});
            this.recovery.stage = "input";
          }
          else if (phase === "READY" && this.recovery.stage === "input") {
            this.recovery = null;
            this.recoveryHealth = true;
            this.fullModeStarted = performance.now();
            this.resumeMessage = "";
          }
        }
      }
      if (event.reason === "RECOVERY_REARMED") this.recoveryHealth = false;
      this.modeGeneration=Number.isSafeInteger(event.mode_generation)&&event.mode_generation>=0&&event.mode_generation<=0xffffffff?event.mode_generation:null;
      if(event.state==="ACTIVE_FULL"||event.metrics?.room_mic_muted===true)this.resumeMessage="";
      else if(event.reason==="UPGRADE_PENDING")this.resumeMessage="Resuming the room microphone; the room will indicate before capture resumes.";
      else if(event.reason==="UPGRADE_FAILED")this.resumeMessage="Room microphone could not resume. Transmission is unconfirmed.";
      this.metrics.backend = event.state || "UNKNOWN";
      if(event.state==="CONNECTING"&&event.mode==="speaker_only")this.lastActiveMode="speaker_only";
      this.metrics.server = safeServerMetrics(event.metrics);
      if (event.state === "TERMINATED") this.cleanup(`Call ended: ${event.reason || "TERMINATED"}`, false);
      else this.updateConnected();
    }, { type: "intercom_native/subscribe_call", call_id: this.callId, owner_generation: this.ownerGeneration });
    if(attempt!==this.attempt||!this.inflight){unsubscribe();throw new Error("CALL_ABORTED");} this.unsubscribe=unsubscribe;
  }
  async openMedia(attempt) {
    if(typeof this._hass?.fetchWithAuth!=="function")throw new Error("HA_AUTH_UNAVAILABLE");
    this.fetchController=new AbortController();
    const response = await bounded(this._hass.fetchWithAuth("/api/intercom_native/media-ticket", { method: "POST", cache: "no-store", signal:this.fetchController.signal, headers: { "Content-Type": "application/json" }, body: JSON.stringify({ call_id: this.callId, browser_instance_id: this.browserId }) }), 5000, "MEDIA_TICKET_TIMEOUT");
    this.assertAttempt(attempt);
    if (!response.ok) throw new Error(response.status === 403 ? "SECURE_INGRESS_REQUIRED" : "MEDIA_TICKET_REFUSED");
    const ticketResult = await bounded(response.json(), 2000, "MEDIA_TICKET_TIMEOUT"); this.fetchController=null;
    this.assertAttempt(attempt);
    const ticket = b64url(ticketResult.ticket, 32), call = b64url(this.callId, 16), browser = b64url(this.browserId, 16), gen = generation(this.ownerGeneration);
    this.ws = new WebSocket(`wss://${location.host}/api/intercom_native/ws`); this.ws.binaryType = "arraybuffer"; this.clock = new ClockRelation(); this.peerPingSeen = false; this.rxSequence = 0; this.txSequence = 0; this.playbackPending = []; this.playbackPortInflight = 0;
    await new Promise((resolve, reject) => { this.attachReject=reject; this.attachTimer = setTimeout(() => reject(new Error("MEDIA_ATTACH_TIMEOUT")), 3000); this.ws.onopen = () => { const payload = new Uint8Array(72), view = new DataView(payload.buffer); payload.set(call, 0); writeU64(view, 16, gen); payload.set(browser, 24); payload.set(ticket, 40); this.ws.send(frame(TYPES.ATTACH, payload)); }; this.ws.onmessage = event => { try { const parsed = parseFrame(event.data); if (parsed.type !== TYPES.ATTACH_OK) throw new Error("ATTACH_REFUSED"); for (let i=0;i<16;i++) if(parsed.bytes[i]!==call[i]) throw new Error("ATTACH_REFUSED"); const backend=parsed.view.getUint8(24); if (parsed.view.getBigUint64(16,true)!==gen || (backend!==1&&backend!==2)) throw new Error("ATTACH_REFUSED"); this.metrics.simulation=backend===1;this.metrics.endpointBackend=backend===1?"simulation":"real_endpoint"; this.metrics.path = ({1:"direct_lan",2:"nabu_remote"})[parsed.view.getUint8(25)] || "unknown"; clearTimeout(this.attachTimer); this.attachTimer=null;this.attachReject=null; resolve(); } catch(e){ clearTimeout(this.attachTimer);this.attachTimer=null;this.attachReject=null;reject(e); } }; this.ws.onerror = () => reject(new Error("MEDIA_SOCKET_FAILED")); });
    this.assertAttempt(attempt);
    this.ws.onmessage = event => { try { this.onMedia(parseFrame(event.data)); } catch (error) { this.cleanup(`Media ended: ${error.message}`, true); } }; this.ws.onclose = event => { if (this.callId) this.cleanup(mediaCloseReason(event.reason), true); };
    this.mediaStarted=performance.now(); this.intervals = [setInterval(() => this.sendReady(), 250), setInterval(() => this.sendPing(), 1000), setInterval(() => this.updateConnected(), 250)]; this.sendPing(); this.status = "Connecting media…"; this.render();
  }
  onWorklet(data) {
    if (data?.type === "capture") {
      this.metrics.captureFrames++;
      let peak=0;for(const sample of data.samples)peak=Math.max(peak,Math.abs(sample));this.metrics.capturePeak=Math.max(this.metrics.capturePeak,peak);if(peak>0)this.metrics.nonzeroCaptureFrames++;
      if(!this.inflight||!this.ctx||!this.node)return;
      const filterDelay=(31/this.ctx.sampleRate)*1_000_000, quantum=128/this.ctx.sampleRate*1_000_000, contextHold = Math.max(0, (this.ctx.currentTime - data.captureEndTime) * 1_000_000)+quantum, freshCapture = contextHold <= 64000;
      if(freshCapture)this.lastCapture = performance.now(); else this.metrics.txDrops++;
      if (freshCapture && Number.isFinite(data.outputEndTime) && this.ctx.currentTime >= data.outputEndTime && this.ctx.currentTime - data.outputEndTime <= .064) this.lastOutputProgress = performance.now();
      if (freshCapture && !this.softMuted && (data.captureEpoch ?? null) === (this.captureEpoch ?? null) && (!this.recovery || this.recovery.stage === "input") && this.clock?.fresh() && this.peerPingSeen && this.ws?.readyState === WebSocket.OPEN) {
        if (!canQueueAudio(this.ws.bufferedAmount)) this.metrics.txDrops++;
        else if (this.txSequence >= 0xffffffff) this.cleanup("Media sequence exhausted.", true);
        else { const payload = new Uint8Array(1042), view = new DataView(payload.buffer), age = Math.min(0xffffffff, Math.ceil(32000 + contextHold + filterDelay)); view.setUint32(0, this.txSequence++, true); writeU64(view, 4, nowUs()); view.setUint32(12, age, true); view.setUint16(16, 512, true); payload.set(new Uint8Array(data.samples.buffer), 18); this.ws.send(frame(TYPES.AUDIO, payload)); }
      }
      this.node?.port.postMessage({type:"capture-ack"});
    } else if (data?.type === "clear-ack") {
      const recovery = this.recovery;
      if (recovery && recovery.stage === "clearing" && data.challenge === recovery.challenge && recovery.callId === this.callId && recovery.owner === this.ownerGeneration && recovery.attempt === this.attempt && this.inflight && this.ws?.readyState === WebSocket.OPEN) {
        try {
          this.ws.send(this.clock.ping(recovery.challenge));
          recovery.stage = "fenced";
        } catch { this.cleanup("Media ended: CLOCK_INVALID", true); }
      }
    } else if (data?.type === "playback-accepted") { this.playbackPortInflight=Math.max(0,this.playbackPortInflight-1); this.pumpPlayback(); }
    else if (data?.type === "played" || data?.type === "playback-stats") {
      this.metrics.workletQueueDrops=Math.max(this.metrics.workletQueueDrops,data.queueDrops||0);
      this.metrics.workletDeadlineDrops=Math.max(this.metrics.workletDeadlineDrops,data.deadlineDrops||0);
      this.metrics.workletQueueResidenceMaxUs=Math.max(this.metrics.workletQueueResidenceMaxUs,data.queueResidenceMaxUs||0);
      this.metrics.rxDrops=this.metrics.mainQueueDrops+this.metrics.workletQueueDrops+this.metrics.workletDeadlineDrops;
      if(data.type==="played"&&(data.playbackEpoch??null)===(this.captureEpoch??null)){this.metrics.renderedFrames++;this.lastPlayed=performance.now();}
    }
  }
  pumpPlayback() { while(this.inflight&&!this.recovery&&this.node&&this.playbackPortInflight<2&&this.playbackPending?.length){ const item=this.playbackPending.shift(); this.playbackPortInflight++; this.node.port.postMessage(item,[item.samples.buffer]); } }
  onMedia({ type, view }) {
    if (type === TYPES.AUDIO) {
      const received = performance.now(), seq = view.getUint32(0, true); if (seq !== this.rxSequence || this.rxSequence >= 0xffffffff) throw new Error("INVALID_SEQUENCE"); this.rxSequence++;
      if (view.getUint16(16, true) !== 512) throw new Error("INVALID_AUDIO");
      if (!this.clock.fresh()) { this.metrics.staleDrops++; this.metrics.clockStaleDrops++; this.metrics.clockUncertaintyUs=Number.isFinite(this.clock.uncertainty)?Math.ceil(this.clock.uncertainty):0; return; }
      const ceiling = 2000000;
      // The worklet deadline charges actual queue residence; do not subtract it twice.
      const age = this.clock.ageUpper(view.getBigUint64(4,true), view.getUint32(12,true), Math.max(0,(performance.now()-received)*1000));
      const outputLatency=this.ctx.outputLatency||0, baseLatency=this.ctx.baseLatency||0;
      const outputLead = (outputLatency + baseLatency + 128 / this.ctx.sampleRate) * 1_000_000;
      this.metrics.receivedMediaAgeMaxUs=Math.max(this.metrics.receivedMediaAgeMaxUs,Math.ceil(age));
      this.metrics.clockUncertaintyUs=Math.ceil(this.clock.uncertainty||0);
      this.metrics.outputLatencyUs=Math.ceil(outputLatency*1_000_000);this.metrics.baseLatencyUs=Math.ceil(baseLatency*1_000_000);this.metrics.outputLeadUs=Math.ceil(outputLead);
      if (age + outputLead > ceiling) { this.metrics.staleDrops++; this.metrics.admissionExpiredDrops++; return; }
      if (this.recovery) { this.metrics.rxDrops++; return; }
      const samples = new Int16Array(512); for(let i=0;i<512;i++) samples[i]=view.getInt16(18+i*2,true);
      const item={type:"play",samples,deadline:this.ctx.currentTime+(ceiling-age-outputLead)/1_000_000}; if(this.playbackPending.length===1){this.playbackPending.shift();this.metrics.mainQueueDrops++;this.metrics.rxDrops++;} this.playbackPending.push(item); this.pumpPlayback();
    } else if (type === TYPES.PING) { const payload = new ArrayBuffer(32), out = new DataView(payload), t2=nowUs(); writeU64(out,0,view.getBigUint64(0,true)); writeU64(out,8,view.getBigUint64(8,true)); writeU64(out,16,t2); writeU64(out,24,nowUs()); this.ws.send(frame(TYPES.PONG,new Uint8Array(payload))); this.peerPingSeen=true; }
    else if (type === TYPES.PONG) { this.clock.pong(view); this.metrics.clockUncertaintyUs=Number.isFinite(this.clock.uncertainty)?Math.ceil(this.clock.uncertainty):0;this.metrics.browserClockRejectedSamples=this.clock.rejectedSamples;this.metrics.browserClockRejectedUncertaintyMaxUs=Math.ceil(this.clock.rejectedUncertaintyMax); }
    else if (type === TYPES.TERMINATE || type === TYPES.ERROR) throw new Error(`SERVER_${view.getUint16(0,true)}`);
    else throw new Error("INVALID_FRAME");
  }
  sendReady() { if(this.ws?.readyState!==WebSocket.OPEN)return; const now=performance.now(), capture=now-(this.lastCapture||0)<500, playback=Boolean(this.lastOutputProgress)&&now-this.lastOutputProgress<500, input=this.metrics.callerInput==="synthetic_silence"?Boolean(this.silenceSource):this.stream?.getAudioTracks().some(t=>t.readyState==="live"&&!t.muted), running=this.ctx?.state==="running"; if(!(capture&&playback&&input&&running&&this.outputReady()&&document.visibilityState==="visible"&&isSecureContext))return; const payload=new ArrayBuffer(8), view=new DataView(payload); view.setUint8(0,15); view.setUint32(1,this.ctx.sampleRate,true); view.setUint8(5,0); view.setUint16(6,0,true); this.ws.send(frame(TYPES.READY,new Uint8Array(payload))); }
  sendPing() { if(this.ws?.readyState===WebSocket.OPEN)this.ws.send(this.clock.ping()); }
  updateConnected() {
    if(!this.inflight&&!this.callId)return;
    this.metrics.clockFresh=Boolean(this.clock?.fresh());
    const now=performance.now(), capture=now-(this.lastCapture||0)<500, playback=now-(this.lastPlayed||0)<500;
    const roomMuted=this.metrics.server?.room_mic_muted===true,speakerOnly=this.metrics.backend==="ACTIVE_SPEAKER_ONLY",explicitOneWay=this.metrics.callMode==="speaker_only";
    const backend=this.metrics.backend==="ACTIVE_FULL"||speakerOnly;
    this.mediaWasActive=Boolean(this.mediaWasActive||backend);
    if(speakerOnly||roomMuted)this.lastActiveMode="speaker_only";
    else if(this.metrics.backend==="ACTIVE_FULL"&&this.lastActiveMode!=="full_duplex"){this.lastActiveMode="full_duplex";this.fullModeStarted=now;}
    const localOutput=Boolean(this.lastOutputProgress)&&now-this.lastOutputProgress<500;
    const elapsed=now-(this.mediaStarted||now);
    // READY proves the local graph before START. Actual room PCM remains
    // required after activation; waiting for it before READY deadlocks startup.
    const expectRoomPlayback=this.mediaWasActive&&!this.recovery&&!explicitOneWay&&!roomMuted&&this.lastActiveMode==="full_duplex";
    const outputStamp=expectRoomPlayback?Math.max(this.lastPlayed||0,this.fullModeStarted||0):this.lastOutputProgress;
    const captureStalled=elapsed>2000&&now-(this.lastCapture||this.mediaStarted)>2000,outputStalled=elapsed>2000&&now-(outputStamp||this.mediaStarted)>2000;
    {
      const age=stamp=>stamp>0?Math.min(60000,Math.max(0,Math.round((now-stamp)/100)*100)):null;
      const context=["running","suspended","interrupted","closed"].includes(this.ctx?.state)?this.ctx.state:"unknown";
      const backendState=["PREPARING","CONNECTING","ACTIVE_FULL","ACTIVE_SPEAKER_ONLY"].includes(this.metrics.backend)?this.metrics.backend:"other";
      this.metrics.watchdog={frontendBuild:"0.4.10",captureStalled,outputStalled,contextRunning:context==="running",captureAgeMs:age(this.lastCapture||this.mediaStarted),outputAgeMs:age(outputStamp||this.mediaStarted),contextState:context,backendState,callMode:explicitOneWay?"speaker_only":"full_duplex",lastActiveMode:["speaker_only","full_duplex"].includes(this.lastActiveMode)?this.lastActiveMode:"unknown",roomMuted:typeof this.metrics.server?.room_mic_muted==="boolean"?this.metrics.server.room_mic_muted:null,expectRoomPlayback};
      if(this.callId&&now-(this.lastDiagnostic??-Infinity)>=5000){this.lastDiagnostic=now;this.lastPlaybackReport=now;sendCallDiagnostic(this._hass?.connection,{type:"intercom_native/call_diagnostic",call_id:this.callId,owner_generation:this.ownerGeneration,snapshot:this.metrics.watchdog,audio:browserAudio(this),...(this.recoveryHealth?{playback_frames:this.metrics.renderedFrames,playback_epoch:this.captureEpoch}: {})},true);}
      else if(this.callId&&this.recoveryHealth&&now-(this.lastPlaybackReport??-Infinity)>=1000){this.lastPlaybackReport=now;sendCallDiagnostic(this._hass?.connection,{type:"intercom_native/call_diagnostic",call_id:this.callId,owner_generation:this.ownerGeneration,snapshot:this.metrics.watchdog,playback_frames:this.metrics.renderedFrames,playback_epoch:this.captureEpoch});}
      if(this.inflight&&(captureStalled||outputStalled||this.ctx?.state!=="running")&&elapsed>2000){this.cleanup("Media progress stopped.",true);return;}
    }
    if(this.inflight&&!this.mediaWasActive&&elapsed>10000){this.cleanup("Media setup timed out.",true);return;}
    const output=this.outputReady();
    if (this.outputAudio && !this.routingPending && !output && now - this.outputSwitchStarted > 2000) {
      this.restoreOutput("The media player stopped. Switched back to the original player.");
      return;
    }
    const target=this.metrics.simulation?"simulated endpoint":"authenticated room endpoint";
    const inputLabel=this.metrics.callerInput==="synthetic_silence"?" — synthetic silence uplink; microphone not tested":"";
    this.status=capture&&(speakerOnly?localOutput:playback)&&backend&&this.metrics.clockFresh&&output ? (speakerOnly?`CONNECTED to ${target} — one-way audio to room; room microphone not transmitted${roomMuted?" (room microphone muted)":""}${inputLabel}`:`CONNECTED to ${target} — bidirectional media progressing${inputLabel}`) : (this.routingPending ? "Selecting speaker output…" : `Connecting ${target} media…${inputLabel}`);
    this.render();
  }

  speakerOutput() { return this.outputDevices?.find(device=>device.kind==="audiooutput"&&device.label.trim().toLowerCase()==="speaker"&&device.deviceId); }
  outputReady() {
    const audio=this.outputAudio;
    if (!audio || this.routingPending) return true;
    const now=performance.now();
    if(Number.isFinite(audio.currentTime)&&audio.currentTime>this.outputLastTime){this.outputLastTime=audio.currentTime;this.outputLastAdvance=now;this.metrics.outputElementAdvances++;}
    return !audio.paused&&!audio.ended&&!audio.muted&&audio.volume>0&&audio.readyState>=2&&now-this.outputLastAdvance<500;
  }
  useSpeaker() {
    const device = this.speakerOutput();
    if (device) return this.useAudioElement(device);
  }
  async useAudioElement(device) {
    if (!this.callId || !this.inflight || !this.roomGain || this.outputAudio) return;
    const attempt = this.attempt;
    let audio;
    try {
      audio = document.createElement("audio");
      this.outputAudio = audio;
      if (!this.ctx.createMediaStreamDestination || (device && typeof audio.setSinkId !== "function")) {
        throw new Error("Audio output selection unavailable");
      }
      this.outputBridge = this.ctx.createMediaStreamDestination();
      this.outputLastTime = 0;
      this.outputLastAdvance = -Infinity;
      this.routingPending = true;
      this.routeMessage = "";
      this.metrics.requestedOutput = device ? "Speaker" : "System output via media element";
      this.metrics.routeControl = "media_element";
      this.metrics.routeApplied = false;
      this.metrics.outputElementAdvances = 0;
      audio.hidden = true;
      audio.muted = true;
      audio.setAttribute("playsinline", "");
      audio.srcObject = this.outputBridge.stream;
      this.append(audio);
      for (const event of ["error", "ended"]) {
        audio.addEventListener(event, () => {
          if (this.inflight && this.outputAudio === audio) {
            this.restoreOutput("The media player stopped. Switched back to the original player.");
          }
        });
      }
      this.roomGain.connect(this.outputBridge);
      // Start playback in the tap gesture. Keep the original player audible until play succeeds.
      const selecting = device ? Promise.all([audio.setSinkId(device.deviceId), audio.play()]) : audio.play();
      this.render();
      await bounded(selecting, 2000, "Audio output timed out");
      if (attempt !== this.attempt || !this.inflight || this.outputAudio !== audio) return;
      this.roomGain.disconnect(this.ctx.destination);
      this.outputDirectDisconnected = true;
      audio.muted = false;
      this.routingPending = false;
      this.outputSwitchStarted = performance.now();
      this.routeMessage = "Media player active.";
      this.metrics.routeApplied = true;
      this.metrics.outputStageLatency = "unmeasured";
      this.metrics.playoutDeadlineScope = "worklet; added media-element stage unmeasured";
      this.updateConnected();
    } catch {
      if (attempt === this.attempt && this.inflight && (!audio || this.outputAudio === audio)) {
        this.restoreOutput("The media player couldn’t start. Using the original player.");
      }
    }
  }
  restoreOutput(message) {
    if (this.outputAudio) this.outputAudio.muted = true;
    if (this.outputDirectDisconnected) this.roomGain.connect(this.ctx.destination);
    if (this.outputBridge) {
      try { this.roomGain.disconnect(this.outputBridge); } catch {}
    }
    this.releaseOutputElement();
    this.routeMessage = message;
    this.metrics.routeApplied = false;
    this.metrics.routeControl = "audio_context";
    this.metrics.outputStageLatency = "not_applicable";
    this.metrics.playoutDeadlineScope = "worklet";
    this.render();
  }
  releaseOutputElement() {
    const audio = this.outputAudio;
    const bridge = this.outputBridge;
    this.outputAudio = null;
    this.outputBridge = null;
    this.outputDirectDisconnected = false;
    this.routingPending = false;
    if (audio) {
      try { audio.pause(); audio.srcObject = null; audio.remove(); } catch {}
    }
    bridge?.stream.getTracks().forEach(track => track.stop());
  }
  async toggleMute() {
    if(!this.callId||!this.inflight)return;
    const attempt=this.attempt, enabled=this.softMuted;
    try {
      await bounded(this._hass.connection.sendMessagePromise({type:"intercom_native/set_caller_tx_enabled",call_id:this.callId,owner_generation:this.ownerGeneration,enabled}),3000,"CONTROL_TIMEOUT");
      this.assertAttempt(attempt);
      this.softMuted=!enabled; this.render();
    } catch(error) {
      if(attempt===this.attempt&&this.inflight)await this.cleanup(`Mute control failed: ${error?.message||"CONTROL_LOST"}`,true);
    }
  }
  async cleanup(reason, tellServer) {
    if(this.cleaning)return this.cleanupPromise;
    this.cleaning=true; this.inflight=false; this.attempt++;this.resumePending=false;this.resumeMessage="";this.recovery=null;this.recoveryUsed=null;this.recoveryHealth=false;this.captureEpoch=null;
    const callId=this.callId, ownerGeneration=this.ownerGeneration, ctx=this.ctx, awaitingPermission=this.permissionPending;
    const clientReason=reason==="Media progress stopped."?"watchdog":reason==="Home Assistant control connection lost."?"control_lost":/^(Call|Media) ended:/.test(reason||"")?"media_ended":reason==="USER_HANGUP"?"user_hangup":/PAGE_HIDDEN|PANEL_REMOVED|LEFT_CALL_SCREEN/.test(reason||"")?"page_hidden":reason==="Audio context stopped."?"audio_context":reason==="Microphone stopped."?"microphone":reason==="Audio processing failed."?"audio_processing":/^Call unavailable:/.test(reason||"")?"setup_error":"other";
    if(callId&&this.metrics.watchdog)sendCallDiagnostic(this._hass?.connection,{type:"intercom_native/call_diagnostic",call_id:callId,owner_generation:ownerGeneration,snapshot:this.metrics.watchdog,terminal:true,client_reason:clientReason}); this.pendingStart=null; this.callId=null; this.ownerGeneration=null; this.intervals?.forEach(clearInterval); this.intervals=[]; try{this.unsubscribe?.();}catch{} this.unsubscribe=null;
    if(this.controlLost)this._hass?.connection?.removeEventListener?.("disconnected",this.controlLost); this.controlLost=null;
    this.fetchController?.abort();this.fetchController=null;if(this.attachTimer){clearTimeout(this.attachTimer);this.attachTimer=null;} if(this.attachReject){this.attachReject(new Error("CALL_ABORTED"));this.attachReject=null;} if(this.ws){this.ws.onopen=null;this.ws.onmessage=null;this.ws.onerror=null;this.ws.onclose=null;try{this.ws.close();}catch{}} this.ws=null; this.node?.port.postMessage({type:"clear"}); try{this.silenceSource?.stop();}catch{} try{this.source?.disconnect();}catch{} try{this.micGain?.disconnect();}catch{} this.micGain=null; try{this.roomGain?.disconnect();}catch{} this.roomGain=null; try{this.node?.disconnect();}catch{} this.stream?.getTracks().forEach(track=>track.stop()); this.stream=null; this.silenceSource=null; this.source=null; this.ctx=null; this.node=null; this.playbackPending=[];
    this.releaseOutputElement();
    this.outputDevices = [];
    this.routeMessage = "";
    this.retryOffered=reason==="Media progress stopped."||/^(?:Call|Media) ended: (?:CLOCK_(?:INVALID|STALE|UNTRUSTED)|ENDPOINT_(?:CLOSED|IO_ERROR|TLS_ERROR|BUSY_1|END_(?:9|10|11))|MEDIA_TIMEOUT|UPGRADE_TIMEOUT|RECOVERY_(?:TIMEOUT|NOT_READY))$/.test(reason||"");
    this.status=(this.retryOffered?"Audio was interrupted and the call ended. Select RETRY CALL to start a new call.":reason||"Call ended")+(awaitingPermission?" Dismiss the browser microphone prompt before starting another call.":""); this.metrics.backend="TERMINATED"; this.render();
    this.cleanupPromise=(async()=>{ if(ctx)await bounded(ctx.close(),3000,"AUDIO_CLOSE_TIMEOUT").catch(()=>{}); if(tellServer&&callId&&this._hass?.connection)await bounded(this._hass.connection.sendMessagePromise({type:"intercom_native/stop",call_id:callId,owner_generation:ownerGeneration,client_reason:clientReason,...(reason==="Media progress stopped."&&this.metrics.watchdog?{watchdog:this.metrics.watchdog}:{})}),3000,"STOP_TIMEOUT").catch(()=>{}); this.cleaning=false; if(this.pendingConfig){const config=this.pendingConfig;this.pendingConfig=null;this.setConfig(config);}else this.render(); })();
    return this.cleanupPromise;
  }
  async inspectOutputs() {
    if(this.outputCheckPending)return;
    this.outputCheckPending=true;
    const metrics=this.metrics;let outputs=[];
    const result={audioContextSetSinkId:typeof globalThis.AudioContext?.prototype?.setSinkId==="function",mediaElementSetSinkId:typeof globalThis.HTMLMediaElement?.prototype?.setSinkId==="function",selectAudioOutput:typeof navigator.mediaDevices?.selectAudioOutput==="function",audioSession:typeof navigator.audioSession?.type==="string",outputLabels:[],enumeration:"unavailable",physicalRoute:"unverified"};
    try {
      if(navigator.mediaDevices?.enumerateDevices){
        const devices=await bounded(navigator.mediaDevices.enumerateDevices(),3000,"OUTPUT_CHECK_TIMEOUT");
        outputs=devices.filter(device=>device.kind==="audiooutput").slice(0,8).map(device=>({kind:"audiooutput",deviceId:String(device.deviceId||""),label:String(device.label||"Unlabelled output").slice(0,80)}));
        result.outputLabels=outputs.map(device=>device.label);
        result.enumeration="complete";
      }
    }catch(error){result.enumeration=error?.message==="OUTPUT_CHECK_TIMEOUT"?"timeout":"failed";}
    finally{this.outputCheckPending=false;}
    if(this.metrics!==metrics)return;
    if(this.callId&&this.inflight&&result.enumeration==="complete")this.outputDevices=outputs;
    metrics.outputCapabilities=result; this.render();
  }
  async copyReport() { const inputNote=this.metrics.callerInput==="synthetic_silence"?" Synthetic silence uplink; microphone and physical speech were not tested.":""; const report={title:"Intercom M3 PoC metadata-only report",created_at:new Date().toISOString(),...this.metrics,status:this.status,note:`${this.metrics.simulation?"Simulated endpoint":"Real endpoint"}; no recording or audio payload included.${inputNote} Physical I/O and acoustic latency are unproven.`}; try{await navigator.clipboard.writeText(JSON.stringify(report,null,2));this.shadowRoot.querySelector("#copy").textContent="Metadata copied";}catch{this.shadowRoot.querySelector("#copy").textContent="Clipboard unavailable; select metadata below";} }
}

if (globalThis.customElements && !customElements.get("intercom-m3-poc-panel")) customElements.define("intercom-m3-poc-panel", IntercomM3PocPanel);
globalThis.IntercomM3FrontendTest = { b64url, frame, parseFrame, generation, canQueueAudio, safeServerMetrics, mediaCloseReason, ClockRelation, IntercomM3PocPanel, LENGTHS };
