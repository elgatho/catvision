// PWA domofonu: trzy akcje (Furtka, Kurier, Talk) + powiadomienia push o dzwonku. Bez frameworka.
'use strict';
const $app = document.getElementById('app');
const Q = new URLSearchParams(location.search);
const state = {cam: Q.get('cam') ? +Q.get('cam') : null, name: '', call: 'idle', level: null, https: false, httpsPort: 443, sub: null, installEv: null, busy: false, talk: null};
let pollT = null, lastCall = 'idle';

const el = (h) => { const t = document.createElement('template'); t.innerHTML = h.trim(); return t.content.firstChild; };
const esc = (s) => String(s).replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));

async function api(path, opt = {}) {
  const r = await fetch(path, Object.assign({credentials: 'same-origin', headers: {'X-UI': '1', 'Content-Type': 'application/json'}}, opt));
  if (r.status === 401) { showLogin(); throw new Error('Wymagane logowanie'); }
  let j = {}; try { j = await r.json(); } catch (e) {}
  if (!r.ok) throw new Error(j.error || (j.resp && JSON.stringify(j.resp)) || ('HTTP ' + r.status));
  return j;
}
const post = (p, o) => api(p, {method: 'POST', body: JSON.stringify(o || {})});

function msg(t, cls) { const m = document.getElementById('msg'); if (m) { m.textContent = t; m.className = 'msg ' + (cls || ''); } }

// ---------- logowanie ----------
function showLogin(err) {
  clearInterval(pollT);
  $app.innerHTML = '';
  const f = el(`<form class="login"><h1>🔔 Furtka</h1>
    <input name="u" placeholder="Użytkownik" autocomplete="username" autocapitalize="off" required>
    <input name="p" type="password" placeholder="Hasło" autocomplete="current-password" required>
    <button class="btn" type="submit">Zaloguj</button><div class="msg err" id="msg">${esc(err || '')}</div></form>`);
  f.onsubmit = async (e) => {
    e.preventDefault(); msg('Logowanie…');
    try {
      await fetch('/poc/login', {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({user: f.u.value, password: f.p.value, remember: true})}).then(async r => { if (!r.ok) throw new Error('Błędny login lub hasło'); });
      start();
    } catch (x) { msg(x.message, 'err'); }
  };
  $app.appendChild(f);
}

// ---------- ekran glowny ----------
function render() {
  $app.innerHTML = '';
  const admin = state.level === 'Administrator';
  const root = el(`<div>
    <h1>🔔 <span>${esc(state.name || 'Furtka')}</span><span class="st" id="st">…</span></h1>
    <div class="snap" id="snap"><span>Dotknij, aby odświeżyć podgląd</span></div>
    <div class="btns">
      <button class="btn furtka" id="b-furtka" ${admin ? '' : 'disabled'}>🚪 Furtka</button>
      <button class="btn kurier" id="b-kurier" ${admin ? '' : 'disabled'}>📦 Kurier<small>komunikat + otwarcie furtki</small></button>
      <button class="btn talk" id="b-talk" ${admin ? '' : 'disabled'}>🎙️ Talk</button>
      <button class="btn nuki" id="b-nuki" ${admin ? '' : 'disabled'}>🔓 Drzwi salon<small>Nuki – otwórz</small></button>
    </div>
    <div class="msg" id="msg">${admin ? '' : 'To konto nie ma uprawnień administratora – akcje wyłączone.'}</div>
    <div id="cards"></div></div>`);
  $app.appendChild(root);
  document.getElementById('snap').onclick = snap;
  document.getElementById('b-furtka').onclick = () => act('furtka', 'Otwieram furtkę…', 'Furtka otwarta');
  document.getElementById('b-kurier').onclick = () => act('kurier', 'Odtwarzam komunikat…', 'Komunikat dla kuriera odtwarzany, furtka otworzy się po nim');
  document.getElementById('b-talk').onclick = talkToggle;
  document.getElementById('b-nuki').onclick = async () => {
    if (state.busy) return; state.busy = true; msg('Otwieram drzwi…');
    try { await post('/poc/pwa/lock', {}); msg('Polecenie otwarcia drzwi wysłane', 'ok'); }
    catch (e) { msg('Błąd: ' + e.message, 'err'); }
    state.busy = false;
  };
  if (Q.get('talk')) msg('Dotknij „Talk”, aby rozmawiać', 'ok');
  paintStatus(); cards(); snap();
}

function paintStatus() {
  const s = document.getElementById('st'); if (!s) return;
  const t = {ring: 'DZWONI', onCall: 'rozmowa', idle: 'cisza'}[state.call] || state.call;
  s.textContent = t; s.className = 'st ' + state.call;
}

