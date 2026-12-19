import { $, api, fmt } from './api.js';
import { getAuthToken } from './auth.js';
import { ICON } from './icons.js';

const WORKLET = `
class P extends AudioWorkletProcessor {
  constructor() {
    super();
    this.b = new Float32Array(2048);
    this.n = 0;
  }
  process(inputs) {
    const c = inputs[0][0];
    if (!c) return true;
    for (const v of c) {
      this.b[this.n++] = v;
      if (this.n === 2048) {
        this.port.postMessage(this.b.slice());
        this.n = 0;
      }
    }
    return true;
  }
}
registerProcessor('p', P);
`;

let callState = null;

export function getActiveCall() {
  return callState;
}

export function setCallConfig(cfg) {
  callState = cfg;
}

function getWsOrigin() {
  const meta = document.querySelector('meta[name="ws-origin"]');
  if (meta?.content) return meta.content.replace(/\/$/, '');
  if (window.CHAUKANNA_WS_ORIGIN) return String(window.CHAUKANNA_WS_ORIGIN).replace(/\/$/, '');
  return `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}`;
}

function updateMuteUI() {
  const btn = $('#mute-btn');
  const iconEl = $('#mute-icon');
  const labelEl = $('#mute-label');
  if (!btn || !callState) return;
  const muted = Boolean(callState.muted);
  btn.setAttribute('aria-pressed', String(muted));
  btn.classList.toggle('call-muted', muted);
  if (iconEl) iconEl.innerHTML = muted ? ICON.micOff(16) : ICON.mic(16);
  if (labelEl) labelEl.textContent = muted ? 'Unmute' : 'Mute';
}

export async function initCallScreen() {
  if (!callState) {
    location.hash = 'setup';
    return;
  }
  callState.muted = false;
  ['#timer', '#wave', '#who', '#warn', '#err', '#active-controls', '#tr'].forEach((s) => ($(s).hidden = true));
  $('#incoming').style.display = 'flex';
  $('#end').disabled = false;
  $('#answer').innerHTML = `${ICON.phone(16)} Answer call`;
  $('#tr').innerHTML = '';
  $('#timer').textContent = '00:00';
  $('#trtoggle').textContent = 'Show transcript';
  $('#status').textContent = 'Incoming simulation';
  $('#dot').className = 'dot';
  $('#ring').classList.add('ringing');
  updateMuteUI();

  let callerName = callState.callerName || 'Inspector Rathore';
  let callerOrg = callState.callerOrg
    ? `${callState.callerOrg} · Practice simulation`
    : 'Fictional agency · Practice simulation';
  if (!callState.callerName) {
    try {
      const sc = await api('/api/scenarios/' + encodeURIComponent(callState.sc || 'digital_arrest'));
      if (sc) {
        callerName = sc.caller_name || callerName;
        callerOrg = `${sc.caller_org} · Practice simulation`;
      }
    } catch {}
  }
  callState.callerName = callerName;
  $('#caller-name').textContent = callerName;
  $('#sub').textContent = callerOrg;
}

function fail(msg) {
  $('#err').innerHTML = `${ICON.alert(16)}<span>${msg}</span>`;
  $('#err').hidden = false;
  $('#dot').className = 'dot bad';
  $('#status').textContent = 'Connection error';
  $('#ring').classList.remove('ringing');
  $('#active-controls').hidden = true;
  $('#incoming').style.display = 'flex';
  $('#answer').innerHTML = `${ICON.refresh(16)} Try again`;
}

function stopAudio() {
  if (!callState?.srcs) return;
  callState.srcs.forEach((s) => {
    try {
      s.stop();
    } catch {}
  });
  callState.srcs.clear();
  callState.next = 0;
}

function play(buf) {
  if (!callState?.outCtx) return;
  const i = new Int16Array(buf);
  const f = new Float32Array(i.length);
  for (let k = 0; k < i.length; k++) f[k] = i[k] / 32768;
  const b = callState.outCtx.createBuffer(1, f.length, 24000);
  b.copyToChannel(f, 0);
  const s = callState.outCtx.createBufferSource();
  s.buffer = b;
  s.connect(callState.outAn);
  callState.next = Math.max(callState.next, callState.outCtx.currentTime + 0.03);
  s.start(callState.next);
  callState.next += b.duration;
  callState.srcs.add(s);
  s.onended = () => callState?.srcs?.delete(s);
}

function rms(an) {
  const d = new Uint8Array(an.fftSize);
  an.getByteTimeDomainData(d);
  let s = 0;
  for (const v of d) s += ((v - 128) / 128) ** 2;
  return Math.sqrt(s / d.length);
}

function draw() {
  if (!callState?.inAn) return;
  const cv = $('#wave');
  const g = cv.getContext('2d');
  const W = cv.width;
  const H = cv.height;
  g.clearRect(0, 0, W, H);
  const ai = callState.outCtx.currentTime < callState.next - 0.05 && rms(callState.outAn) > 0.01;
  const me = !callState.muted && rms(callState.inAn) > 0.02;
  const an = ai ? callState.outAn : callState.inAn;
  const d = new Uint8Array(an.fftSize);
  an.getByteTimeDomainData(d);
  g.fillStyle = ai ? '#F87171' : callState.muted ? '#64748B' : '#F59E0B';
  const n = 52;
  const w = W / n;
  for (let i = 0; i < n; i++) {
    const v = Math.abs(d[Math.floor((i * d.length) / n)] - 128) / 128;
    const h = callState.muted && !ai ? 4 : Math.max(4, v * H * 2.4);
    g.fillRect(i * w + 3, (H - h) / 2, w - 6, h);
  }
  $('#who-text').textContent = ai
    ? `${callState.callerName || 'Caller'} is speaking`
    : callState.muted
    ? 'Microphone muted'
    : me
    ? 'You are speaking'
    : 'Listening…';
  callState.raf = requestAnimationFrame(draw);
}

export function cleanupCall() {
  if (!callState) return;
  callState.live = false;
  cancelAnimationFrame(callState.raf);
  clearInterval(callState.tm);
  if (callState.workletUrl) {
    URL.revokeObjectURL(callState.workletUrl);
    callState.workletUrl = null;
  }
  callState.stream?.getTracks().forEach((t) => t.stop());
  try {
    callState.inCtx?.close();
    callState.outCtx?.close();
  } catch {}
  try {
    callState.ws?.close();
  } catch {}
}

export function teardownCall() {
  cleanupCall();
  callState = null;
}