function snap() {
  const b = document.getElementById('snap'); if (!b || !state.cam || state.talk) return;
  const img = new Image();
  img.onload = () => { if (state.talk) return; b.innerHTML = ''; b.appendChild(img); };
  img.onerror = () => { if (!state.talk && !b.querySelector('img')) b.innerHTML = '<span>Brak podglądu – dotknij, aby ponowić</span>'; };
  img.src = `/ISAPI/Streaming/channels/${state.cam * 100 + 1}/picture?t=${Date.now()}`;
}

async function poll() {
  try {
    const j = await api('/poc/intercom');
    const l = j.intercoms || [];
    const c = l.find(x => x.id === state.cam) || l[0];
    if (!c) { msg('Brak domofonu w NVR', 'err'); return; }
    if (state.cam !== c.id) { state.cam = c.id; }
    state.name = c.name || state.name; state.call = c.call || 'idle';
    if (state.call === 'ring' && lastCall !== 'ring') snap();
    lastCall = state.call; paintStatus();
  } catch (e) { /* 401 pokazuje logowanie */ }
}

async function act(what, busy, ok) {
  if (state.busy) return; state.busy = true; msg(busy);
  try { await post('/poc/intercom/act', {cam: state.cam, act: what}); msg(ok, 'ok'); }
  catch (e) { msg('Błąd: ' + e.message, 'err'); }
  state.busy = false; poll();
}

// ---------- odsluch: fMP4 (video+audio) przez WebSocket + MSE, jak w UI NVR (porty 7681 ws / 7682 wss) ----------
const MS = window.ManagedMediaSource || window.MediaSource;
let NATIVE_VIDEO_PASSTHROUGH = new URLSearchParams(location.search).get("nativeVideo") === "1";
function livePlay(box, cam) {
  if (!MS) return null;
  const v = document.createElement('video'); v.autoplay = true; v.playsInline = true; v.setAttribute('playsinline', '');
  box.innerHTML = ''; box.appendChild(v);
  let ws, ms, sb, url, q = [], dead = false, retry, last = Date.now(), transcode = !NATIVE_VIDEO_PASSTHROUGH;
  const pump = () => { if (!sb || sb.updating || !q.length) return; try { sb.appendBuffer(q.shift()); } catch (e) { if (e.name === 'QuotaExceededError') q.length = 0; else fallbackToTranscode(); } };
  const tidy = () => { try {
    if (!sb || sb.updating || !v.buffered.length) return;
    const end = v.buffered.end(v.buffered.length - 1), st = v.buffered.start(0);
    if (end - v.currentTime > 4) v.currentTime = end - 1; else if (end - st > 12) sb.remove(st, end - 6);
  } catch (e) {} };
  const cleanup = () => { try { ws && (ws.onclose = null, ws.close()); } catch (e) {} try { url && URL.revokeObjectURL(url); } catch (e) {} v.removeAttribute('src'); v.load(); sb = ms = ws = url = null; q = []; };
  const fallbackToTranscode = () => {
    if (transcode) return;
    transcode = true; cleanup(); connect();
  };
  const connect = () => {
    if (dead) return; last = Date.now();
    ws = new WebSocket((location.protocol === 'https:' ? 'wss://' + location.hostname + ':7682/' : 'ws://' + location.hostname + ':7681/') + (cam * 100 + 1) + '?fmp4=1&audio=1' + (transcode ? '&transcode=1' : '')); ws.binaryType = 'arraybuffer';
    ws.onmessage = (e) => {
      last = Date.now();
      if (typeof e.data === 'string') {
        if (!MS.isTypeSupported('video/mp4; codecs="' + e.data + '"')) { fallbackToTranscode(); return; }
        ms = new MS(); url = URL.createObjectURL(ms); if (window.ManagedMediaSource) v.disableRemotePlayback = true; v.src = url;
        ms.addEventListener('sourceopen', () => { try {
          sb = ms.addSourceBuffer('video/mp4; codecs="' + e.data + '"'); try { sb.mode = 'sequence'; } catch (x) {}
          sb.addEventListener('updateend', () => { pump(); tidy(); }); pump();
        } catch (x) { fallbackToTranscode(); } }, {once: true});
      } else { q.push(new Uint8Array(e.data)); if (q.length > 150) q.splice(0, 100); pump(); v.play().catch(() => {}); }
    };
    ws.onclose = () => { cleanup(); if (!dead) retry = setTimeout(connect, 3000); };
  };
  connect();
  const w = setInterval(() => { if (Date.now() - last > 10000 && ws) ws.close(); }, 4000);
  return () => { dead = true; clearTimeout(retry); clearInterval(w); cleanup(); snap(); };
}

// ---------- Talk: mikrofon -> G.711 u-law 8 kHz -> /poc/intercom/talk (jak w UI NVR) ----------
function ulaw(x) { const s = x < 0 ? 0x80 : 0; let m = Math.min(Math.abs(Math.round(x * 32767)), 32635) + 132, e = 7; for (let k = 0x4000; (m & k) === 0 && e > 0; k >>= 1) e--; return ~(s | (e << 4) | ((m >> (e + 3)) & 15)) & 255; }
async function talkStop() {
  const x = state.talk; state.talk = null;
  if (x && x.stopPlay) x.stopPlay();
  const b = document.getElementById('b-talk'); if (b) { b.classList.remove('on'); b.innerHTML = '🎙️ Talk'; }
  if (x) { try { x.node.disconnect(); x.ctx.close(); x.stream.getTracks().forEach(t => t.stop()); } catch (e) {} }
  try { await post('/poc/intercom/talk', {cam: state.cam, op: 'stop'}); if (x && x.answered) await post('/poc/intercom/act', {cam: state.cam, act: 'hangup'}).catch(() => {}); } catch (e) {}
}
async function talkToggle() {
  if (state.talk) { await talkStop(); msg('Rozmowa zakończona'); return; }
  msg('');
  try {
    if (!navigator.mediaDevices) throw new Error('Mikrofon wymaga HTTPS');
    const stream = await navigator.mediaDevices.getUserMedia({audio: {echoCancellation: true, noiseSuppression: true}});
    const answered = state.call === 'ring';
    if (answered) await post('/poc/intercom/act', {cam: state.cam, act: 'answer'}).catch(() => {});
    const R = await post('/poc/intercom/talk', {cam: state.cam, op: 'start'}); if (!R.ok) throw new Error(R.error || 'nie udało się zacząć rozmowy');
    const ctx = new (window.AudioContext || window.webkitAudioContext)(); await ctx.resume();
    const src = ctx.createMediaStreamSource(stream), node = ctx.createScriptProcessor(4096, 1, 1);
    const ratio = ctx.sampleRate / 8000; let buf = [], pos = 0;
    node.onaudioprocess = (ev) => {
      const inp = ev.inputBuffer.getChannelData(0);
      for (; pos < inp.length; pos += ratio) buf.push(ulaw(inp[Math.floor(pos)]));
      pos -= inp.length;
      if (buf.length >= 1600) post('/poc/intercom/talk', {cam: state.cam, op: 'data', d: btoa(String.fromCharCode(...buf.splice(0, buf.length)))}).catch(() => {});
    };
    src.connect(node); node.connect(ctx.destination);
    state.talk = {ctx, node, stream, answered};
    state.talk.stopPlay = livePlay(document.getElementById('snap'), state.cam);
    const b = document.getElementById('b-talk'); b.classList.add('on'); b.innerHTML = '🔴 Zakończ rozmowę<small>słyszysz i mówisz</small>';
  } catch (e) { msg('Talk: ' + (e.message || e), 'err'); await talkStop(); }
}

// ---------- powiadomienia i instalacja ----------
const iOS = /iphone|ipad|ipod/i.test(navigator.userAgent);
const standalone = matchMedia('(display-mode: standalone)').matches || navigator.standalone;
const b64u = (s) => Uint8Array.from(atob(s.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - s.length % 4) % 4)), c => c.charCodeAt(0));