async function answer() {
  if (!callState) return;
  $('#err').hidden = true;
  $('#status').textContent = 'Connecting…';
  $('#incoming').style.display = 'none';

  try {
    callState.stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
  } catch {
    return fail('Microphone unavailable. Allow microphone access in your browser (HTTPS or localhost) and try again.');
  }

  try {
    callState.inCtx = new AudioContext();
    try {
      callState.outCtx = new AudioContext({ sampleRate: 24000 });
    } catch {
      callState.outCtx = new AudioContext();
    }
    await callState.outCtx.resume();
    callState.workletUrl = URL.createObjectURL(new Blob([WORKLET], { type: 'text/javascript' }));
    await callState.inCtx.audioWorklet.addModule(callState.workletUrl);
    const src = callState.inCtx.createMediaStreamSource(callState.stream);
    const node = new AudioWorkletNode(callState.inCtx, 'p');
    callState.inAn = callState.inCtx.createAnalyser();
    callState.inAn.fftSize = 512;
    src.connect(callState.inAn);
    src.connect(node);

    callState.outAn = callState.outCtx.createAnalyser();
    callState.outAn.fftSize = 512;
    callState.outAn.connect(callState.outCtx.destination);
    callState.srcs = new Set();
    callState.next = 0;

    const r = callState.inCtx.sampleRate / 16000;
    node.port.onmessage = (e) => {
      if (!callState?.live || callState.muted || callState.ws?.readyState !== 1) return;
      const f = e.data;
      const o = new Int16Array(Math.floor(f.length / r));
      for (let i = 0; i < o.length; i++) {
        let s = 0;
        let n = 0;
        for (let k = Math.floor(i * r); k < Math.min(f.length, Math.floor((i + 1) * r)); k++) {
          s += f[k];
          n++;
        }
        o[i] = Math.max(-1, Math.min(1, s / (n || 1))) * 32767;
      }
      callState.ws.send(o.buffer);
    };
  } catch (e) {
    cleanupCall();
    return fail('Audio setup failed: ' + e.message);
  }

  const token = await getAuthToken();
  const params = new URLSearchParams({
    lang: callState.lang,
    difficulty: callState.diff,
    scenario: callState.sc || 'digital_arrest',
    challenge: callState.ch || '',
    player: callState.player || '',
    share: callState.share ? '1' : '0',
    token: token || '',
  });
  const ws = (callState.ws = new WebSocket(`${getWsOrigin()}/ws/call?${params.toString()}`));
  ws.binaryType = 'arraybuffer';

  ws.onmessage = (e) => {
    if (typeof e.data !== 'string') return play(e.data);
    const m = JSON.parse(e.data);
    if (m.type === 'ready') {
      callState.live = true;
      callState.t0 = Date.now();
      $('#ring').classList.remove('ringing');
      $('#status').textContent = 'Live simulation · Mic active';
      $('#dot').className = 'dot on';
      ['#timer', '#wave', '#who', '#active-controls'].forEach((s) => ($(s).hidden = false));
      callState.raf = requestAnimationFrame(draw);
      callState.tm = setInterval(() => ($('#timer').textContent = fmt((Date.now() - callState.t0) / 1000)), 500);
    } else if (m.type === 't') {
      const tr = $('#tr');
      const last = tr.lastElementChild;
      if (last && last.className === m.who) {
        last.textContent += m.text;
      } else {
        const p = document.createElement('p');
        p.className = m.who;
        p.textContent = m.text;
        tr.append(p);
      }
      tr.scrollTop = tr.scrollHeight;
    } else if (m.type === 'interrupted') {
      stopAudio();
    } else if (m.type === 'warn') {
      $('#warn').hidden = false;
    } else if (m.type === 'error') {
      cleanupCall();
      fail(m.message);
    } else if (m.type === 'ended') {
      const id = m.session_id;
      cleanupCall();
      callState = null;
      location.hash = 'debrief/' + id;
    }
  };

  ws.onerror = () => {
    if (callState && !callState.live) fail('Could not reach the Chaukanna server.');
  };

  ws.onclose = () => {
    if (callState && callState.live) {
      const hasT = $('#tr').children.length > 0;
      cleanupCall();
      callState = null;
      fail(hasT ? 'Connection dropped unexpectedly. Your partial session was saved in My Progress.' : 'Connection lost before conversation started.');
    }
  };
}

export function bindCallControls() {
  $('#decline').onclick = () => {
    callState = null;
    location.hash = 'setup';
  };
  $('#answer').onclick = answer;
  $('#mute-btn').onclick = () => {
    if (!callState) return;
    callState.muted = !callState.muted;
    callState.stream?.getAudioTracks().forEach((t) => (t.enabled = !callState.muted));
    $('#status').textContent = callState.muted ? 'Live simulation · Mic muted' : 'Live simulation · Mic active';
    updateMuteUI();
  };
  $('#end').onclick = () => {
    $('#status').textContent = 'Ending call…';
    $('#end').disabled = true;
    try {
      callState?.ws?.send(JSON.stringify({ type: 'end' }));
    } catch {}
    setTimeout(() => {
      if (callState) {
        cleanupCall();
        callState = null;
        location.hash = 'progress';
      }
    }, 6000);
  };
  $('#trtoggle').onclick = () => {
    const t = $('#tr');
    t.hidden = !t.hidden;
    $('#trtoggle').textContent = t.hidden ? 'Show transcript' : 'Hide transcript';
  };
}