async function cards() {
  const c = document.getElementById('cards'); if (!c) return; c.innerHTML = '';
  if (!state.https) {
    const url = `https://${location.hostname}${state.httpsPort === 443 ? '' : ':' + state.httpsPort}/app/`;
    c.appendChild(el(`<div class="card"><b>Instalacja i powiadomienia wymagają HTTPS.</b><br>Aplikację można zainstalować tylko przy włączonym HTTPS (certyfikat musi być zaufany na telefonie).<div class="row"><a class="sm pri" href="${esc(url)}">Otwórz przez HTTPS</a></div></div>`));
    return;
  }
  if (!standalone && state.installEv) {
    const k = el('<div class="card"><b>Zainstaluj aplikację</b><br>Ikona na ekranie głównym, pełny ekran.<div class="row"><button class="sm pri">Zainstaluj</button></div></div>');
    k.querySelector('button').onclick = async () => { state.installEv.prompt(); await state.installEv.userChoice; state.installEv = null; cards(); };
    c.appendChild(k);
  } else if (!standalone && iOS) {
    c.appendChild(el('<div class="card"><b>iPhone / iPad:</b> dotknij „Udostępnij” → „Dodaj do ekranu początkowego”. Powiadomienia push na iOS działają dopiero z zainstalowanej aplikacji (iOS 16.4+).</div>'));
  }
  if (!('serviceWorker' in navigator) || !('PushManager' in window) || !('Notification' in window)) {
    c.appendChild(el('<div class="card"><b>Powiadomienia:</b> ta przeglądarka ich nie obsługuje' + (iOS && !standalone ? ' (najpierw dodaj aplikację do ekranu początkowego).' : '.') + '</div>'));
    return;
  }
  const perm = Notification.permission;
  if (perm === 'denied') { c.appendChild(el('<div class="card"><b>Powiadomienia zablokowane.</b> Odblokuj je w ustawieniach strony / aplikacji w telefonie.</div>')); return; }
  const reg = await navigator.serviceWorker.ready.catch(() => null);
  const sub = reg && await reg.pushManager.getSubscription();
  if (sub && perm === 'granted') {
    const k = el('<div class="card"><b>🔔 Powiadomienia o dzwonku włączone</b><div class="row"><button class="sm" id="p-test">Wyślij test</button><button class="sm" id="p-off">Wyłącz</button></div></div>');
    k.querySelector('#p-test').onclick = async () => { try { const r = await post('/poc/push/test', {cam: state.cam}); msg('Test wysłany (' + (r.codes || []).join(', ') + ')', 'ok'); } catch (e) { msg('Test: ' + e.message, 'err'); } };
    k.querySelector('#p-off').onclick = async () => { try { await post('/poc/push/unsubscribe', {endpoint: sub.endpoint}); } catch (e) {} await sub.unsubscribe(); cards(); };
    c.appendChild(k);
  } else {
    const k = el('<div class="card"><b>Powiadomienia o dzwonku</b><br>Telefon zadzwoni i pokaże przyciski Furtka / Kurier / Talk.<div class="row"><button class="sm pri">Włącz powiadomienia</button></div></div>');
    k.querySelector('button').onclick = enablePush;
    c.appendChild(k);
  }
}

async function enablePush() {
  try {
    const p = await Notification.requestPermission();
    if (p !== 'granted') throw new Error('brak zgody na powiadomienia');
    await syncPush(true);
    msg('Powiadomienia włączone', 'ok');
  } catch (e) { msg('Powiadomienia: ' + e.message, 'err'); }
  cards();
}

// (re)subskrypcja i zapis na serwerze; przy kazdym otwarciu, gdy zgoda jest nadana (serwer mogl stracic liste)
async function syncPush(create) {
  const reg = await navigator.serviceWorker.ready;
  let sub = await reg.pushManager.getSubscription();
  if (!sub && !create) return;
  if (!sub) sub = await reg.pushManager.subscribe({userVisibleOnly: true, applicationServerKey: b64u((await api('/poc/push/key')).key)});
  await post('/poc/push/subscribe', {sub: sub.toJSON(), ua: navigator.userAgent});
}

// ---------- start ----------
async function start() {
  let me = {};
  try { me = await fetch('/poc/me', {credentials: 'same-origin'}).then(r => r.json()); } catch (e) {}
  if (!me.user) return showLogin();
  state.level = me.level;
  await poll();
  render();
  clearInterval(pollT); pollT = setInterval(() => { if (!document.hidden) poll(); }, 3000);
  if (state.https && state.level === 'Administrator' && 'Notification' in window && Notification.permission === 'granted' && 'serviceWorker' in navigator) syncPush(false).catch(() => {});
}

async function boot() {
  try {
    const c = await fetch('/app/config.json').then(r => r.json());
    state.https = !!c.https && window.isSecureContext; state.httpsPort = c.https_port;
    NATIVE_VIDEO_PASSTHROUGH = NATIVE_VIDEO_PASSTHROUGH || c.native_video_passthrough === true;
  } catch (e) {}
  if (state.https) {   // manifest i SW tylko przez HTTPS => bez HTTPS przegladarka nie zaproponuje instalacji
    document.head.appendChild(Object.assign(document.createElement('link'), {rel: 'manifest', href: '/app/manifest.webmanifest'}));
    if ('serviceWorker' in navigator) {
      navigator.serviceWorker.register('/app/sw.js', {scope: '/app/'}).catch(() => {});
      navigator.serviceWorker.addEventListener('message', (e) => { if (e.data && e.data.type === 'ring') { poll(); snap(); } });
    }
  }
  start();
}
window.addEventListener('beforeinstallprompt', (e) => { e.preventDefault(); state.installEv = e; cards(); });
window.addEventListener('appinstalled', () => { state.installEv = null; cards(); });
document.addEventListener('visibilitychange', () => { if (!document.hidden && state.level) { poll(); } });
boot();
