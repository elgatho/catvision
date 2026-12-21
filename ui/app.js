import {h, render} from "preact";
import {useState, useEffect, useRef, useErrorBoundary} from "preact/hooks";
import htm from "htm";
import {Manual} from "./manual.js";
const html = htm.bind(h);

// ---------- API ----------
async function api(path, opt = {}) {
  const r = await fetch(path, {credentials: "same-origin", ...opt, headers: {"X-UI": "1", ...(opt.headers || {})}});
  if (r.status === 401) { const e = new Error("unauthorized"); e.code = 401; throw e; }
  if (!r.ok) { let m = ""; try { m = (await r.json()).error || ""; } catch {} const e = new Error(m || path + " → " + r.status); e.code = r.status; throw e; }
  const t = await r.text();
  try { return JSON.parse(t); } catch { return t; }
}

// ---------- helpers ----------
const fmtBytes = b => b == null ? "–" : b >= 1e12 ? (b / 1e12).toFixed(2) + " TB" : b >= 1e9 ? (b / 1e9).toFixed(1) + " GB" : (b / 1e6).toFixed(0) + " MB";
const fmtDur = s => { s = Math.floor(s); const d = Math.floor(s / 86400), hh = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60); return (d ? d + "d " : "") + hh + "h " + m + "m"; };
const hhmm = ts => new Date(ts * 1000).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"});
const ago = s => s < 90 ? Math.round(s) + " s ago" : s < 5400 ? Math.round(s / 60) + " min ago" : s < 172800 ? Math.round(s / 3600) + " h ago" : Math.round(s / 86400) + " d ago";
const EV = {vmd: "Motion", motion: "Motion", linedetection: "Line crossing", fielddetection: "Intrusion", tamperdetection: "Tamper", shelteralarm: "Tamper",
  videoloss: "Video loss", diskerror: "Disk error", diskfull: "Disk full", regionEntrance: "Region entrance", regionExiting: "Region exiting", PIR: "PIR"};
const evName = t => EV[t] || t;
const evKey = t => t === "vmd" ? "motion" : t;
const EVCOL = {motion: "#e08a00", PIR: "#8e44ad", linedetection: "#2e86de", fielddetection: "#c0392b", tamperdetection: "#d81b60", shelteralarm: "#d81b60",
  videoloss: "#7f8c8d", diskerror: "#6d4c41", diskfull: "#6d4c41", regionEntrance: "#16a085", regionExiting: "#27ae60", intercom: "#00a3a3"};
const evCol = t => { t = evKey(t); if (EVCOL[t]) return EVCOL[t]; let h = 0; for (const ch of String(t)) h = (h * 31 + ch.charCodeAt(0)) % 360; return "hsl(" + h + ",60%,45%)"; };

// ---------- login ----------
function Login({onOk}) {
  const [u, setU] = useState("admin"), [p, setP] = useState(""), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  const go = async e => {
    e.preventDefault(); setBusy(true); setErr("");
    try {
      await api("/poc/login", {method: "POST", body: JSON.stringify({user: u, password: p})});
      onOk();
    } catch (x) { setErr(x.code === 401 ? "Wrong user name or password." : "Cannot reach the NVR."); }
    setBusy(false);
  };
  return html`<div class="login"><form class="card" onSubmit=${go}>
    <img src="/ui/logo.png" alt="CATvision"/>
    <label>User name<input value=${u} onInput=${e => setU(e.target.value)} autocomplete="username"/></label>
    <label>Password<input type="password" value=${p} onInput=${e => setP(e.target.value)} autocomplete="current-password" autofocus/></label>
    <div class="err">${err}</div>
    <button class="p" disabled=${busy || !p}>Log in</button>
  </form></div>`;
}

function Setup({onOk}) {
  const [u, setU] = useState("admin"), [p, setP] = useState(""), [p2, setP2] = useState(""), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  const bad = p.length < 8 ? "At least 8 characters." : p !== p2 ? "Passwords do not match." : "";
  const go = async e => {
    e.preventDefault(); setBusy(true); setErr("");
    try {
      await api("/poc/setup", {method: "POST", body: JSON.stringify({user: u, password: p})});
      onOk();
    } catch (x) { setErr(x.code === 409 ? "Already set up - reload the page." : x.code === 400 ? "Use 8-64 printable ASCII characters and a plain user name." : "Cannot reach the NVR."); }
    setBusy(false);
  };
  return html`<div class="login"><form class="card" onSubmit=${go}>
    <img src="/ui/logo.png" alt="CATvision"/>
    <p>Welcome! Create the administrator account for this NVR.</p>
    <label>User name<input value=${u} onInput=${e => setU(e.target.value)} autocomplete="username"/></label>
    <label>Password<input type="password" value=${p} onInput=${e => setP(e.target.value)} autocomplete="new-password" autofocus/></label>
    <label>Repeat password<input type="password" value=${p2} onInput=${e => setP2(e.target.value)} autocomplete="new-password"/></label>
    <div class="err">${err || (p || p2 ? bad : "")}</div>
    <button class="p" disabled=${busy || !u || !!bad}>Create account</button>
  </form></div>`;
}

// ---------- dashboard ----------
function usePoll(paths, ms) {
  const [d, setD] = useState({});
  const [err, setErr] = useState(null);
  useEffect(() => {
    let live = true, t;
    const tick = async () => {
      try {
        const r = await Promise.all(paths.map(p => api(p)));
        if (live) { setD(Object.fromEntries(paths.map((p, i) => [p, r[i]]))); setErr(null); }
      } catch (e) { if (e.code === 401) location.reload(); else if (live) setErr(e.message); }
      if (live) t = setTimeout(tick, ms);
    };
    tick();
    return () => { live = false; clearTimeout(t); };
  }, []);
  return [d, err];
}

function CamCard({c, auth, last, me, onChange}) {
  const toggle = async () => { try { await api("/poc/camera/" + c.id + "/enabled", {method: "POST", body: c.enabled ? "0" : "1"}); onChange && onChange(); } catch (e) { alert(e.message); } };
  const blocked = auth && auth.blocked_until > Date.now() / 1000;
  const online = c.enabled && c.events_age != null && c.events_age < 90;
  const cls = !c.enabled ? "" : blocked ? "bad" : online ? "ok" : "warn";
  const rec = c.enabled && c.rec_age != null && c.rec_age < 90;
  return html`<div class="card">
    <div class="t"><span class=${"dot " + cls}></span>${c.name || "Camera " + c.id}</div>
    <div class="s">#${c.id} · ${c.ip} · ${c.proto}</div>
    <div>
      ${!c.enabled && html`<span class="pill">Deactivated</span>`}
      ${blocked && html`<span class="pill bad" title=${auth.last_err || ""}>Auth failed – retry ${hhmm(auth.blocked_until)}</span>`}
      ${c.enabled && !blocked && !online && html`<span class="pill warn">No events stream</span>`}
      ${online && html`<span class="pill ok">Online</span>`}
      ${rec && html`<span class="pill ok">Recording</span>`}
    </div>
    <div class="s">${last ? "Last event: " + evName(last[1]) + ", " + ago(Date.now() / 1000 - last[2]) : "No recent events"}</div>
    ${me && me.level === "Administrator" && html`<button onClick=${toggle}>${c.enabled ? "Deactivate" : "Activate"}</button>`}
  </div>`;
}

function Bar({frac}) { return html`<div class="bar"><i class=${frac > .9 ? "hi" : ""} style=${"width:" + Math.min(100, Math.max(0, frac * 100)).toFixed(1) + "%"}></i></div>`; }

function Overview({me}) {
  const [d, err] = usePoll(["/poc/status", "/poc/storage", "/poc/resources", "/poc/about", "/poc/auth"], 5000);
  const st = d["/poc/status"], sto = d["/poc/storage"], res = d["/poc/resources"], ab = d["/poc/about"], au = d["/poc/auth"] || {};
  if (!st) return html`<div class="soon">${err ? "Error: " + err : "Loading…"}</div>`;
  const lastBy = {};
  for (const e of st.events || []) if (e[0] && !(e[0] in lastBy)) lastBy[e[0]] = e;
  const used = res && res.mem_total ? 1 - res.mem_avail / res.mem_total : null;
  const cpu = res ? Math.min(1, res.load[0] / res.cpus) : null;
  const sysEv = (st.events || []).filter(e => !e[0] && e[3] > Date.now() / 1000 - 600);
  return html`<div>
    ${sysEv.length > 0 && html`<div class="card" style="border-color:var(--bad);margin-bottom:12px">${sysEv.map(e => html`<span class="pill bad">${evName(e[1])} · ${hhmm(e[2])}</span>`)}</div>`}
    <div class="grid">
      <div class="card"><div class="s">CPU load</div><div class="big">${res ? res.load[0].toFixed(2) : "–"}</div><div class="s">${res ? res.cpus + " cores" : ""}</div><${Bar} frac=${cpu || 0}/></div>
      <div class="card"><div class="s">Memory (host)</div><div class="big">${used != null ? Math.round(used * 100) + "%" : "–"}</div><div class="s">${res ? fmtBytes(res.mem_total - res.mem_avail) + " of " + fmtBytes(res.mem_total) : ""}</div><${Bar} frac=${used || 0}/></div>
      <div class="card"><div class="s">Uptime</div><div class="big">${fmtDur(st.uptime)}</div><div class="s">API ${fmtDur(st.api_uptime)}</div></div>
      <div class="card"><div class="s">Version</div><div class="big">${ab ? ab.build : "–"}</div><div class="s">${ab ? ab.serial + " · " + ab.cams + "/" + ab.max_cams + " cameras" : ""}</div></div>
      ${(sto && sto.disks || []).map(k => html`<div class="card" key=${k.name}>
        <div class="s"><span class=${"dot " + (k.state === "ok" ? "ok" : "bad")}></span>Storage ${k.name}</div>
        <div class="big">${fmtBytes(k.total - k.free)}</div><div class="s">of ${fmtBytes(k.total)} · recordings ${fmtBytes(k.recordings)}</div>
        <${Bar} frac=${(k.total - k.free) / k.total}/>
        <div>${k.state !== "ok" && html`<span class="pill bad">${k.reason}</span>`}${k.full && html`<span class="pill warn">Full</span>`}<span class="pill">${k.settings.property}</span></div>
      </div>`)}
    </div>
    <h2><a href="#/system/Cameras" class="hl">Cameras ›</a></h2>
    <table class="tbl"><thead><tr><th></th><th>ID</th><th>Name</th><th>IP</th><th>Protocol</th><th>Model</th><th>Firmware</th><th>Last event</th><th>Recordings</th><th title="Recorder ffmpeg restarts after a write stall (24 h / 1 h)">Rec. restarts 24 h</th></tr></thead><tbody>
    ${st.cams.map(c => { const online = c.enabled && c.events_age != null && c.events_age < 90, blocked = au[c.id] && au[c.id].blocked, last = lastBy[c.id], sz = (sto && sto.cam_sizes || {})[c.id];
      return html`<tr key=${c.id}><td><span class=${"dot " + (!c.enabled ? "" : blocked ? "bad" : online ? "ok" : "warn")}></span></td><td>${c.id}</td><td>${c.name || "Camera " + c.id}</td>
        <td>${c.ip ? html`<a href=${"http://" + c.ip + "/"} target="_blank" rel="noopener">${c.ip}</a>` : "–"}</td><td>${c.proto || "–"}</td><td>${c.model || "–"}</td><td>${c.firmware || "–"}</td>
        <td>${last ? evName(last[1]) + " · " + hhmm(last[2]) : "–"}</td><td>${sz != null ? fmtBytes(sz) : "–"}</td><td>${c.enabled ? (c.restarts || [0, 0])[0] + " (" + (c.restarts || [0, 0])[1] + " in last 1 h)" : "–"}</td></tr>`; })}
    </tbody></table>
  </div>`;
}

const FUNC_ICONS = {motion: ["🏃", "Motion detection"], tamper: ["🛡️", "Video tampering"], line: ["📏", "Line crossing"], field: ["🔲", "Intrusion (field detection)"],
  regionEntrance: ["➡️", "Region entrance"], regionExiting: ["⬅️", "Region exiting"], face: ["🙂", "Face detection"], pir: ["🔥", "PIR alarm"], scene: ["🎬", "Scene change"],
  audio: ["🔊", "Audio"], twoway: ["🎙️", "Two-way audio"], io: ["🔌", "Alarm I/O"], ptz: ["🕹️", "PTZ"], vehicle: ["🚗", "Vehicle detection"], behavior: ["🧠", "Behavior analysis (VCA)"], other: ["✨", "Other smart events"]};

function CamList({me}) {
  const [d, err] = usePoll(["/poc/status", "/poc/auth"], 5000);
  const [pop, setPop] = useState(false);
  const st = d["/poc/status"], au = d["/poc/auth"] || {}, adm = me && me.level === "Administrator";
  if (!st) return html`<div class="soon">${err ? "Error: " + err : "Loading…"}</div>`;
  const lastBy = {};
  for (const e of st.events || []) if (e[0] && !(e[0] in lastBy)) lastBy[e[0]] = e;
  const toggle = async c => { try { await api("/poc/camera/" + c.id + "/enabled", {method: "POST", body: c.enabled ? "0" : "1"}); setTimeout(() => location.reload(), 300); } catch (e) { alert(e.message); } };
  const [edit, setEdit] = useState(null);
  return html`<div><h2>Cameras</h2>
    <table class="tbl"><thead><tr><th></th><th>#</th><th>Name</th><th>IP</th><th>Protocol</th><th>State</th><th>Functions</th><th>Last event</th>${adm && html`<th></th>`}</tr></thead><tbody>
    ${st.cams.map(c => { const online = c.enabled && c.events_age != null && c.events_age < 90, blocked = au[c.id] && au[c.id].blocked, last = lastBy[c.id];
      return html`<tr key=${c.id}><td><span class=${"dot " + (!c.enabled ? "" : blocked ? "bad" : online ? "ok" : "warn")}></span></td><td>${c.id}</td><td>${c.name || "Camera " + c.id}${adm && html` <a title="Edit camera" style="cursor:pointer" onClick=${() => setEdit(c.id)}>✎</a>`}</td><td>${c.ip || "–"}</td><td>${c.proto || "–"}</td>
        <td>${!c.enabled ? html`<span class="pill">Deactivated</span>` : blocked ? html`<span class="pill bad">Auth failed</span>` : online ? html`<span class="pill ok">Online</span>` : html`<span class="pill warn">No events stream</span>`}${c.enabled && c.rec_age != null && c.rec_age < 120 && html`<span class="pill">Recording</span>`}</td>
        <td class="fi">${(c.funcs || []).filter(f => FUNC_ICONS[f]).map(f => html`<span key=${f} title=${FUNC_ICONS[f][1]}>${FUNC_ICONS[f][0]}</span>`)}</td>
        <td>${last ? evName(last[1]) + ", " + ago(Date.now() / 1000 - last[2]) : "–"}</td>
        ${adm && html`<td><button onClick=${() => toggle(c)}>${c.enabled ? "Deactivate" : "Activate"}</button></td>`}</tr>`; })}
    </tbody></table>
    ${adm && html`<div style="margin-top:10px"><button class="plus" title="Add camera" onClick=${() => setPop(true)}>＋</button></div>`}
    ${edit != null && html`<div class="modal" onClick=${e => e.target === e.currentTarget && setEdit(null)}><div class="mbox"><button class="x" onClick=${() => setEdit(null)}>✕</button><${EditCamera} id=${edit} onDone=${() => location.reload()}/></div></div>`}
    ${pop && html`<div class="modal" onClick=${e => e.target === e.currentTarget && setPop(false)}><div class="mbox"><button class="x" onClick=${() => setPop(false)}>✕</button><${AddCamera}/></div></div>`}
  </div>`;
}

function ServerSettings() {
  const [f, setF] = useState(null), [msg, setMsg] = useState("");
  useEffect(() => { api("/poc/server").then(setF, e => setMsg(e.message)); }, []);
  if (!f) return html`<div class="soon">${msg || "Loading…"}</div>`;
  const save = async () => { try { setF(await api("/poc/server", {method: "POST", body: JSON.stringify(f)})); setMsg("Saved. Reload the live view pages (F5) to apply."); } catch (e) { setMsg("Failed: " + e.message); } };
  return html`<div class="card" style="max-width:560px"><div class="t">Server settings</div>
    <label><input type="checkbox" checked=${f.browser_native_passthrough} onChange=${e => setF({...f, browser_native_passthrough: e.target.checked})}/> Live view in browser: use the camera codec directly (H.264/H.265, no transcoding)</label>
    <div class="s">Lower CPU load and best quality. If the browser can't play the codec (e.g. H.265 in some browsers), it automatically falls back to transcoding. Off = always transcode to H.264. Per-browser override: add <code>?nativeVideo=1</code> to the address.</div>
    <label style="margin-top:12px;display:block"><input type="checkbox" checked=${f.sdk_h264_passthrough} onChange=${e => setF({...f, sdk_h264_passthrough: e.target.checked})}/> Hik-Connect / SDK live: send H.264 cameras natively (experimental)</label>
    <div class="s">Off (default) = H.264 cameras are transcoded to H.265, which is the verified path with the Hik-Connect app. On = no transcoding (lower CPU, no start delay), but not verified with the app - if live view stops working, turn it off. Applies to newly opened live views.</div>
    <div class="row"><button onClick=${save}>Save</button></div><div class="s">${msg}</div></div>`;
}

function Services({me}) {
  const [sub, setSub] = useState("Status");
  const [d] = usePoll(["/poc/status", "/poc/resources", "/poc/about"], 5000);
  const [q, setQ] = useState(""), [svc, setSvc] = useState(""), [log, setLog] = useState("");
  const st = d["/poc/status"], res = d["/poc/resources"], ab = d["/poc/about"];
  useEffect(() => {
    if (sub !== "Logs") return;
    let on = true;
    const f = () => api("/poc/logs?n=300&svc=" + encodeURIComponent(svc) + "&q=" + encodeURIComponent(q)).then(t => on && setLog(typeof t === "string" ? t : JSON.stringify(t)), () => {});
    f(); const i = setInterval(f, 4000); return () => { on = false; clearInterval(i); };
  }, [sub, svc, q]);
  const subs = ["Status", "Resources", "Logs"].concat(me && me.level === "Administrator" ? ["Settings", "Backup"] : []);
  return html`<div><div class="evtabs">${subs.map(k => html`<a class=${sub === k ? "on" : ""} onClick=${() => setSub(k)}>${k}</a>`)}</div>
    ${sub === "Status" && html`<div class="grid">
      <div class="card"><div class="t">Device</div>${ab ? html`<div class="s">${ab.name}<br/>Serial ${ab.serial}<br/>Build ${ab.build} (${ab.built})<br/>Started ${ab.started}<br/>${ab.cams}/${ab.max_cams} cameras</div>` : "…"}</div>
      <div class="card"><div class="t">Runtime</div>${ab ? html`<div class="s">Python ${ab.python}<br/>ffmpeg ${ab.ffmpeg}<br/>Kernel ${ab.kernel}<br/>${ab.cpus} CPUs</div>` : "…"}</div>
      <div class="card"><div class="t">Services</div>${st && html`<div class="s">${(Array.isArray(st.services) ? st.services : Object.entries(st.services || {})).map(x => Array.isArray(x) ? x.join(": ") : JSON.stringify(x)).join(" · ")}</div>`}</div>
      <div class="card"><div class="t">Uptime</div>${st && html`<div class="s">System ${fmtDur(st.uptime)}<br/>API ${fmtDur(st.api_uptime)}</div>`}</div></div>`}
    ${sub === "Resources" && res && html`<div><div class="s">Load ${res.load.map(x => x.toFixed(2)).join(" / ")} · ${res.cpus} CPUs · memory ${fmtBytes(res.mem_total - res.mem_avail)} / ${fmtBytes(res.mem_total)}</div>
      <table class="tbl"><tr><th>Service</th><th>CPU</th><th>RSS</th><th>Procs</th><th>ffmpeg</th></tr>
      ${Object.entries(res.svc).map(([k, v]) => html`<tr><td>${k}</td><td>${v.cpu != null ? v.cpu : "–"}</td><td>${v.rss != null ? fmtBytes(v.rss) : "–"}</td><td>${v.procs != null ? v.procs : "–"}</td><td>${v.ffmpeg != null ? v.ffmpeg : "–"}</td></tr>`)}</table></div>`}
    ${sub === "Logs" && html`<div><div class="row"><select value=${svc} onChange=${e => setSvc(e.target.value)}><option value="">all services</option>${["aio", "relay", "api", "ws", "sdk", "recorder", "motion"].map(x => html`<option>${x}</option>`)}</select>
      <input placeholder="filter" value=${q} onInput=${e => setQ(e.target.value)}/>
      <a href="/poc/logs/export"><button>Export logs (ZIP)</button></a>
      <a href="/poc/logs/export?debug=1"><button>Export debug (ZIP + configuration)</button></a></div>
      <pre class="log">${log}</pre>
      <div class="s">Having a problem (camera doesn't play, Home Assistant or Hik-Connect shows nothing)? Use <b>Export debug</b>: you get one ZIP with <code>logs.txt</code> and <code>config.txt</code> (camera models, codecs, settings, which apps talk to this device). Passwords, tokens and cookies are masked; IP addresses are kept - check before posting. Then <a href="https://github.com/elgatho/catvision/issues/new" target="_blank" rel="noopener">report an issue on GitHub</a> and attach the ZIP and a short description of what you did and what you expected.</div></div>`}
    ${sub === "Settings" && html`<${ServerSettings}/>`}
    ${sub === "Backup" && html`<${Backup}/>`}</div>`;
}

function Smtp() {
  const [f, setF] = useState(null), [msg, setMsg] = useState("");
  const X = (x, t) => { const m = new RegExp("<" + t + ">([^<]*)</" + t + ">").exec(x); return m ? m[1] : ""; };
  const unesc = v => v.replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&amp;/g, "&");
  const esc = v => String(v).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  useEffect(() => { api("/ISAPI/System/Network/mailing").then(x => {
    const to = [...x.matchAll(/<receiver>[\s\S]*?<\/receiver>/g)].map(m => unesc(X(m[0], "emailAddress"))).filter(Boolean);
    setF({name: unesc(X(x, "name")), addr: unesc(X(x.split("<smtp>")[0], "emailAddress")), host: unesc(X(x, "hostName")), port: X(x, "portNo") || "25",
      ssl: X(x, "enableSSL") === "true", auth: X(x, "enableAuthorization") === "true", user: unesc(X(x, "accountName")), password: "", to: to.join(", "),
      snap: X(x, "enabled") === "true", interval: X(x, "interval") || "2"});
  }, e => setMsg("Cannot read: " + e.message)); }, []);
  if (!f) return html`<div class="soon">${msg || "Loading…"}</div>`;
  const set = k => e => setF({...f, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value});
  const xml = () => `<?xml version="1.0" encoding="UTF-8"?><mailingList version="2.0" xmlns="http://www.hikvision.com/ver20/XMLSchema"><mailing><id>1</id><sender><name>${esc(f.name)}</name><emailAddress>${esc(f.addr)}</emailAddress><smtp><enableAuthorization>${f.auth}</enableAuthorization><enableSSL>${f.ssl}</enableSSL><hostName>${esc(f.host)}</hostName><portNo>${esc(f.port)}</portNo><accountName>${esc(f.user)}</accountName>${f.password ? "<password>" + esc(f.password) + "</password>" : ""}</smtp></sender><receiverList>${f.to.split(/[,;\s]+/).filter(Boolean).map((a, i) => `<receiver><id>${i + 1}</id><name>${esc(a)}</name><emailAddress>${esc(a)}</emailAddress></receiver>`).join("")}</receiverList><attachment><snapshot><enabled>${f.snap}</enabled><interval>${esc(f.interval)}</interval></snapshot></attachment></mailing></mailingList>`;
  const save = async () => { try { await api("/ISAPI/System/Network/mailing", {method: "PUT", headers: {"Content-Type": "application/xml"}, body: xml()}); setMsg("Saved."); } catch (e) { setMsg("Not saved: " + e.message); } };
  const test = async () => { setMsg("Sending test…"); try { await api("/ISAPI/System/Network/mailing/test", {method: "POST", headers: {"Content-Type": "application/xml"}, body: xml()}); setMsg("Test e-mail sent."); } catch (e) { setMsg("Test failed: " + e.message); } };
  return html`<div><h2>SMTP</h2><div class="card" style="max-width:520px">
    <label>Sender name<input value=${f.name} onInput=${set("name")}/></label>
    <label>Sender address<input value=${f.addr} onInput=${set("addr")}/></label>
    <label>SMTP server<input value=${f.host} onInput=${set("host")}/></label>
    <label>Port<input value=${f.port} onInput=${set("port")}/></label>
    <label><input type="checkbox" checked=${f.ssl} onChange=${set("ssl")}/> SSL/TLS</label>
    <label><input type="checkbox" checked=${f.auth} onChange=${set("auth")}/> Authentication</label>
    <label>User<input value=${f.user} onInput=${set("user")}/></label>
    <label>Password (leave empty to keep)<input type="password" value=${f.password} onInput=${set("password")} autocomplete="new-password"/></label>
    <label>Recipients (comma separated)<input value=${f.to} onInput=${set("to")}/></label>
    <label><input type="checkbox" checked=${f.snap} onChange=${set("snap")}/> Attach snapshot</label>
    <label>Snapshot interval (s)<input value=${f.interval} onInput=${set("interval")}/></label>
    <div class="row"><button onClick=${save}>Save</button><button onClick=${test}>Send test</button></div><div class="s">${msg}</div></div></div>`;
}

function Ssl() {
  const [i, setI] = useState(null), [msg, setMsg] = useState(""), [cert, setCert] = useState(""), [key, setKey] = useState("");
  const [red, setRed] = useState(false), [port, setPort] = useState("");
  const load = () => api("/poc/tls").then(x => { setI(x); setRed(!!x.redirect); setPort(String(x.port || "")); }, e => setMsg(e.message));
  useEffect(() => { load(); }, []);
  const file = (set) => e => { const r = new FileReader(); r.onload = () => set(String(r.result)); if (e.target.files[0]) r.readAsText(e.target.files[0]); };
  const post = async body => { try { const r = await api("/poc/tls", {method: "POST", body: JSON.stringify(body)}); setMsg(r.restarting ? "Saved. Restarting – reload in ~30 s (HTTPS port " + (body.port || (i && i.port)) + ")." : "Saved."); if (!r.restarting) load(); } catch (e) { setMsg("Not saved: " + e.message); } };
  if (!i) return html`<div class="soon">${msg || "Loading…"}</div>`;
  return html`<div><h2>SSL</h2><div class="grid">
    <div class="card"><div class="t">Current certificate</div><div class="s">Subject: ${i.subject}<br/>Issuer: ${i.issuer}<br/>Valid until: ${i.not_after}<br/>SAN: ${i.san}<br/>${i.selfsigned ? "Self-signed" : "CA-issued"}</div></div>
    <div class="card"><div class="t">Upload certificate</div>
      <label>Certificate (PEM, with chain)<input type="file" onChange=${file(setCert)}/></label>
      <label>Private key (PEM)<input type="file" onChange=${file(setKey)}/></label>
      <button disabled=${!cert || !key} onClick=${() => post({cert, key})}>Install and restart</button></div>
    <div class="card"><div class="t">HTTP → HTTPS</div>
      <label><input type="checkbox" checked=${red} onChange=${e => setRed(e.target.checked)}/> Redirect plain HTTP (UI and panel) to HTTPS</label>
      <label>Public HTTPS port<input value=${port} onInput=${e => setPort(e.target.value)}/></label>
      <div class="s">The port is used only for the redirect target. The container serves HTTPS on 8443 (mapped on the host in the stack file); 443 and 8443 are taken on this host, so default is 8444. ISAPI/SDK clients (HA, Hik-Connect) are not redirected.</div>
      <button onClick=${() => post({redirect: red, port: +port})}>Save</button></div></div><div class="s">${msg}</div></div>`;
}

function Mqtt() {
  const [f, setF] = useState(null), [msg, setMsg] = useState("");
  const load = () => api("/poc/mqtt").then(x => setF({...x, password: "", clear: false}), e => setMsg(e.message));
  useEffect(() => { load(); const t = setInterval(() => api("/poc/mqtt").then(x => setF(p => p && {...p, connected: x.connected, error: x.error}), () => {}), 5000); return () => clearInterval(t); }, []);
  if (!f) return html`<div class="soon">${msg || "Loading…"}</div>`;
  const set = k => e => setF({...f, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value});
  const body = () => JSON.stringify({host: f.host, port: +f.port || 1883, user: f.user, password: f.password, clear_password: f.clear});
  const save = async () => { try { await api("/poc/mqtt", {method: "POST", body: body()}); setMsg("Saved. Reconnecting…"); load(); } catch (e) { setMsg("Not saved: " + e.message); } };
  const test = async () => { setMsg("Connecting…"); try { const r = await api("/poc/mqtt/test", {method: "POST", body: body()}); setMsg(r.ok ? "Connection OK." : "Failed: " + r.error); } catch (e) { setMsg("Test failed: " + e.message); } };
  return html`<div><h2>MQTT (Home Assistant)</h2><div class="card" style="max-width:520px">
    <div class="s">Status: ${!f.host ? "disabled (no broker)" : f.connected ? "connected" : "disconnected" + (f.error ? " – " + f.error : "")}</div>
    <label>Broker host (empty = disabled)<input value=${f.host} onInput=${set("host")}/></label>
    <label>Port<input value=${f.port} onInput=${set("port")}/></label>
    <label>User<input value=${f.user} onInput=${set("user")} autocomplete="off"/></label>
    <label>Password ${f.password_set ? "(set; leave empty to keep)" : ""}<input type="password" value=${f.password} onInput=${set("password")} autocomplete="new-password"/></label>
    ${f.password_set && html`<label><input type="checkbox" checked=${f.clear} onChange=${set("clear")}/> Remove saved password</label>`}
    <div class="row"><button onClick=${save}>Save</button><button onClick=${test}>Test connection</button></div><div class="s">${msg}</div>
    <div class="s">Topic prefix is fixed: catvision/… (entities via MQTT Discovery, commands catvision/&lt;cam&gt;/cmd/&lt;action&gt;).</div></div></div>`;
}

function Ntp() {
  const [f, setF] = useState(null), [msg, setMsg] = useState("");
  const load = () => api("/poc/ntp").then(setF, e => setMsg(e.message));
  useEffect(() => { load(); const t = setInterval(load, 5000); return () => clearInterval(t); }, []);
  if (!f) return html`<div class="soon">${msg || "Loading…"}</div>`;
  const post = async (url, b, m) => { try { setF(await api(url, {method: "POST", body: JSON.stringify(b)})); setMsg(m); } catch (e) { setMsg("Failed: " + e.message); } };
  const set = k => e => setF({...f, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value});
  const save = apply => post("/poc/ntp", {enabled: f.enabled, auto_cams: f.auto_cams, address: f.address, tz: f.tz, tz_cams: f.tz_cams, apply}, apply ? "Saved. Applying to cameras…" : "Saved.");
  return html`<div><h2>NTP time server</h2><div class="card" style="max-width:560px">
    <div class="s">Server: ${!f.enabled ? "disabled" : f.running ? "listening on UDP " + f.port + " (" + f.served + " requests served)" : "not running – " + f.error}</div>
    <label><input type="checkbox" checked=${f.enabled} onChange=${set("enabled")}/> NVR is an NTP server for cameras</label>
    <label><input type="checkbox" checked=${f.auto_cams} onChange=${set("auto_cams")}/> Set the NVR as NTP server in cameras automatically (on adding a camera)</label>
    <label>NVR address given to cameras (empty = detected automatically)<input value=${f.address} onInput=${set("address")}/></label>
    <label>Time zone<select value=${f.tz} onChange=${set("tz")}>${f.zones.map(z => html`<option value=${z}>${z}</option>`)}</select></label>
    <label><input type="checkbox" checked=${f.tz_cams} onChange=${set("tz_cams")}/> Set this time zone in cameras (on adding a camera and on "apply to all")</label>
    <div class="row"><button onClick=${() => save(false)}>Save</button><button onClick=${() => save(true)}>Save and apply to all cameras</button></div><div class="s">${msg}</div>
    ${f.cams.length > 0 && html`<table><thead><tr><th>Camera</th><th>Result</th><th>Time</th></tr></thead><tbody>${f.cams.map(c => html`<tr><td>${c.name || c.id}</td><td>${c.ok ? "OK" : "Error"} – ${c.msg}</td><td>${hhmm(c.ts)}</td></tr>`)}</tbody></table>`}
    <div class="s">Camera time mode is switched to NTP and the NVR is set as server 1. Time is taken from the NVR host clock (container).</div></div></div>`;
}

const sysSubs = adm => [["Overview", "Overview"], ["Services", "Services"]].concat(adm ? [["Storage", "Storage management"], ["Holidays", "Holidays"], ["SMTP", "SMTP"], ["MQTT", "MQTT"], ["NTP", "NTP"], ["SSL", "SSL"], ["Users", "Users"]] : []);
function Dashboard({me, onRelogin, sub}) {
  const subs = sysSubs(me && me.level === "Administrator");
  const cur = subs.some(x => x[0] === sub) || sub === "Cameras" || (sub === "Schedule" && me && me.level === "Administrator") ? sub : "Overview";
  return html`<div><h1>${cur === "Cameras" ? "Camera management" : cur === "Schedule" ? "Recording schedule" : (subs.find(x => x[0] === cur) || subs[0])[1]}</h1>
    <${Boundary} key=${cur}>${cur === "Overview" ? html`<${Overview} me=${me}/>` : cur === "Services" ? html`<${Services} me=${me}/>` : cur === "Cameras" ? html`<${CamList} me=${me}/>`
      : cur === "Storage" ? html`<${StorageMgmt}/>` : cur === "Schedule" ? html`<${RecSchedule}/>` : cur === "Holidays" ? html`<${Holidays}/>`
      : cur === "SMTP" ? html`<${Smtp}/>` : cur === "MQTT" ? html`<${Mqtt}/>` : cur === "NTP" ? html`<${Ntp}/>` : cur === "SSL" ? html`<${Ssl}/>` : html`<${Users} me=${me} onRelogin=${onRelogin}/>`}</${Boundary}></div>`;
}


const gbs = x => (x / 1073741824).toFixed(1) + " GB";
function StorageMgmt() {
  const [S, setS] = useState(null), [msg, setMsg] = useState(""), [cams, setCams] = useState([]);
  const [dd, setDd] = useState({}), [cc, setCc] = useState({});
  const load = () => Promise.all([api("/poc/storage"), api("/poc/status")]).then(([st, sx]) => {
    setS(st); setCams(sx.cams || []);
    const d = {}; st.disks.forEach(x => { const q = x.settings || {}; d[x.name] = {property: q.property || "RW", loop: !!q.loop, keep_days: q.keep_days || 0, quota_gb: q.quota_gb || 0, min_free_gb: q.min_free_gb || 0}; }); setDd(d);
    const c = {}; (sx.cams || []).forEach(k => { const q = (st.cams || {})[k.id] || {}; c[k.id] = {disk: q.disk || "auto", keep: q.keep_days || "", cont: q.cont_hours || ""}; }); setCc(c);
  }, e => setMsg("Cannot read: " + e.message));
  useEffect(() => { load(); const t = setInterval(() => api("/poc/storage").then(setS, () => {}), 10000); return () => clearInterval(t); }, []);
  const put = o => api("/poc/storage", {method: "PUT", headers: {"Content-Type": "application/json"}, body: JSON.stringify(o)});
  const save = async () => {
    try {
      for (const [n, v] of Object.entries(dd)) await put({disk: n, settings: {property: v.property, loop: v.loop, keep_days: +v.keep_days || 0, quota_gb: +v.quota_gb || 0, min_free_gb: +v.min_free_gb || 0}});
      for (const [id, v] of Object.entries(cc)) await put({cam: +id, disk: v.disk, keep_days: v.keep === "" ? null : +v.keep, cont_hours: v.cont === "" ? null : +v.cont});
      setMsg("Saved."); load();
    } catch (e) { setMsg("Save failed: " + e.message); }
  };
  const fmt = async d => {
    if (!confirm("Format disk " + d.name + "? All recordings on it will be deleted.")) return;
    try { await api("/ISAPI/ContentMgmt/Storage/hdd/" + d.id + "/format", {method: "PUT"}); setMsg("Formatting started."); setTimeout(load, 3000); } catch (e) { setMsg("Format failed: " + e.message); }
  };
  const adopt = async d => {
    if (!confirm("Adopt disk " + d.name + " as the expected recording disk?")) return;
    try { await api("/poc/storage/adopt?disk=" + encodeURIComponent(d.name), {method: "POST", body: ""}); setMsg("Adopted."); load(); } catch (e) { setMsg("Adopt failed: " + e.message); }
  };
  if (!S) return html`<div class="s">${msg || "Loading…"}</div>`;
  const sd = (n, k, v) => setDd(o => ({...o, [n]: {...o[n], [k]: v}}));
  return html`<div>
    <h2>Storage management</h2>
    <div class="s">Each disk is a folder mounted in the container under /disks/&lt;name&gt;. A camera records to its assigned disk, or to the first free RW disk when set to Auto.</div>
    <table class="tbl"><thead><tr><th>#</th><th>Name</th><th>Capacity</th><th>Free</th><th>Recordings</th><th>Property</th><th>Overwrite</th><th>Retention [days]</th><th>Quota [GB]</th><th>Min free [GB]</th><th>Status</th><th></th></tr></thead><tbody>
      ${S.disks.length === 0 && html`<tr><td colspan="12">No disks found</td></tr>`}
      ${S.disks.map(d => { const v = dd[d.name]; if (!v) return null; const used = d.total ? Math.round((d.total - d.free) * 100 / d.total) : 0;
        return html`<tr key=${d.name}><td>${d.id}</td><td title=${d.path}>${d.name}</td><td>${gbs(d.total)}</td><td>${gbs(d.free)} <span class="bar"><i style=${"width:" + used + "%"}></i></span></td><td>${gbs(d.recordings)}</td>
          <td><select value=${v.property} onChange=${e => sd(d.name, "property", e.target.value)}><option>RW</option><option>RO</option></select></td>
          <td><input type="checkbox" checked=${v.loop} onChange=${e => sd(d.name, "loop", e.target.checked)}/></td>
          <td><input class="num" type="number" min="0" step="0.5" value=${v.keep_days} onInput=${e => sd(d.name, "keep_days", e.target.value)}/></td>
          <td><input class="num" type="number" min="0" value=${v.quota_gb} onInput=${e => sd(d.name, "quota_gb", e.target.value)}/></td>
          <td><input class="num" type="number" min="0" step="0.5" value=${v.min_free_gb} onInput=${e => sd(d.name, "min_free_gb", e.target.value)}/></td>
          <td>${d.formatting ? html`<span class="pill warn">Formatting</span>` : d.state && d.state !== "ok" ? html`<span class="pill bad" title=${d.reason || ""}>${d.state}</span>` : d.full ? html`<span class="pill warn">Full</span>` : html`<span class="pill ok">OK</span>`}</td>
          <td>${d.state && d.state !== "ok" && html`<button onClick=${() => adopt(d)}>Adopt</button> `}<button onClick=${() => fmt(d)}>Format</button></td></tr>`; })}
    </tbody></table>
    <div class="s">Overwrite: when the disk is full the oldest recordings are deleted so recording continues; without it recording on that disk stops. Per camera, "Continuous retention" keeps full continuous recordings only for that many hours (e.g. 24), after which only segments containing events remain until the camera/disk retention expires. Retention 0 = no limit by age; quota 0 = no limit by size; Min free = space kept free on the disk.</div>
    <h2>Cameras</h2>
    <table class="tbl"><thead><tr><th>Camera</th><th>Disk</th><th>Retention [days] (empty = disk default)</th><th>Continuous retention [h] (empty/0 = off)</th></tr></thead><tbody>
      ${cams.map(k => cc[k.id] && html`<tr key=${k.id}><td>${k.id} – ${k.name || "Camera " + k.id}</td>
        <td><select value=${cc[k.id].disk} onChange=${e => setCc(o => ({...o, [k.id]: {...o[k.id], disk: e.target.value}}))}><option value="auto">Auto</option>${S.disks.map(d => html`<option value=${d.name}>${d.name}</option>`)}</select></td>
        <td><input class="num" type="number" min="0" step="0.5" value=${cc[k.id].keep} onInput=${e => setCc(o => ({...o, [k.id]: {...o[k.id], keep: e.target.value}}))}/></td>
        <td><input class="num" type="number" min="0" step="1" value=${cc[k.id].cont} onInput=${e => setCc(o => ({...o, [k.id]: {...o[k.id], cont: e.target.value}}))}/></td></tr>`)}
    </tbody></table>
    <div class="row"><button class="p" onClick=${save}>Save</button> <span class="s">${msg}</span></div></div>`;
}

const REC_MODES = [["CMR", "Continuous"], ["MOTION", "Motion"], ["ALARM", "Alarm"], ["EDR", "Motion | Alarm"], ["ALARMANDMOTION", "Motion & Alarm"], ["AllEvent", "Event"]];
const WEEK = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const secOf = t => { const [h, m] = t.split(":").map(Number); return h * 60 + m; };
const schBar = rs => html`<div class="sbar">${rs.map(([a, b, m]) => { const x = secOf(a), y = secOf(b); return /^([01]\d|2[0-4]):[0-5]\d$/.test(a) && /^([01]\d|2[0-4]):[0-5]\d$/.test(b) && y > x ? html`<i class=${m === "CMR" ? "sc" : "se"} style=${"left:" + x / 14.4 + "%;width:" + (y - x) / 14.4 + "%"} title=${a + "–" + b}></i>` : null; })}</div>`;
function RecSchedule() {
  const [cams, setCams] = useState([]), [cid, setCid] = useState(null), [sub, setSub] = useState("01");
  useEffect(() => { api("/poc/status").then(s => { const l = (s.cams || []).filter(c => c.enabled); setCams(l); if (l.length) setCid(l[0].id); }, () => {}); }, []);
  const tid = cid + "" + sub;
  const [xml, save, msg, setMsg] = useXml(cid ? "/ISAPI/ContentMgmt/record/tracks/" + tid : "/poc/me");
  const [st, setSt] = useState(null);
  useEffect(() => {
    if (!xml || !cid) { setSt(null); return; }
    const d = parseX(xml), days = Array.from({length: 7}, () => []);
    const hol = tagsOf(d, "HolidaySchedule")[0];
    for (const a of tagsOf(d, "ScheduleAction")) {
      if (hol && hol.contains(a)) continue;
      const di = WEEK.indexOf(txt(a, "DayOfWeek")); if (di < 0) continue;
      const t0 = tagsOf(a, "TimeOfDay");
      days[di].push([t0[0].textContent.slice(0, 5), t0[1].textContent.slice(0, 5), txt(a, "ActionRecordingMode") || "CMR"]);
    }
    const hr = hol ? tagsOf(hol, "ScheduleAction").map(a => { const t0 = tagsOf(a, "TimeOfDay"); return [t0[0].textContent.slice(0, 5), t0[1].textContent.slice(0, 5), txt(a, "ActionRecordingMode") || "CMR"]; }) : [];
    setSt({hol: hr, enable: txt(d, "Enable") !== "false", pre: txt(d, "PreRecordTimeSeconds") || "5", post: txt(d, "PostRecordTimeSeconds") || "5", audio: txt(d, "SaveAudio") !== "false", days});
  }, [xml, cid]);
  const build = (x, v) => {
    const d = parseX(x), ns = d.documentElement.namespaceURI, mk = (n, val) => { const e = d.createElementNS(ns, n); if (val != null) e.textContent = val; return e; };
    const setT = (n, val) => { const e = tagsOf(d, n)[0]; if (e) e.textContent = val; };
    setT("Enable", v.enable); setT("PreRecordTimeSeconds", v.pre); setT("PostRecordTimeSeconds", v.post); setT("SaveAudio", v.audio);
    const hol = tagsOf(d, "HolidaySchedule")[0], acts = tagsOf(d, "ScheduleAction").filter(a => !(hol && hol.contains(a)));
    const par = acts.length ? acts[0].parentNode : tagsOf(d, "ScheduleBlock")[0];
    acts.forEach(a => a.parentNode.removeChild(a));
    const hs = Array.from(par.children).find(c => c.localName === "HolidaySchedule") || null;
    const mkA = (n, day, a, b, m) => {
      const A = mk("ScheduleAction"), t = (name, tm) => { const e = mk(name); e.appendChild(mk("DayOfWeek", day)); e.appendChild(mk("TimeOfDay", tm + ":00")); return e; };
      A.appendChild(mk("id", n)); A.appendChild(t("ScheduleActionStartTime", a)); A.appendChild(t("ScheduleActionEndTime", b));
      A.appendChild(mk("ScheduleDSTEnable", "false")); A.appendChild(mk("Description", "nothing"));
      const ac = mk("Actions"); ac.appendChild(mk("Record", "true")); ac.appendChild(mk("Log", "false")); ac.appendChild(mk("SaveImg", "false")); ac.appendChild(mk("ActionRecordingMode", m)); A.appendChild(ac);
      return A;
    };
    let H = hol;
    if (H) tagsOf(H, "ScheduleAction").forEach(a => a.parentNode.removeChild(a));
    if (v.hol.length) {
      if (!H) { H = mk("HolidaySchedule"); par.appendChild(H); }
      v.hol.forEach(([a, b, m], k) => H.appendChild(mkA(k + 1, "Monday", a, b, m)));
    }
    let n = 1;
    v.days.forEach((r, i) => r.forEach(([a, b, m]) => par.insertBefore(mkA(n++, WEEK[i], a, b, m), hs)));
    return serX(d);
  };
  const doSave = async (all) => {
    const re = /^([01]\d|2[0-4]):[0-5]\d$/;
    for (const r of st.days.concat([st.hol])) for (const [a, b] of r) if (!re.test(a) || !re.test(b) || secOf(a) >= secOf(b)) { setMsg("Use HH:MM, start before end (24:00 = end of day)."); return; }
    if (!all) return save(build(xml, st));
    try {
      let k = 0;
      for (const c of cams) {
        const t = c.id + "" + sub, x = await api("/ISAPI/ContentMgmt/record/tracks/" + t);
        await api("/ISAPI/ContentMgmt/record/tracks/" + t, {method: "PUT", headers: XH, body: build(x, st)}); k++;
      }
      setMsg("Saved for " + k + " cameras.");
    } catch (e) { setMsg("Not saved: " + e.message); }
  };
  const upd = (di, ri, k, v) => setSt(o => ({...o, days: o.days.map((r, i) => i !== di ? r : r.map((x, j) => j !== ri ? x : x.map((y, q) => q === k ? v : y)))}));
  return html`<div><h2>Recording schedule</h2>
    <div class="s">Record schedule: when and how each camera is recorded. Event modes record only around detections (with pre/post-record time).</div>
    <div class="row"><label>Camera <select value=${cid || ""} onChange=${e => setCid(+e.target.value)}>${cams.map(c => html`<option value=${c.id}>${c.id} – ${c.name || "Camera " + c.id}</option>`)}</select></label>
      <label>Stream <select value=${sub} onChange=${e => setSub(e.target.value)}><option value="01">Main</option><option value="02">Sub</option></select></label></div>
    ${!st ? html`<div class="s">${msg || "Loading…"}</div>` : html`<div>
      <div class="row"><label class="chk"><input type="checkbox" checked=${st.enable} onChange=${e => setSt({...st, enable: e.target.checked})}/> Enable recording of this stream</label>
        <label>Pre-record <select value=${st.pre} onChange=${e => setSt({...st, pre: e.target.value})}>${["0", "5", "10", "15", "20", "25", "30"].map(v => html`<option>${v}</option>`)}</select> s</label>
        <label>Post-record <select value=${st.post} onChange=${e => setSt({...st, post: e.target.value})}>${["5", "10", "30", "60", "120", "300", "600"].map(v => html`<option>${v}</option>`)}</select> s</label>
        <label class="chk"><input type="checkbox" checked=${st.audio} onChange=${e => setSt({...st, audio: e.target.checked})}/> Record audio</label></div>
      <div class="schd"><div class="sh"></div><div class="sbar sax">${[0, 3, 6, 9, 12, 15, 18, 21, 24].map(h => html`<span style=${"left:" + h / 24 * 100 + "%"}>${h}</span>`)}</div></div>
      ${WEEK.map((n, di) => html`<div class="schd"><b>${DAYS[di]}</b>${schBar(st.days[di])}<div class="sr">
        ${st.days[di].map(([a, b, m], ri) => html`<span class="rng"><input value=${a} size="5" onInput=${e => upd(di, ri, 0, e.target.value)}/> – <input value=${b} size="5" onInput=${e => upd(di, ri, 1, e.target.value)}/>
          <select value=${m} onChange=${e => upd(di, ri, 2, e.target.value)}>${REC_MODES.map(([k, l]) => html`<option value=${k}>${l}</option>`)}</select>
          <a class="x" onClick=${() => setSt(o => ({...o, days: o.days.map((r, i) => i === di ? r.filter((_, j) => j !== ri) : r)}))}>✕</a></span>`)}
        ${st.days[di].length < 8 && html`<a class="x" onClick=${() => setSt(o => ({...o, days: o.days.map((r, i) => i === di ? r.concat([["00:00", "24:00", "CMR"]]) : r)}))}>+ range</a>`}</div></div>`)}
      <div class="schd"><b>Holiday</b>${schBar(st.hol)}<div class="sr">
        ${st.hol.map(([a, b, m], ri) => html`<span class="rng"><input value=${a} size="5" onInput=${e => setSt(o => ({...o, hol: o.hol.map((x, j) => j === ri ? [e.target.value, x[1], x[2]] : x)}))}/> – <input value=${b} size="5" onInput=${e => setSt(o => ({...o, hol: o.hol.map((x, j) => j === ri ? [x[0], e.target.value, x[2]] : x)}))}/>
          <select value=${m} onChange=${e => setSt(o => ({...o, hol: o.hol.map((x, j) => j === ri ? [x[0], x[1], e.target.value] : x)}))}>${REC_MODES.map(([k, l]) => html`<option value=${k}>${l}</option>`)}</select>
          <a class="x" onClick=${() => setSt(o => ({...o, hol: o.hol.filter((_, j) => j !== ri)}))}>✕</a></span>`)}
        ${st.hol.length < 8 && html`<a class="x" onClick=${() => setSt(o => ({...o, hol: o.hol.concat([["00:00", "24:00", "CMR"]])}))}>+ range</a>`}
        ${!st.hol.length && html`<span class="s">no ranges = holidays recorded like a normal day (see Holidays)</span>`}</div></div>
      <div class="s sleg"><i class="sc"></i> Continuous <i class="se"></i> Event modes (motion/alarm) – white = not recorded</div>
      <div class="row"><button onClick=${() => setSt({...st, days: st.days.map(() => [["00:00", "24:00", "CMR"]])})}>Continuous, all week</button>
        <button class="p" onClick=${() => doSave(false)}>Save</button> <button onClick=${() => confirm("Apply this schedule to the " + (sub === "01" ? "main" : "sub") + " stream of ALL active cameras?") && doSave(true)}>Save and copy to all cameras</button> <span class="s">${msg}</span></div></div>`}</div>`;
}

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const monNum = v => { v = String(v || "").trim().toLowerCase(); if (/^\d+$/.test(v)) return +v; const i = MONTHS.findIndex(m => m.toLowerCase().startsWith(v.slice(0, 3))); return i + 1 || 1; };
const escX = t => String(t).replace(/[<>&"]/g, c => ({"<": "&lt;", ">": "&gt;", "&": "&amp;", '"': "&quot;"}[c]));
function Holidays() {
  const url = "/ISAPI/System/Holidays";
  const [xml, save, msg, setMsg] = useXml(url);
  const [list, setList] = useState(null);
  useEffect(() => {
    if (xml == null) return;
    setList(tagsOf(parseX(xml), "holiday").map(h => {
      const mode = txt(h, "holidayMode") || "date", o = {on: txt(h, "enabled") === "true", name: txt(h, "holidayName"), mode, raw: null};
      if (mode === "date") { o.a = txt(h, "startDate").slice(0, 10); o.b = txt(h, "endDate").slice(0, 10); }
      else if (mode === "month") { const s0 = tagsOf(h, "startMonth")[0], e0 = tagsOf(h, "endMonth")[0]; o.am = monNum(txt(s0, "monthOfYear")); o.ad = +txt(s0, "dayOfMonth") || 1; o.bm = monNum(txt(e0, "monthOfYear")); o.bd = +txt(e0, "dayOfMonth") || 1; }
      else o.raw = serX(h).replace(/ xmlns="[^"]*"/g, "");
      return o;
    }));
  }, [xml]);
  const upd = (i, k, v) => setList(l => l.map((x, j) => j === i ? {...x, [k]: v} : x));
  const doSave = () => {
    for (const h of list) {
      if (h.mode === "date" && !(/^\d{4}-\d\d-\d\d$/.test(h.a) && /^\d{4}-\d\d-\d\d$/.test(h.b) && h.a <= h.b)) { setMsg("Fill both dates (start not after end)."); return; }
      if (h.mode === "month" && ((h.am * 100 + h.ad) > (h.bm * 100 + h.bd) || h.ad < 1 || h.ad > 31 || h.bd < 1 || h.bd > 31)) { setMsg("Check the month/day range (start not after end)."); return; }
    }
    const items = list.map((h, i) => {
      if (h.raw) return h.raw.replace(/<id>[^<]*<\/id>/, "<id>" + (i + 1) + "</id>");
      const head = "<holiday><id>" + (i + 1) + "</id><enabled>" + h.on + "</enabled><holidayName>" + escX(h.name) + "</holidayName><holidayMode>" + h.mode + "</holidayMode>";
      return head + (h.mode === "date" ? "<holidayDate><startDate>" + h.a + "</startDate><endDate>" + h.b + "</endDate></holidayDate>"
        : "<holidayMonth><startMonth><monthOfYear>" + h.am + "</monthOfYear><dayOfMonth>" + h.ad + "</dayOfMonth></startMonth><endMonth><monthOfYear>" + h.bm + "</monthOfYear><dayOfMonth>" + h.bd + "</dayOfMonth></endMonth></holidayMonth>") + "</holiday>";
    });
    save('<?xml version="1.0" encoding="UTF-8"?><HolidayList xmlns="http://www.hikvision.com/ver20/XMLSchema" version="2.0">' + items.join("") + "</HolidayList>");
  };
  if (!list) return html`<div class="s">${msg || "Loading…"}</div>`;
  const mSel = (v, f) => html`<select value=${v} onChange=${e => f(+e.target.value)}>${MONTHS.map((m, i) => html`<option value=${i + 1}>${m}</option>`)}</select>`;
  return html`<div><h2>Holidays</h2>
    <div class="s">On a holiday the recording uses the Holiday row of the camera's schedule (Recording schedule) instead of the weekday. A holiday with an empty Holiday row is recorded like a normal day.</div>
    <table class="tbl"><thead><tr><th>On</th><th>Name</th><th>Type</th><th>Start</th><th>End</th><th></th></tr></thead><tbody>
      ${list.length === 0 && html`<tr><td colspan="6">No holidays defined.</td></tr>`}
      ${list.map((h, i) => html`<tr key=${i}><td><input type="checkbox" checked=${h.on} onChange=${e => upd(i, "on", e.target.checked)}/></td>
        <td>${h.raw ? h.name : html`<input value=${h.name} maxlength="32" onInput=${e => upd(i, "name", e.target.value)}/>`}</td>
        <td>${h.mode === "date" ? "By date" : h.mode === "month" ? "By month" : "By week"}</td>
        ${h.mode === "date" ? html`<td><input type="date" value=${h.a} onInput=${e => upd(i, "a", e.target.value)}/></td><td><input type="date" value=${h.b} onInput=${e => upd(i, "b", e.target.value)}/></td>`
          : h.mode === "month" ? html`<td>${mSel(h.am, v => upd(i, "am", v))} <input class="num" type="number" min="1" max="31" value=${h.ad} onInput=${e => upd(i, "ad", +e.target.value)}/></td><td>${mSel(h.bm, v => upd(i, "bm", v))} <input class="num" type="number" min="1" max="31" value=${h.bd} onInput=${e => upd(i, "bd", +e.target.value)}/></td>`
          : html`<td colspan="2" class="s">Week-based entry – kept unchanged (not editable)</td>`}
        <td><a class="x" onClick=${() => setList(l => l.filter((_, j) => j !== i))}>✕</a></td></tr>`)}
    </tbody></table>
    <div class="row">${list.length < 32 && html`<button onClick=${() => { const t = new Date().toISOString().slice(0, 10); setList(l => l.concat([{on: true, name: "Holiday " + (l.length + 1), mode: "date", a: t, b: t, raw: null}])); }}>+ Add by date</button>
      <button onClick=${() => setList(l => l.concat([{on: true, name: "Holiday " + (l.length + 1), mode: "month", am: 1, ad: 1, bm: 1, bd: 1, raw: null}]))}>+ Add by month</button>`}
      <button class="p" onClick=${doSave}>Save</button> <span class="s">${msg}</span></div></div>`;
}

function Users({me, onRelogin}) {
  const [list, setList] = useState([]);
  const [msg, setMsg] = useState("");
  const [pw, setPw] = useState(""), [vn, setVn] = useState("viewer"), [vp, setVp] = useState("");
  const load = () => api("/poc/users").then(r => setList(Array.isArray(r) ? r : (r && r.users) || []), () => {});
  useEffect(() => { load(); }, []);
  const put = async (name, password) => {
    try { await api("/poc/users/" + encodeURIComponent(name), {method: "PUT", body: JSON.stringify({password})}); setMsg("Saved."); load(); return true; }
    catch (x) { setMsg("Not saved (password: 8–64 printable ASCII characters)."); return false; }
  };
  const viewer = list.find(u => u.level === "Viewer");
  return html`<div>
    <h2>Users</h2>
    <div class="grid">
      <div class="card"><div class="t">Administrator: ${me.user}</div>
        <label>New password<input type="password" value=${pw} onInput=${e => setPw(e.target.value)} autocomplete="new-password"/></label>
        <button onClick=${async () => { if (await put(me.user, pw)) { setPw(""); onRelogin(); } }}>Change password</button>
        <div class="s">Also change it in Home Assistant (hikvision_next) and Hik-Connect.</div></div>
      <div class="card"><div class="t">Viewer (live and playback only)${viewer ? ": " + viewer.name : ""}</div>
        <label>User name<input value=${vn} onInput=${e => setVn(e.target.value)}/></label>
        <label>Password<input type="password" value=${vp} onInput=${e => setVp(e.target.value)} autocomplete="new-password"/></label>
        <button onClick=${async () => { if (await put(vn, vp)) setVp(""); }}>${viewer ? "Replace viewer" : "Create viewer"}</button>
        ${viewer && html` <button onClick=${async () => { await api("/poc/users/" + encodeURIComponent(viewer.name), {method: "DELETE"}); setMsg("Viewer removed."); load(); }}>Remove</button>`}</div>
    </div>
    ${msg && html`<div class="s">${msg}</div>`}
  </div>`;
}

function AddIsapi() {
  const [f, setF] = useState({host: "", port: "80", rtsp_port: "554", user: "admin", pass: "", name: ""});
  const [r, setR] = useState(null), [msg, setMsg] = useState(""), [busy, setBusy] = useState(false);
  const set = k => e => { setF({...f, [k]: e.target.value}); setR(null); };
  const go = async path => {
    setBusy(true); setMsg("");
    try { const x = await api(path, {method: "POST", body: JSON.stringify(f)}); setR(x); setMsg(path.endsWith("/add") ? "Camera added as channel " + x.id + "." : ""); }
    catch (e) { setR(null); setMsg("Failed: " + (e.message || e)); }
    setBusy(false);
  };
  return html`<div>
    <div class="card">
      <label>IP address<input value=${f.host} onInput=${set("host")}/></label>
      <label>HTTP (ISAPI) port<input value=${f.port} onInput=${set("port")}/></label>
      <label>RTSP port<input value=${f.rtsp_port} onInput=${set("rtsp_port")}/></label>
      <label>User<input value=${f.user} onInput=${set("user")} autocomplete="off"/></label>
      <label>Password<input type="password" value=${f.pass} onInput=${set("pass")} autocomplete="new-password"/></label>
      <label>Name (optional)<input value=${f.name} onInput=${set("name")}/></label>
      <button disabled=${busy || !f.host} onClick=${() => go("/poc/isapi/probe")}>Detect</button>
      ${r && html` <button disabled=${busy} onClick=${() => go("/poc/isapi/add")}>Add camera</button>`}
      ${r && html`<div class="s">${r.info.model} (S/N ${r.info.serial}, fw ${r.info.firmware})</div>`}
      ${msg && html`<div class="s">${msg}</div>`}
    </div>
  </div>`;
}

function EditCamera({id, onDone}) {
  const [f, setF] = useState(null), [msg, setMsg] = useState(""), [busy, setBusy] = useState(false), [hasPw, setHasPw] = useState(false);
  useEffect(() => { api("/poc/camera/" + id).then(x => { setHasPw(x.has_password); setF({name: x.name || "", ip: x.ip || "", port: String(x.port || 554), user: x.user || "", password: "", rtsp_main: x.rtsp_main || "", rtsp_sub: x.rtsp_sub || "", proto: x.proto || ""}); }).catch(e => setMsg("Failed: " + (e.message || e))); }, [id]);
  if (!f) return html`<div class="soon">${msg || "Loading…"}</div>`;
  const set = k => e => setF({...f, [k]: e.target.value});
  const save = async () => { setBusy(true); setMsg(""); try { await api("/poc/camera/" + id + "/edit", {method: "POST", body: JSON.stringify(f)}); onDone(); } catch (e) { setMsg("Failed: " + (e.message || e)); setBusy(false); } };
  const del = async () => {
    if (!confirm("Delete camera \"" + f.name + "\"?\n\nAll its recordings, snapshots and events will be permanently removed. This cannot be undone.")) return;
    setBusy(true); setMsg("");
    try { await api("/poc/camera/" + id, {method: "DELETE"}); onDone(); } catch (e) { setMsg("Failed: " + (e.message || e)); setBusy(false); }
  };
  const custom = (f.proto || "").startsWith("CUSTOM:") || f.rtsp_main || f.rtsp_sub;
  return html`<div>
    <h2>Edit camera #${id}</h2>
    <div class="card">
      <label>Name<input value=${f.name} onInput=${set("name")}/></label>
      <label>IP address<input value=${f.ip} onInput=${set("ip")}/></label>
      <label>Port<input value=${f.port} onInput=${set("port")}/></label>
      <label>User<input value=${f.user} onInput=${set("user")}/></label>
      <label>Password<input type="password" placeholder=${hasPw ? "unchanged" : ""} value=${f.password} onInput=${set("password")}/></label>
      ${custom && html`<label>RTSP main stream<input value=${f.rtsp_main} onInput=${set("rtsp_main")}/></label><label>RTSP sub stream<input value=${f.rtsp_sub} onInput=${set("rtsp_sub")}/></label>`}
      <div style="margin-top:10px;display:flex;gap:8px;align-items:center">
        <button disabled=${busy} onClick=${save}>Save</button>
        <span style="flex:1"></span>
        <button class="danger" disabled=${busy} onClick=${del}>Delete camera…</button>
      </div>
      ${msg && html`<div class="s" style="color:#d33;margin-top:6px">${msg}</div>`}
    </div>
  </div>`;
}

function AddSadp() {
  const [timeout, setTimeoutVal] = useState("5");
  const [devs, setDevs] = useState([]), [msg, setMsg] = useState(""), [busy, setBusy] = useState(false);
  const [sel, setSel] = useState(null), [mode, setMode] = useState("add");
  const [f, setF] = useState({name: "", user: "admin", pass: "", rtsp_port: "554", ip: "", mask: "255.255.255.0", gateway: "", port: "8000", dhcp: false});
  const scan = async () => {
    setBusy(true); setMsg("Scanning local network via SADP (UDP 37020)…"); setSel(null);
    try {
      const x = await api("/poc/sadp/scan", {method: "POST", body: JSON.stringify({timeout: +timeout || 5})});
      setDevs(x.devices || []);
      setMsg((x.devices || []).length ? "Found " + x.devices.length + " device(s)." : "No devices found (check multicast/VLAN).");
    } catch (e) { setMsg("Scan failed: " + (e.message || e)); }
    setBusy(false);
  };
  const open = (d, m) => {
    setSel(d); setMode(m); setMsg("");
    setF({name: d.device_description || d.name || d.ip || "", user: "admin", pass: "", rtsp_port: "554",
      ip: d.ip || "", mask: d.subnet || "255.255.255.0", gateway: d.gateway || "", port: String(d.command_port || 8000), dhcp: !!d.dhcp});
  };
  const set = k => e => setF({...f, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value});
  const add = async () => {
    setBusy(true); setMsg("");
    try {
      const x = await api("/poc/sadp/add", {method: "POST", body: JSON.stringify({ip: sel.ip, rtsp_port: +f.rtsp_port || 554, user: f.user, pass: f.pass, name: f.name})});
      setMsg("Camera added as channel " + x.id + "."); setSel(null); scan();
    } catch (e) { setMsg("Add failed: " + (e.message || e)); }
    setBusy(false);
  };
  const runCmd = async cmd => {
    if (cmd === "reboot" && !confirm("Reboot device " + sel.ip + " (" + sel.mac + ")?")) return;
    setBusy(true); setMsg("");
    try {
      const x = await api("/poc/sadp/cmd", {method: "POST", body: JSON.stringify({cmd, mac: sel.mac, target_ip: sel.ip, password: f.pass, new_ip: f.ip, new_mask: f.mask, new_gateway: f.gateway, new_port: +f.port || 8000, dhcp: f.dhcp})});
      setMsg(x.message || "OK");
    } catch (e) { setMsg("Command failed: " + (e.message || e)); }
    setBusy(false);
  };
  return html`<div>
    <div class="card">
      <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
        <label style="margin:0">Timeout (s) <input style="width:60px" value=${timeout} onInput=${e => setTimeoutVal(e.target.value)}/></label>
        <button disabled=${busy} onClick=${scan}>${busy ? "Scanning…" : "Scan network (SADP)"}</button>
      </div>
      ${devs.length > 0 && html`<table style="margin-top:10px">
        <thead><tr><th>IP</th><th>MAC</th><th>Model</th><th>Serial</th><th>Status</th><th>Ports</th><th></th></tr></thead>
        <tbody>${devs.map(d => html`<tr>
          <td>${d.ip}</td><td><code>${d.mac}</code></td><td>${d.device_description || d.device_type || "–"}</td>
          <td>${d.serial || "–"}</td><td>${d.state}${d.dhcp ? " (DHCP)" : ""}</td><td>${d.http_port}/${d.command_port}</td>
          <td style="white-space:nowrap">
            ${d.added ? html`<span class="s">ch ${d.cam_id} </span>` : html`<button disabled=${busy} onClick=${() => open(d, "add")}>Add</button> `}
            <button disabled=${busy} onClick=${() => open(d, d.activated ? "net" : "activate")}>${d.activated ? "Network" : "Activate"}</button>
          </td>
        </tr>`)}</tbody>
      </table>`}
      ${sel && mode === "add" && html`<div class="card" style="margin-top:10px">
        <div class="s"><b>Add ${sel.ip}</b> (${sel.mac})</div>
        <label>Name<input value=${f.name} onInput=${set("name")}/></label>
        <label>RTSP port<input value=${f.rtsp_port} onInput=${set("rtsp_port")}/></label>
        <label>User<input value=${f.user} onInput=${set("user")} autocomplete="off"/></label>
        <label>Password<input type="password" value=${f.pass} onInput=${set("pass")} autocomplete="new-password"/></label>
        <button disabled=${busy} onClick=${add}>Add camera</button> <button disabled=${busy} onClick=${() => setSel(null)}>Cancel</button>
      </div>`}
      ${sel && mode === "activate" && html`<div class="card" style="margin-top:10px">
        <div class="s"><b>Activate ${sel.ip}</b> (${sel.mac})</div>
        <label>New device password<input type="password" value=${f.pass} onInput=${set("pass")} autocomplete="new-password"/></label>
        <button disabled=${busy || !f.pass} onClick=${() => runCmd("activate")}>Activate</button> <button disabled=${busy} onClick=${() => setSel(null)}>Cancel</button>
      </div>`}
      ${sel && mode === "net" && html`<div class="card" style="margin-top:10px">
        <div class="s"><b>Network settings for ${sel.ip}</b> (${sel.mac})</div>
        <label><input type="checkbox" checked=${f.dhcp} onChange=${set("dhcp")}/> Enable DHCP</label>
        ${!f.dhcp && html`<label>IPv4 address<input value=${f.ip} onInput=${set("ip")}/></label>
          <label>Subnet mask<input value=${f.mask} onInput=${set("mask")}/></label>
          <label>Gateway<input value=${f.gateway} onInput=${set("gateway")}/></label>`}
        <label>Command port<input value=${f.port} onInput=${set("port")}/></label>
        <label>Device password<input type="password" value=${f.pass} onInput=${set("pass")} autocomplete="new-password"/></label>
        <button disabled=${busy || !f.pass} onClick=${() => runCmd("update")}>Save network</button>
        <button disabled=${busy || !f.pass} onClick=${() => runCmd("reboot")}>Reboot</button>
        <button disabled=${busy} onClick=${() => setSel(null)}>Cancel</button>
      </div>`}
      ${msg && html`<div class="s" style="margin-top:8px">${msg}</div>`}
      <div class="s" style="margin-top:6px">SADP uses UDP multicast 239.255.255.250:37020 on the local L2 subnet.</div>
    </div>
  </div>`;
}

function AddCamera() {
  const [t, setT] = useState("isapi");
  return html`<div>
    <h2>Add camera</h2>
    <div class="evtabs"><a class=${t === "isapi" ? "on" : ""} onClick=${() => setT("isapi")}>ISAPI (Hikvision/Annke)</a><a class=${t === "onvif" ? "on" : ""} onClick=${() => setT("onvif")}>ONVIF</a><a class=${t === "sadp" ? "on" : ""} onClick=${() => setT("sadp")}>SADP (Discovery)</a></div>
    ${t === "isapi" ? html`<${AddIsapi}/>` : t === "onvif" ? html`<${AddOnvif}/>` : html`<${AddSadp}/>`}
  </div>`;
}

function AddOnvif() {
  const [f, setF] = useState({host: "", port: "80", user: "", pass: "", name: ""});
  const [r, setR] = useState(null), [msg, setMsg] = useState(""), [busy, setBusy] = useState(false);
  const set = k => e => setF({...f, [k]: e.target.value});
  const go = async path => {
    setBusy(true); setMsg("");
    try { const x = await api(path, {method: "POST", body: JSON.stringify(f)}); setR(x); setMsg(path.endsWith("/add") ? "Camera added as channel " + x.id + "." : ""); }
    catch (e) { setR(null); setMsg("Failed: " + (e.message || e)); }
    setBusy(false);
  };
  const row = p => p && html`<div class="s">${p.name}: ${p.codec} ${p.w}×${p.h} @${p.fps}</div>`;
  return html`<div>
    <div class="card">
      <label>IP address<input value=${f.host} onInput=${set("host")}/></label>
      <label>ONVIF port<input value=${f.port} onInput=${set("port")}/></label>
      <label>User<input value=${f.user} onInput=${set("user")} autocomplete="off"/></label>
      <label>Password<input type="password" value=${f.pass} onInput=${set("pass")} autocomplete="new-password"/></label>
      <label>Name (optional)<input value=${f.name} onInput=${set("name")}/></label>
      <button disabled=${busy || !f.host} onClick=${() => go("/poc/onvif/probe")}>Detect</button>
      ${r && html` <button disabled=${busy} onClick=${() => go("/poc/onvif/add")}>Add camera</button>`}
      ${r && html`<div class="s">${r.info.manufacturer} ${r.info.model} (fw ${r.info.firmware})</div>`}
      ${r && html`<div class="s">Main stream</div>${row(r.main)}<div class="s">Sub stream</div>${row(r.sub)}`}
      ${msg && html`<div class="s">${msg}</div>`}
    </div>
  </div>`;
}

function Backup() {
  const [msg, setMsg] = useState(""), [ev, setEv] = useState(false);
  const restore = async f => {
    if (!f || !confirm("Restore configuration from " + f.name + "? Current files are kept in /data/backup_before_restore and the NVR restarts.")) return;
    try { const r = await fetch("/poc/restore", {method: "POST", body: f, credentials: "same-origin", headers: {"X-UI": "1"}}); const j = await r.json();
      setMsg(r.ok ? "Restored " + j.restored.length + " files. The NVR is restarting – reload in a minute." : "Restore failed: " + (j.error || r.status)); }
    catch (x) { setMsg("Restore failed."); }
  };
  return html`<div>
    <h2>Backup</h2>
    <div class="card">
      <div class="s">Configuration only (cameras, schedules, users, certificate) – no recordings.</div>
      <label class="chk"><input type="checkbox" checked=${ev} onChange=${() => setEv(!ev)}/> Include event history</label>
      <a href=${"/poc/backup" + (ev ? "?events=1" : "")}><button>Export</button></a>
      <label>Import<input type="file" accept=".gz,.tgz" onChange=${e => restore(e.target.files[0])}/></label>
      ${msg && html`<div class="s">${msg}</div>`}
    </div>
  </div>`;
}

// ---------- live view ----------
const MS = window.ManagedMediaSource || window.MediaSource;
const NATIVE_VIDEO_PASSTHROUGH = new URLSearchParams(location.search).get("nativeVideo") === "1" ||
  (window.CATVISION_CONFIG && window.CATVISION_CONFIG.native_video_passthrough === true);
const WSURL = (n, audio, transcode = false) => (location.protocol === "https:" ? "wss://" + location.hostname + ":7682/" : "ws://" + location.hostname + ":7681/") + n + "?fmp4=1" + (audio ? "&audio=1" : "") + (transcode ? "&transcode=1" : "");

// BROWSER_NATIVE_PASSTHROUGH enables camera-codec passthrough; ?nativeVideo=1 is a per-browser override.
function Player({n, active, onState, url: wsUrl, live = true, audio = false}) {
  const vr = useRef(null);
  useEffect(() => {
    if (!active || !MS) return;
    const v = vr.current;
    let ws, ms, sb, url, q = [], dead = false, retry, last = Date.now(), watch, transcode = !NATIVE_VIDEO_PASSTHROUGH;
    const state = s => onState && onState(s);
    const pump = () => {
      if (!sb || sb.updating || !q.length) return;
      try { sb.appendBuffer(q.shift()); } catch (e) { if (e.name === "QuotaExceededError") q.length = 0; }
    };
    const tidy = () => {
      try {
        if (!sb || sb.updating || !v.buffered.length) return;
        const end = v.buffered.end(v.buffered.length - 1), st = v.buffered.start(0);
        if (live && end - v.currentTime > (audio ? 4 : 1.5)) v.currentTime = end - (audio ? 1 : 0.3);   // z dźwiękiem większy margines – skoki co kilka s          // dogonienie żywego brzegu
        else if (end - st > 12 && !sb.updating) sb.remove(st, end - 6);      // przycięcie bufora
      } catch (e) {}
    };
    const cleanup = () => {
      try { ws && (ws.onclose = null, ws.close()); } catch (e) {}
      try { if (url) URL.revokeObjectURL(url); } catch (e) {}
      v.removeAttribute("src"); v.load(); sb = ms = ws = url = null; q = [];
    };
    const fallbackToTranscode = () => {
      if (transcode) { state("error"); return; }
      transcode = true;
      cleanup();
      connect();
    };
    const connect = () => {
      if (dead) return;
      state("connecting"); last = Date.now();
      const base = wsUrl || WSURL(n, audio);
      const target = transcode ? base + (base.includes("?") ? "&" : "?") + "transcode=1" : base;
      ws = new WebSocket(target); ws.binaryType = "arraybuffer";
      ws.onmessage = e => {
        last = Date.now();
        if (typeof e.data === "string") {
          if (!MS.isTypeSupported('video/mp4; codecs="' + e.data + '"')) { fallbackToTranscode(); return; }
          ms = new MS(); url = URL.createObjectURL(ms);
          if (window.ManagedMediaSource) v.disableRemotePlayback = true;
          v.src = url;
          ms.addEventListener("sourceopen", () => {
            try {
              sb = ms.addSourceBuffer('video/mp4; codecs="' + e.data + '"');
              try { sb.mode = "sequence"; } catch (x) {}          // znaczniki czasu od 0 (strumień zaczyna się z offsetem → czarny ekran)
              sb.addEventListener("updateend", () => {
                try { if (v.buffered.length && (v.currentTime < v.buffered.start(0) - 0.05 || v.currentTime > v.buffered.end(v.buffered.length - 1))) v.currentTime = v.buffered.start(0); } catch (x) {}
                pump(); tidy();
              });
              pump();
            } catch (x) { fallbackToTranscode(); }
          }, {once: true});
        } else { q.push(new Uint8Array(e.data)); if (q.length > 150) q.splice(0, 100); pump(); state("live"); v.play().catch(() => {}); }
      };
      ws.onclose = () => { cleanup(); state("offline"); if (!dead) retry = setTimeout(connect, 3000); };
    };
    connect();
    watch = setInterval(() => { if (Date.now() - last > 10000 && ws) ws.close(); }, 4000);   // brak danych 10 s → ponów
    return () => { dead = true; clearTimeout(retry); clearInterval(watch); cleanup(); };
  }, [n, active, wsUrl, audio]);
  return html`<video ref=${vr} muted=${!audio} autoplay playsinline disablepictureinpicture></video>`;
}

// Zapasowy podgląd (np. iPhone bez MSE): zrzut co ~1 s.
function SnapPlayer({n, active, onState}) {
  const [t, setT] = useState(0);
  useEffect(() => { if (!active) return; onState && onState("live"); const i = setInterval(() => setT(x => x + 1), 1200); return () => clearInterval(i); }, [active]);
  const cam = Math.floor(n / 100);
  return html`<img src=${"/ISAPI/Streaming/channels/" + cam + "01/picture?t=" + t} alt=""/>`;
}

function Tile({c, stream, motion, onOpen, big, visible}) {
  const box = useRef(null);
  const [inView, setInView] = useState(true), [state, setState] = useState("connecting");
  useEffect(() => {
    if (!box.current || !("IntersectionObserver" in window)) return;
    const io = new IntersectionObserver(e => setInView(e[0].isIntersecting), {threshold: 0.05});
    io.observe(box.current); return () => io.disconnect();
  }, []);
  const active = inView && visible;
  const [snd, setSnd] = useState(false), [noSnd, setNoSnd] = useState(false);
  const n = c.id * 100 + stream;
  const P = MS ? Player : SnapPlayer;
  return html`<div class=${"tile" + (motion ? " mo" : "") + (big ? " big" : "")} ref=${box}>
    ${active ? html`<${P} n=${n} active=${active} onState=${st => { if (st === "error" && snd) { setSnd(false); setNoSnd(true); } else setState(st); }} audio=${snd}/>` : html`<div class="ph">Paused</div>`}
    <div class="cap"><span class=${"dot " + (state === "live" ? "ok" : state === "offline" ? "bad" : "warn")}></span>${c.name || "Camera " + c.id}${motion ? html` <span class="pill bad">Motion</span>` : ""}</div>
    <div class="tb">
      <a class="ib" title="Snapshot" href=${"/ISAPI/Streaming/channels/" + c.id + "01/picture"} download=${"cam" + c.id + "_" + Date.now() + ".jpg"} onClick=${e => e.stopPropagation()}>📷</a>
      ${MS && html`<button class="ib" title=${noSnd ? "This camera has no audio stream" : snd ? "Sound on (click to mute)" : "Listen (camera audio)"} onClick=${() => { setNoSnd(false); setSnd(x => !x); }}>${noSnd ? "🚫" : snd ? "🔊" : "🔇"}</button>`}
      ${!big && html`<button class="ib" title="Full screen (main stream)" onClick=${() => onOpen(c)}>⛶</button>`}
    </div>
    ${state === "offline" && html`<div class="ph">No picture</div>`}
  </div>`;
}

function Live() {
  const [d] = usePoll(["/poc/status", "/poc/alarms", "/poc/ptz"], 3000);
  const phone = innerWidth < 720;
  const ld = (k, def) => { try { const v = JSON.parse(localStorage.getItem(k)); return v == null ? def : v; } catch { return def; } };
  const [lay, setLay] = useState(ld("live.lay", phone ? 4 : 9)), [sel, setSel] = useState(ld("live.sel", null)), [page, setPage] = useState(0);
  const [full, setFull] = useState(null), [hid, setHid] = useState(document.hidden), [edit, setEdit] = useState(false), [ed, setEd] = useState(false), [drag, setDrag] = useState({});
  useEffect(() => { const f = () => setHid(document.hidden); document.addEventListener("visibilitychange", f); return () => document.removeEventListener("visibilitychange", f); }, []);
  useEffect(() => { const f = e => e.key === "Escape" && setFull(null); addEventListener("keydown", f); return () => removeEventListener("keydown", f); }, []);
  const save = (k, v, set) => { set(v); try { localStorage.setItem(k, JSON.stringify(v)); } catch {} };
  const st = d["/poc/status"], al = d["/poc/alarms"];
  if (!st) return html`<div class="soon">Loading…</div>`;
  const ord = ld("live.order", []);
  const all = st.cams.filter(c => c.enabled).sort((a, b) => { const x = ord.indexOf(a.id), y = ord.indexOf(b.id); return (x < 0 ? 1e9 : x) - (y < 0 ? 1e9 : y) || a.id - b.id; });
  const move = (from, to) => {                                   // wstaw kamerę from na miejsce to (pełna kolejność, zapis w localStorage)
    if (from === to) return;
    const ids = all.map(c => c.id), i = ids.indexOf(from), j = ids.indexOf(to); if (i < 0 || j < 0) return;
    ids.splice(i, 1); ids.splice(j, 0, from);
    save("live.order", ids, () => {}); setDrag({});
  };
  const chosen = sel ? all.filter(c => sel.includes(c.id)) : all;
  const per = lay, pages = Math.max(1, Math.ceil(chosen.length / per)), pg = Math.min(page, pages - 1);
  const shown = chosen.slice(pg * per, pg * per + per);
  const act = new Set((al && al.ev || []).filter(e => e[0] && e[3] > al.now).map(e => e[0]));
  const toggle = id => save("live.sel", (sel || all.map(c => c.id)).includes(id) ? (sel || all.map(c => c.id)).filter(x => x !== id) : [...(sel || all.map(c => c.id)), id], setSel);
  const cols = Math.min(lay === 1 ? 1 : lay === 4 ? 2 : lay === 9 ? 3 : 4, phone ? 2 : 9);
  return html`<div>
    <div class="bar2"><h1 style="margin:0">Live</h1><span class="sp"></span>
      ${[1, 4, 9, 16].map(k => html`<button class=${"sg" + (lay === k ? " on" : "")} onClick=${() => { save("live.lay", k, setLay); setPage(0); }}>${k}</button>`)}
      <button class=${"sg" + (edit ? " on" : "")} onClick=${() => setEdit(!edit)}>Cameras</button>
      <button class=${"sg" + (ed ? " on" : "")} title="Edit mode: drag cameras to rearrange" onClick=${() => { setEd(!ed); setDrag({}); }}>${ed ? "Done" : "Edit"}</button>
      ${pages > 1 && html`<button class="sg" onClick=${() => setPage((pg + pages - 1) % pages)}>‹</button><span class="pg">${pg + 1}/${pages}</span><button class="sg" onClick=${() => setPage((pg + 1) % pages)}>›</button>`}
    </div>
    ${edit && html`<div class="card" style="margin-bottom:12px">${all.map(c => html`<label class="chk"><input type="checkbox" checked=${(sel || all.map(x => x.id)).includes(c.id)} onChange=${() => toggle(c.id)}/> ${c.name || "Camera " + c.id}</label>`)}</div>`}
    ${ed && html`<div class="edhint">Edit mode: drag a camera onto another to move it there (or use ‹ › on the tile). Order is remembered in this browser.</div>`}
    <div class="vgrid" style=${"--cols:" + cols}>${shown.map(c => html`<div key=${c.id} class=${"dw" + (ed ? " ed" : "") + (drag.id === c.id ? " dragging" : "") + (drag.over === c.id && drag.id !== c.id ? " over" : "")}
        draggable=${ed} onDragStart=${e => { e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", String(c.id)); setDrag({id: c.id}); }}
        onDragOver=${e => { if (ed && drag.id != null) { e.preventDefault(); if (drag.over !== c.id) setDrag({...drag, over: c.id}); } }}
        onDrop=${e => { e.preventDefault(); if (drag.id != null) move(drag.id, c.id); setDrag({}); }} onDragEnd=${() => setDrag({})}>
      <${Tile} c=${c} stream=${2} motion=${act.has(c.id)} visible=${!hid && !full} onOpen=${setFull}/>
      ${ed && html`<div class="dgov"><button class="ib" title="Move earlier" onClick=${() => { const i = all.findIndex(x => x.id === c.id); if (i > 0) move(c.id, all[i - 1].id); }}>‹</button><span>⠿ ${c.name || "Camera " + c.id}</span><button class="ib" title="Move later" onClick=${() => { const i = all.findIndex(x => x.id === c.id); if (i < all.length - 1) move(c.id, all[i + 1].id); }}>›</button></div>`}
    </div>`)}</div>
    ${shown.length === 0 && html`<div class="soon">No cameras selected.</div>`}
    ${full && html`<div class="ov" onClick=${() => setFull(null)}><div class="ovin" onClick=${e => e.stopPropagation()}>
      <${Tile} c=${full} stream=${1} motion=${act.has(full.id)} visible=${!hid} big=${true}/>
      ${((d["/poc/ptz"] || {}).ptz || []).filter(x => x.id === full.id).map(x => html`<${PtzPad} cam=${x.id} presets=${x.presets}/>`)}
      <button class="ib x" onClick=${() => setFull(null)}>✕</button></div></div>`}
  </div>`;
}

// ---------- shell ----------

// ---------- Playback ----------
const pad2 = n => String(n).padStart(2, "0");
const dayStr = d => d.getFullYear() + "-" + pad2(d.getMonth() + 1) + "-" + pad2(d.getDate());
const tsStr = t => { const d = new Date(t * 1000); return dayStr(d) + "T" + pad2(d.getHours()) + ":" + pad2(d.getMinutes()) + ":" + pad2(d.getSeconds()); };
const hms = t => new Date(t * 1000).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit", second: "2-digit"});

const hashQ = () => { const q = location.hash.split("?")[1] || ""; return Object.fromEntries(new URLSearchParams(q)); };

function Events() {
  const [cams, setCams] = useState([]);
  const [f, setF] = useState({cam: "", type: "", day: ""});
  const [list, setList] = useState([]), [types, setTypes] = useState([]), [more, setMore] = useState(true), [busy, setBusy] = useState(false);
  const cn = id => { const c = cams.find(x => x.id === id); return c ? (c.name || "Camera " + id) : id === 0 ? "System" : "Camera " + id; };
  const qs = (before) => {
    const p = new URLSearchParams({limit: 50});
    if (f.cam) p.set("cam", f.cam); if (f.type) p.set("type", f.type);
    if (f.day) { const t = new Date(f.day + "T00:00:00").getTime() / 1000; p.set("from", t); p.set("to", t + 86400); }
    if (before) p.set("before_id", before);
    return "/poc/events?" + p;
  };
  const load = async reset => {
    setBusy(true);
    try {
      const d = await api(qs(reset ? null : list.length && list[list.length - 1].id));
      setTypes(d.types); setList(reset ? d.events : list.concat(d.events)); setMore(d.events.length === 50);
    } catch (e) {} setBusy(false);
  };
  useEffect(() => { api("/poc/status").then(s => setCams(s.cams || []), () => {}); }, []);
  useEffect(() => { load(true); const i = setInterval(() => { if (!f.day) load(true); }, 5000); return () => clearInterval(i); }, [f.cam, f.type, f.day]);
  const open = e => { location.hash = "#/playback?cam=" + e.cam + "&t=" + Math.floor(e.start - 5); };
  return html`<div><h1>Events</h1>
    <div class="pbbar">
      <select value=${f.cam} onChange=${e => setF({...f, cam: e.target.value})}><option value="">All cameras</option>${cams.filter(c => c.enabled).map(c => html`<option value=${c.id}>${c.name || "Camera " + c.id}</option>`)}</select>
      <select value=${f.type} onChange=${e => setF({...f, type: e.target.value})}><option value="">All types</option>${types.map(t => html`<option value=${t}>${evName(t)}</option>`)}</select>
      <input type="date" value=${f.day} max=${dayStr(new Date())} onChange=${e => setF({...f, day: e.target.value})}/>
      ${f.day && html`<button class="chip" onClick=${() => setF({...f, day: ""})}>Live list</button>`}
    </div>
    <div class="evlist">
      ${list.map(e => html`<a class="evrow" href="javascript:void 0" onClick=${() => open(e)}>
        <span class="evt">${evName(e.type)}</span><span class="evc">${cn(e.cam)}</span>
        <span class="evw">${new Date(e.start * 1000).toLocaleString([], {day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit"})}</span>
        <span class="evd">${Math.max(0, Math.round(e.end - e.start))} s</span><span class="evgo">▶</span></a>`)}
      ${!list.length && html`<div class="soon">No events.</div>`}
    </div>
    ${more && list.length > 0 && html`<div class="pbbar"><button class="chip" disabled=${busy} onClick=${() => load(false)}>Load more</button></div>`}
  </div>`;
}

function Faces() {
  const [cams, setCams] = useState([]), [cam, setCam] = useState(""), [list, setList] = useState([]), [more, setMore] = useState(true), [big, setBig] = useState(null);
  const cn = id => { const c = cams.find(x => x.id === id); return c ? (c.name || "Camera " + id) : "Camera " + id; };
  const load = async reset => {
    const p = new URLSearchParams({limit: 60}); if (cam) p.set("cam", cam);
    if (!reset && list.length) p.set("before_id", list[list.length - 1].id);
    try { const d = await api("/poc/faces?" + p); setList(reset ? d.faces : list.concat(d.faces)); setMore(d.faces.length === 60); } catch (e) {}
  };
  useEffect(() => { api("/poc/status").then(s => setCams(s.cams || []), () => {}); }, []);
  useEffect(() => { load(true); const i = setInterval(() => load(true), 10000); return () => clearInterval(i); }, [cam]);
  const when = f => new Date(f.ts * 1000).toLocaleString([], {day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit"});
  return html`<div><h1>Faces</h1>
    <div class="pbbar"><select value=${cam} onChange=${e => setCam(e.target.value)}><option value="">All cameras</option>${cams.filter(c => c.enabled).map(c => html`<option value=${c.id}>${c.name || "Camera " + c.id}</option>`)}</select></div>
    <div class="facegrid">${list.map(f => html`<a class="face" href="javascript:void 0" onClick=${() => setBig(f)}><img loading="lazy" src=${"/poc/faces/" + f.id + ".jpg"} alt=""/><span>${cn(f.cam)} · ${when(f)}</span></a>`)}</div>
    ${!list.length && html`<div class="soon">No face snapshots yet (only cameras with face detection send them).</div>`}
    ${more && list.length > 0 && html`<div class="pbbar"><button class="chip" onClick=${() => load(false)}>Load more</button></div>`}
    ${big && html`<div class="ov" onClick=${() => setBig(null)}><div class="ovin facebig"><img src=${"/poc/faces/" + big.id + ".jpg"} alt=""/>
      <div class="pbbar"><span>${cn(big.cam)} · ${when(big)}</span><a class="chip" href=${"#/playback?cam=" + big.cam + "&t=" + Math.floor(big.ts - 5)} onClick=${e => e.stopPropagation()}>▶ Recording</a></div></div></div>`}
  </div>`;
}

function Playback() {
  const [pd] = usePoll(["/poc/status"], 60000);
  const stt = pd["/poc/status"];
  const cams = stt && stt.cams ? stt.cams.filter(c => c.enabled) : [];
  const hq = hashQ();
  const [cam, setCam] = useState(+hq.cam || +localStorage.getItem("pb.cam") || 0);
  const [day, setDay] = useState(hq.t ? dayStr(new Date(+hq.t * 1000)) : dayStr(new Date()));
  const jump = useRef(hq.t ? +hq.t : null);
  const [tl, setTl] = useState(null);
  const [zoom, setZoom] = useState(24);              // godzin w oknie osi
  const [win, setWin] = useState(null);              // początek okna (epoch)
  const [play, setPlay] = useState(null);            // {t, speed, k}
  const [speed, setSpeed] = useState(1);
  const [pos, setPos] = useState(null);
  const [sel, setSel] = useState([null, null]);
  const [evf, setEvf] = useState(null);              // filtr typu zdarzenia (klik w legendę)
  const t0ref = useRef(0);
  const cid = cam || (cams[0] && cams[0].id) || 0;
  useEffect(() => { try { localStorage.setItem("pb.cam", cid); } catch (e) {} }, [cid]);
  useEffect(() => {
    if (!cid) return;
    api("/poc/timeline?cam=" + cid + "&day=" + day).then(d => { setTl(d); setWin(d.t0); setPlay(null); setSel([null, null]); if (jump.current) { const t = jump.current; jump.current = null; setZoom(1); setWin(t - 1800); t0ref.current = Date.now(); setPos(t); setPlay({t, speed: 1, k: Math.random()}); } }, () => setTl(null));
  }, [cid, day]);
  useEffect(() => {
    if (!play) return;
    const i = setInterval(() => setPos(play.t + (Date.now() - t0ref.current) / 1000 * play.speed), 500);
    return () => clearInterval(i);
  }, [play]);
  if (!cams.length || !tl) return html`<div><h1>Playback</h1><div class="soon">${cams.length ? "Loading…" : "No cameras."}</div></div>`;
  const span = zoom * 3600, w0 = Math.min(Math.max(win ?? tl.t0, tl.t0), tl.t1 - span);
  const x = t => ((t - w0) / span * 100).toFixed(2);
  const start = (t, sp = speed) => { t0ref.current = Date.now(); setPos(t); setPlay({t, speed: sp, k: Math.random()}); };
  const click = e => {
    const r = e.currentTarget.getBoundingClientRect();
    start(w0 + (e.clientX - r.left) / r.width * span);
  };
  const evs = tl.ev.filter(v => !evf || evKey(v[0]) === evf);
  const evTypes = {}; tl.ev.forEach(v => { const k = evKey(v[0]); evTypes[k] = (evTypes[k] || 0) + 1; });
  const nextEv = () => { const p = pos || tl.t0; const e = evs.find(v => v[1] > p + 2); if (e) start(e[1] - tl.pre); };
  const url = play && (WSURL(cid * 100 + 2) + "&start=" + tsStr(play.t) + "&speed=" + play.speed);
  const tstep = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200].find(v => span / v <= 12) || 7200;
  const ticks = []; for (let t = Math.ceil(w0 / tstep) * tstep; t < w0 + span; t += tstep) ticks.push(t);
  const tlab = t => { const d = new Date(t * 1000), hm = pad2(d.getHours()) + (tstep >= 3600 ? "" : ":" + pad2(d.getMinutes())); return tstep < 60 ? hm + ":" + pad2(d.getSeconds()) : hm; };
  const zoomAt = (f, frac) => {   // zoom around a point of the window (frac 0..1)
    const ns = Math.min(Math.max(span * f, 10), 86400), c = w0 + span * frac;
    setZoom(ns / 3600); setWin(c - ns * frac);
  };
  const wheel = e => { e.preventDefault(); const r = e.currentTarget.getBoundingClientRect(); zoomAt(e.deltaY < 0 ? 0.6 : 1 / 0.6, (e.clientX - r.left) / r.width); };
  const exp = sel[0] != null && sel[1] != null && sel[1] > sel[0] ? "/poc/export?cam=" + cid + "&from=" + Math.floor(sel[0]) + "&to=" + Math.ceil(sel[1]) : null;
  return html`<div>
    <h1>Playback</h1>
    <div class="pbbar">
      <select value=${cid} onChange=${e => setCam(+e.target.value)}>${cams.map(c => html`<option value=${c.id}>${c.name || "Camera " + c.id}</option>`)}</select>
      <input type="date" value=${day} max=${dayStr(new Date())} onChange=${e => e.target.value && setDay(e.target.value)}/>
      ${[1, 2, 4].map(s => html`<button class=${"chip" + (speed === s ? " on" : "")} onClick=${() => { setSpeed(s); if (play) start(pos || play.t, s); }}>${s}×</button>`)}
      <button class="chip" onClick=${nextEv}>Next event ▸</button>
    </div>
    <div class="pbvid">
      ${play ? html`<${Player} n=${cid * 100 + 2} active=${true} live=${false} url=${url} key=${play.k}/>` : html`<div class="soon">Click the timeline to start playback.</div>`}
      ${pos && html`<div class="pbpos">${hms(pos)}</div>`}
    </div>
    <div class="pbbar">
      ${[[24, "24 h"], [6, "6 h"], [1, "1 h"], [1 / 4, "15 min"], [1 / 12, "5 min"], [1 / 60, "1 min"], [1 / 360, "10 s"]].map(([z, l]) => html`<button class=${"chip" + (Math.abs(zoom - z) < 1e-6 ? " on" : "")} onClick=${() => { setZoom(z); setWin((pos || w0 + span / 2) - z * 1800); }}>${l}</button>`)}
      <button class="chip" title="Zoom out" onClick=${() => zoomAt(2, 0.5)}>−</button><button class="chip" title="Zoom in (mouse wheel over the timeline works too)" onClick=${() => zoomAt(0.5, 0.5)}>+</button>
      ${zoom < 24 && html`<button class="chip" onClick=${() => setWin(w0 - span / 2)}>◂</button><button class="chip" onClick=${() => setWin(w0 + span / 2)}>▸</button>`}
    </div>
    <div class="tl" onClick=${click} onWheel=${wheel}>
      ${tl.rec.map(([a, b]) => html`<i class="rec" style=${"left:" + x(a) + "%;width:" + Math.max(0.15, x(b) - x(a)) + "%"}></i>`)}
      ${evs.map(([ty, a, b]) => html`<i class="evm" title=${evName(ty) + " " + hms(a)} onClick=${e => { e.stopPropagation(); start(a - tl.pre); }} style=${"background:" + evCol(ty) + ";left:" + x(a) + "%;width:" + Math.max(0.3, x(b) - x(a)) + "%"}></i>`)}
      ${ticks.map(t => html`<b class="tk" style=${"left:" + x(t) + "%"}><span>${tlab(t)}</span></b>`)}
      ${sel[0] != null && sel[1] != null && sel[1] > sel[0] && html`<i class="selr" style=${"left:" + x(sel[0]) + "%;width:" + (x(sel[1]) - x(sel[0])) + "%"}></i>`}
      ${pos != null && pos >= w0 && pos <= w0 + span && html`<u class="cur" style=${"left:" + x(pos) + "%"}></u>`}
    </div>
    <div class="pbbar">
      <button class="chip" disabled=${pos == null} onClick=${() => setSel([pos, sel[1]])}>Mark start${sel[0] != null ? " (" + hms(sel[0]) + ")" : ""}</button>
      <button class="chip" disabled=${pos == null} onClick=${() => setSel([sel[0], pos])}>Mark end${sel[1] != null ? " (" + hms(sel[1]) + ")" : ""}</button>
      ${exp ? (sel[1] - sel[0] <= 3600 ? html`<a class="chip on" href=${exp} download>Export MP4 (${Math.round(sel[1] - sel[0])} s)</a>` : html`<span class="soon">Max 1 h</span>`) : html`<span class="soon">Mark a range to export it as MP4.</span>`}
    </div>
    <div class="pbbar evleg">${Object.keys(evTypes).length ? Object.keys(evTypes).map(k => html`<button class=${"chip" + (evf === k ? " on" : "")} title="Click to show only this event type" onClick=${() => setEvf(evf === k ? null : k)}><i class="evsw" style=${"background:" + evCol(k)}></i>${evName(k)} (${evTypes[k]})</button>`) : html`<span class="soon">No events this day.</span>`}${evf && html`<button class="chip" onClick=${() => setEvf(null)}>✕ All events</button>`}</div>
    <div class="soon">Recording coverage in green, events colored by type (legend above; click a color to filter). At 1× playback passes through H.264/H.265 when browser passthrough is enabled. Unsupported codecs and 2×/4× playback transcode to H.264.</div>
  </div>`;
}

// ---------- Event settings (port of classic panel Event menu) ----------
// cap = key from /poc/capabilities (cams that support it); path = ISAPI resource with {c} = camera id (first <enabled> toggles the function)
const EVCFG = [
  ["Basic Event", [["Motion detection", "motion", "/ISAPI/System/Video/inputs/channels/{c}/motionDetection"],
                   ["Video tampering", "tamper", "/ISAPI/System/Video/inputs/channels/{c}/tamperDetection"],
                   ["Video loss", "vloss", null], ["Exception", "*", null]]],
  ["SMD Event", [["Line crossing", "line", "/ISAPI/Smart/LineDetection/{c}"], ["Intrusion", "field", "/ISAPI/Smart/FieldDetection/{c}"],
                 ["Region entrance", "regionEntrance", "/ISAPI/Smart/regionEntrance/{c}"], ["Region exiting", "regionExiting", "/ISAPI/Smart/regionExiting/{c}"],
                 ["Face detection", "face", "/ISAPI/Smart/FaceDetect/{c}"], ["Scene change", "scene", "/ISAPI/Smart/SceneChangeDetection/{c}"]]],
  ["Other Event", [["Audio exception", "audio", "/ISAPI/Smart/AudioDetection/channels/{c}"], ["PIR alarm", "pir", null], ["Alarm input", "io", null], ["Other smart events", "other", null]]],
  ["Vehicle Detection", [["Vehicle detection", "vehicle", null]]],
  ["VCA", [["Behavior analysis", "behavior", null]]],
];
const setEnabled = (xml, on) => xml.replace(/<enabled>(true|false)<\/enabled>/, "<enabled>" + (on ? "true" : "false") + "</enabled>");
const getSens = xml => { const m = /<sensitivityLevel>(\d+)<\/sensitivityLevel>/.exec(xml); return m ? +m[1] : null; };
const setSens = (xml, v) => xml.replace(/<sensitivityLevel>\d+<\/sensitivityLevel>/g, "<sensitivityLevel>" + v + "</sensitivityLevel>");
const getEnabled = xml => { const m = /<enabled>(true|false)<\/enabled>/.exec(xml); return m ? m[1] === "true" : null; };

// ---------- Event settings: area / schedule / linkage editors ----------
const XH = {"Content-Type": "application/xml"};
const parseX = t => new DOMParser().parseFromString(t, "application/xml");
const serX = d => new XMLSerializer().serializeToString(d);
const tagsOf = (n, tag) => Array.from(n.getElementsByTagName(tag));
const txt = (n, tag) => { const e = tagsOf(n, tag)[0]; return e ? e.textContent : ""; };
// per function: trg = linkage resource, sch = schedule resource, area = editor kind
const EXTRA = {
  motion: {trg: "/ISAPI/Event/triggers/VMD-{c}", sch: "/ISAPI/Event/schedules/motionDetections/VMD_video{c}", area: "grid", base: "/ISAPI/System/Video/inputs/channels/{c}/motionDetection"},
  tamper: {trg: "/ISAPI/Event/triggers/tamper-{c}", sch: "/ISAPI/Event/schedules/tamperDetections/Tamperdetection_video{c}", area: "poly", item: "TamperDetectionRegion", base: "/ISAPI/System/Video/inputs/channels/{c}/tamperDetection"},
  line: {trg: "/ISAPI/Event/triggers/linedetection-{c}", sch: "/ISAPI/Event/schedules/lineDetections/linedetection-{c}", area: "line", base: "/ISAPI/Smart/LineDetection/{c}"},
  field: {trg: "/ISAPI/Event/triggers/fielddetection-{c}", sch: "/ISAPI/Event/schedules/fieldDetections/fielddetection-{c}", area: "poly", item: "FieldDetectionRegion", base: "/ISAPI/Smart/FieldDetection/{c}"},
  regionEntrance: {trg: "/ISAPI/Event/triggers/regionEntrance-{c}", sch: "/ISAPI/Event/schedules/regionEntrances/regionEntrance-{c}", area: "poly", item: "RegionEntranceRegion", base: "/ISAPI/Smart/RegionEntrance/{c}"},
  regionExiting: {trg: "/ISAPI/Event/triggers/regionExiting-{c}", sch: "/ISAPI/Event/schedules/regionExitings/regionExiting-{c}", area: "poly", item: "RegionExitingRegion", base: "/ISAPI/Smart/RegionExiting/{c}"},
  vloss: {trg: "/ISAPI/Event/triggers/videoloss-{c}"},
  pir: {trg: "/ISAPI/Event/triggers/PIR-{c}"},
  face: {trg: "/ISAPI/Event/triggers/facedetection-{c}", sch: "/ISAPI/Event/schedules/faceDetections/facedetection-{c}"},
};

function useXml(url) {
  const [xml, setXml] = useState(null), [msg, setMsg] = useState("");
  useEffect(() => { setXml(null); setMsg(""); api(url).then(t => setXml(typeof t === "string" ? t : null), e => setMsg("Cannot read: " + e.message)); }, [url]);
  const save = async x => { try { await api(url, {method: "PUT", headers: XH, body: x}); setXml(x); setMsg("Saved."); } catch (e) { setMsg("Not saved: " + e.message); } };
  return [xml, save, msg, setMsg];
}

function Snap({cid, children, onClick, box}) {
  const [t] = useState(Date.now());
  return html`<div class="snap" ref=${box} onClick=${onClick}><img src=${"/ISAPI/Streaming/channels/" + cid + "01/picture?t=" + t} draggable="false"/>${children}</div>`;
}

function GridEditor({url, cid}) {
  const [xml, save, msg, setMsg] = useXml(url);
  const [cells, setCells] = useState(null);
  const paint = useRef(null);
  useEffect(() => {
    if (!xml) return;
    const g = txt(parseX(xml), "gridMap");
    if (g.length !== 108) { setMsg("Unsupported grid format."); return; }
    setCells(Array.from({length: 18 * 22}, (_, i) => { const r = Math.floor(i / 22), c = i % 22; return (parseInt(g.substr(r * 6 + (c >> 2), 1), 16) >> (3 - (c & 3)) & 1) === 1; }));
  }, [xml]);
  const set = (i, v) => setCells(cs => cs[i] === v ? cs : cs.map((x, j) => j === i ? v : x));
  const doSave = () => {
    let g = "";
    for (let r = 0; r < 18; r++) for (let q = 0; q < 6; q++) { let n = 0; for (let b = 0; b < 4; b++) { const c = q * 4 + b; n = n << 1 | (c < 22 && cells[r * 22 + c] ? 1 : 0); } g += n.toString(16); }
    const d = parseX(xml); tagsOf(d, "gridMap")[0].textContent = g; save(serX(d));
  };
  if (!cells) return html`<div class="s">${msg || "Loading…"}</div>`;
  return html`<div><div class="s">Click or drag to mark the cells where motion is detected. Highlighted = active.</div>
    <${Snap} cid=${cid}><div class="gridov" onPointerUp=${() => paint.current = null} onPointerLeave=${() => paint.current = null}>
      ${cells.map((v, i) => html`<i class=${v ? "on" : ""} onPointerDown=${e => { e.preventDefault(); paint.current = !v; set(i, !v); }} onPointerEnter=${() => paint.current !== null && set(i, paint.current)}></i>`)}</div></${Snap}>
    <div class="row"><button onClick=${() => setCells(cells.map(() => true))}>Select all</button><button onClick=${() => setCells(cells.map(() => false))}>Clear</button><button class="p" onClick=${doSave}>Save area</button> <span class="s">${msg}</span></div></div>`;
}

function ShapeEditor({url, cid, kind, item}) {
  const [xml, save, msg, setMsg] = useXml(url);
  const [pts, setPts] = useState([]), [dir, setDir] = useState("any");
  const box = useRef(null);
  const line = kind === "line", pn = line ? "Coordinates" : "RegionCoordinates", max = line ? 2 : 10, itemTag = line ? "LineItem" : item;
  const [sz, setSz] = useState([1000, 1000]);
  useEffect(() => {
    if (!xml) return;
    const d = parseX(xml), root = tagsOf(d, itemTag)[0];
    if (!root) { setMsg("Unsupported format."); return; }
    setSz([+txt(d, "normalizedScreenWidth") || 1000, +txt(d, "normalizedScreenHeight") || 1000]);
    setPts(tagsOf(root, pn).map(c => [+txt(c, "positionX"), +txt(c, "positionY")]));
    if (line) setDir(txt(root, "directionSensitivity") || "any");
  }, [xml]);
  const click = e => {
    const r = box.current.getBoundingClientRect(), p = [Math.round((e.clientX - r.left) / r.width * sz[0]), Math.round((e.clientY - r.top) / r.height * sz[1])];
    setPts(ps => line ? (ps.length >= 2 ? [p] : ps.concat([p])) : ps.length >= max ? ps : ps.concat([p]));
  };
  const doSave = () => {
    if (pts.length && pts.length < (line ? 2 : 3)) { setMsg(line ? "A line needs 2 points." : "An area needs at least 3 points."); return; }
    const d = parseX(xml), root = tagsOf(d, itemTag)[0], ns = d.documentElement.namespaceURI;
    const list = line ? tagsOf(root, "CoordinatesList")[0] : tagsOf(root, "RegionCoordinatesList")[0];
    while (list.firstChild) list.removeChild(list.firstChild);
    for (const [x, y] of pts) {
      const c = d.createElementNS(ns, pn);
      for (const [k, v] of [["positionX", x], ["positionY", y]]) { const e = d.createElementNS(ns, k); e.textContent = v; c.appendChild(e); }
      list.appendChild(c);
    }
    const en = tagsOf(root, "enabled")[0]; if (en) en.textContent = pts.length ? "true" : "false";
    if (line) { const ds = tagsOf(root, "directionSensitivity")[0]; if (ds) ds.textContent = dir; }
    save(serX(d));
  };
  if (!xml) return html`<div class="s">${msg || "Loading…"}</div>`;
  const path = pts.map(p => p.join(",")).join(" ");
  return html`<div><div class="s">${line ? "Click two points on the picture to draw the line (a third click starts over)." : "Click to add corners of the area (3–10 points)."}</div>
    <${Snap} cid=${cid} box=${box} onClick=${click}><svg viewBox=${"0 0 " + sz[0] + " " + sz[1]} preserveAspectRatio="none" class="shape">
      ${pts.length > 1 && (line ? html`<polyline points=${path}/>` : html`<polygon points=${path}/>`)}
      ${pts.map(p => html`<circle cx=${p[0]} cy=${p[1]} r=${sz[0] / 110}/>`)}</svg></${Snap}>
    <div class="row">${line && html`<label>Direction <select value=${dir} onChange=${e => setDir(e.target.value)}><option value="any">Both</option><option value="left-right">A → B</option><option value="right-left">B → A</option></select></label>`}
      <button onClick=${() => setPts(ps => line ? [] : ps.slice(0, -1))}>${line ? "Clear" : "Undo point"}</button>${!line && html`<button onClick=${() => setPts([])}>Clear</button>`}
      <button class="p" onClick=${doSave}>Save area</button> <span class="s">${msg}</span></div></div>`;
}

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
function ScheduleEditor({url}) {
  const [xml, save, msg, setMsg] = useXml(url);
  const [days, setDays] = useState(null);
  useEffect(() => {
    if (!xml) return;
    const d = parseX(xml), m = Array.from({length: 7}, () => []);
    for (const b of tagsOf(d, "TimeBlock")) { const n = +txt(b, "dayOfWeek"); if (n >= 1 && n <= 7) m[n - 1].push([txt(b, "beginTime"), txt(b, "endTime")]); }
    setDays(m);
  }, [xml]);
  const upd = (di, ri, k, v) => setDays(ds => ds.map((r, i) => i !== di ? r : r.map((x, j) => j !== ri ? x : x.map((y, q) => q === k ? v : y))));
  const doSave = () => {
    const re = /^([01]\d|2[0-4]):[0-5]\d$/;
    for (const r of days) for (const [a, b] of r) if (!re.test(a) || !re.test(b) || a >= b) { setMsg("Use HH:MM, start before end (24:00 = end of day)."); return; }
    const d = parseX(xml), list = tagsOf(d, "TimeBlockList")[0], ns = d.documentElement.namespaceURI;
    while (list.firstChild) list.removeChild(list.firstChild);
    const mk = (n, v) => { const e = d.createElementNS(ns, n); if (v != null) e.textContent = v; return e; };
    days.forEach((r, i) => r.forEach(([a, b]) => { const tb = mk("TimeBlock"), tr = mk("TimeRange"); tb.appendChild(mk("dayOfWeek", i + 1)); tr.appendChild(mk("beginTime", a)); tr.appendChild(mk("endTime", b)); tb.appendChild(tr); list.appendChild(tb); }));
    list.setAttribute("size", String(list.children.length));
    save(serX(d));
  };
  if (!days) return html`<div class="s">${msg || "Loading…"}</div>`;
  return html`<div><div class="s">Times when this detection is armed. No range on a day = not armed that day.</div>
    ${DAYS.map((n, di) => html`<div class="sched"><b>${n}</b>
      ${days[di].map(([a, b], ri) => html`<span class="rng"><input value=${a} size="5" onInput=${e => upd(di, ri, 0, e.target.value)}/> – <input value=${b} size="5" onInput=${e => upd(di, ri, 1, e.target.value)}/>
        <a class="x" onClick=${() => setDays(ds => ds.map((r, i) => i === di ? r.filter((_, j) => j !== ri) : r))}>✕</a></span>`)}
      ${days[di].length < 4 && html`<a class="x" onClick=${() => setDays(ds => ds.map((r, i) => i === di ? r.concat([["00:00", "24:00"]]) : r))}>+ range</a>`}</div>`)}
    <div class="row"><button onClick=${() => setDays(days.map(() => [["00:00", "24:00"]]))}>All day, every day</button><button class="p" onClick=${doSave}>Save schedule</button> <span class="s">${msg}</span></div></div>`;
}

const METHODS = [["record", "Record (trigger recording)"], ["center", "Notify surveillance center / HA"], ["email", "Send email"]];
function LinkageEditor({url, motion}) {
  const [xml, save, msg] = useXml(url);
  const [on, setOn] = useState(null);
  useEffect(() => { if (xml) setOn(tagsOf(parseX(xml), "notificationMethod").map(e => e.textContent)); }, [xml]);
  const doSave = () => {
    const d = parseX(xml), list = tagsOf(d, "EventTriggerNotificationList")[0], ns = d.documentElement.namespaceURI;
    for (const b of tagsOf(d, "EventTriggerNotification")) { const m = txt(b, "notificationMethod"); if (METHODS.some(x => x[0] === m) && !on.includes(m)) list.removeChild(b); }
    const mk = (n, v) => { const e = d.createElementNS(ns, n); e.textContent = v; return e; };
    for (const [m] of METHODS) if (on.includes(m) && !tagsOf(d, "notificationMethod").some(e => e.textContent === m)) {
      const b = d.createElementNS(ns, "EventTriggerNotification");
      b.appendChild(mk("id", m === "record" ? "record-1" : m)); b.appendChild(mk("notificationMethod", m));
      if (m === "record") b.appendChild(mk("videoInputID", "1"));
      b.appendChild(mk("notificationRecurrence", "beginning")); list.appendChild(b);
    }
    save(serX(d));
  };
  if (!on) return html`<div class="s">${msg || "Loading…"}</div>`;
  const other = on.filter(m => !METHODS.some(x => x[0] === m));
  return html`<div><div class="s">What happens when this event is detected.</div>
    ${METHODS.map(([m, n]) => html`<label class="chk"><input type="checkbox" checked=${on.includes(m)} onChange=${e => setOn(e.target.checked ? on.concat([m]) : on.filter(x => x !== m))}/> ${n}</label>`)}
    ${other.length > 0 && html`<div class="s">Other actions kept as is: ${other.join(", ")}</div>`}
    <div class="row"><button class="p" onClick=${doSave}>Save linkage</button> <span class="s">${msg}</span></div></div>`;
}

function EventExtras({cap, cid}) {
  const ex = EXTRA[cap], [sub, setSub] = useState("area");
  if (!ex) return null;
  const tabs = [ex.area && ["area", "Detection area"], ex.sch && ["sched", "Schedule"], ["link", "Linkage"]].filter(Boolean);
  const cur = tabs.some(t => t[0] === sub) ? sub : tabs[0][0], f = u => u.replace("{c}", cid);
  const base = ex.base;
  return html`<div class="evx"><div class="evtabs">${tabs.map(([k, n]) => html`<a class=${cur === k ? "on" : ""} onClick=${() => setSub(k)}>${n}</a>`)}</div>
    <${Boundary} key=${cap + cid + cur}>${cur === "area" ? (ex.area === "grid" ? html`<${GridEditor} url=${f(base)} cid=${cid}/>` : html`<${ShapeEditor} url=${f(base)} cid=${cid} kind=${ex.area} item=${ex.item}/>`)
      : cur === "sched" ? html`<${ScheduleEditor} url=${f(ex.sch)}/>` : html`<${LinkageEditor} url=${f(ex.trg)}/>`}</${Boundary}></div>`;
}

const EXC = [["diskfull", "HDD full"], ["diskerror", "HDD error"], ["nicbroken", "Network disconnected"], ["ipconflict", "IP address conflict"], ["illaccess", "Illegal login"]];
function ExceptionCfg() {
  const [t, setT] = useState("diskfull");
  return html`<div><h1>Event settings · Exception</h1><div class="card"><div class="t">System exceptions</div>
    <div class="evtabs">${EXC.map(([k, n]) => html`<a class=${t === k ? "on" : ""} onClick=${() => setT(k)}>${n}</a>`)}</div>
    <${Boundary} key=${t}><${LinkageEditor} url=${"/ISAPI/Event/triggers/" + t}/></${Boundary}>
    <div class="s">Active today: HDD full and HDD error (e-mail is sent only when "Send email" is ticked here, or nothing was saved yet). The other exception types are stored but this NVR does not raise them.</div></div></div>`;
}

function EventCfg({sel}) {
  const g = EVCFG.find(x => x[0] === sel[0]) || EVCFG[0], it = g[1][sel[1]] || g[1][0];
  return it[0] === "Exception" ? html`<${ExceptionCfg}/>` : html`<${EventCfgBody} sel=${sel}/>`;
}

function EventCfgBody({sel}) {
  const [d, err] = usePoll(["/poc/capabilities", "/poc/status"], 60000);
  const [cam, setCam] = useState(null);
  const [xml, setXml] = useState(null);
  const [msg, setMsg] = useState("");
  const caps = d["/poc/capabilities"] || {}, cams = ((d["/poc/status"] || {}).cams || []);
  const supports = (cid, cap) => cap === "*" || cap === "vloss" || ((caps[String(cid)] || {}).f || []).includes(cap);
  const camsFor = cap => cams.filter(c => c.enabled && supports(c.id, cap));
  const grp = EVCFG.find(g => g[0] === sel[0]) || EVCFG[0];
  const [fname, cap, path] = grp[1][sel[1]] || grp[1][0];
  const list = camsFor(cap);
  const cur = list.find(c => c.id === cam) || list[0];
  const without = cams.filter(c => c.enabled && !supports(c.id, cap));
  const lacks = c => EVCFG.flatMap(g => g[1]).filter(([n, k]) => !supports(c.id, k)).map(x => x[0]);
  const url = cur && path ? path.replace("{c}", cur.id) : null;
  useEffect(() => {
    setXml(null); setMsg("");
    if (!url) return;
    api(url).then(t => setXml(typeof t === "string" ? t : null), e => setMsg("Cannot read: " + e.message));
  }, [url]);
  const toggle = async on => {
    try { await api(url, {method: "PUT", headers: {"Content-Type": "application/xml"}, body: setEnabled(xml, on)}); setXml(setEnabled(xml, on)); setMsg("Saved."); }
    catch (e) { setMsg("Not saved: " + e.message); }
  };
  const en = xml ? getEnabled(xml) : null;
  const sens = xml ? getSens(xml) : null;
  const [sv, setSv] = useState(null);
  useEffect(() => setSv(sens), [sens]);
  const saveSens = async () => {
    try { const x = setSens(xml, sv); await api(url, {method: "PUT", headers: {"Content-Type": "application/xml"}, body: x}); setXml(x); setMsg("Saved."); }
    catch (e) { setMsg("Not saved: " + e.message); }
  };
  return html`<div><h1>Event settings · ${fname}</h1>
    ${err && html`<div class="soon">Cannot load capabilities: ${err}</div>`}
    <div class="evcfg">
      <div class="evbody card"><div class="t">${fname}</div>
        ${without.length > 0 && html`<div class="s">Cameras without this function: ${without.map(x => x.name || "Camera " + x.id).join(", ")}</div>`}
        ${!list.length ? html`<div class="s">No camera supports this function.</div>` : html`
          <label>Camera<select value=${cur.id} onChange=${e => setCam(+e.target.value)}>${list.map(c => html`<option value=${c.id}>${c.name || "Camera " + c.id}</option>`)}</select></label>
          <div class="s">Not supported by this camera: ${lacks(cur).join(", ") || "–"}</div>
          ${path ? (xml == null ? html`<div class="s">${msg || "Loading…"}</div>` : html`
            <label class="chk"><input type="checkbox" checked=${!!en} onChange=${e => toggle(e.target.checked)}/> Enable ${fname.toLowerCase()}</label>
            ${sens != null && sv != null && html`<label>Sensitivity: ${sv}<input type="range" min=${cap === "face" ? 1 : 0} max=${cap === "face" ? 5 : 100} value=${sv} onInput=${e => setSv(+e.target.value)} onChange=${saveSens}/></label>`}
            <div class="s">${msg}</div>`) : html`<div class="s">${cap === "*" || cap === "vloss" ? "Supported by all cameras." : "Supported by this camera."} No further settings for this function.</div>`}
          ${EXTRA[cap] ? html`<${EventExtras} cap=${cap} cid=${cur.id}/>` : html`<div class="s">No area, schedule or linkage settings for this function.</div>`}`}
      </div>
    </div>
  </div>`;
}


// ---- Video / Audio / Image (#17) ----
function useCams(only) {
  const [d] = usePoll(["/poc/status"], 60000);
  return ((d["/poc/status"] || {}).cams || []).filter(c => c.enabled);
}
function CamPick({cams, cam, setCam}) {
  return html`<label>Camera<select value=${cam} onChange=${e => setCam(+e.target.value)}>${cams.map(c => html`<option value=${c.id}>${c.name || "Camera " + c.id}</option>`)}</select></label>`;
}
const nsOf = d => d.documentElement.namespaceURI;
const labelOf = k => k.replace(/([a-z])([A-Z])/g, "$1 $2").replace(/^./, c => c.toUpperCase());
// Cap-driven form: walks the camera's current XML, matches each leaf with the capability document (opt / min / max) and renders controls.
function leafPath(n) { const a = []; for (let e = n; e && e.parentNode && e.parentNode.nodeType === 1; e = e.parentNode) { if (/List$/.test(e.parentNode.localName)) return null; a.unshift(e.localName); } return a; }
function capNode(cdoc, path) { let n = cdoc.documentElement; for (const k of path) { n = Array.from(n.children).find(c => c.localName === k); if (!n) return null; } return n; }
function CapForm({url, capUrl, full, skip = [], only}) {
  const [xml, setXml] = useState(null), [cx, setCx] = useState(null), [msg, setMsg] = useState(""), [vals, setVals] = useState({});
  useEffect(() => {
    setXml(null); setCx(null); setMsg(""); setVals({});
    api(url).then(t => setXml(typeof t === "string" ? t : null), e => setMsg("Cannot read: " + e.message));
    api(capUrl).then(t => setCx(typeof t === "string" ? t : ""), () => setCx(""));
  }, [url]);
  if (xml == null || cx == null) return html`<div class="s">${msg || "Loading…"}</div>`;
  const d = parseX(xml), cd = cx ? parseX(cx) : null;
  const rows = [];
  const walk = n => { for (const c of Array.from(n.children)) { if (c.children.length) { if (!/List$/.test(c.localName)) walk(c); } else rows.push(c); } };
  walk(d.documentElement);
  const groups = {};
  for (const n of rows) {
    const path = leafPath(n); if (!path || !cd) continue;
    const key = path.join("/");
    if (only && !only.includes(path[0])) continue;
    if (skip.includes(key) || /^(id|enabled|videoInputID|videoInputChannelID|audioInputChannelID)$/.test(key) || /Region|Schedule/.test(key)) continue;
    const cn = capNode(cd, path); if (!cn) continue;
    const opt = cn.getAttribute("opt"), mn = cn.getAttribute("min"), mx = cn.getAttribute("max");
    const cur = key in vals ? vals[key] : n.textContent;
    let kind = null, o = null;
    if (opt) { o = opt.split(","); if (o.length < 2) continue; kind = (o.join() === "true,false" || o.join() === "ture,false") ? "bool" : "sel"; }
    else if (mn != null && mx != null) kind = "num";
    else continue;
    const grp = path.length > 1 ? path[0] : "General";
    (groups[grp] = groups[grp] || []).push({key, path, n, kind, o, mn: +mn, mx: +mx, cur, cn});
  }
  const set = (k, v) => setVals(o => ({...o, [k]: v}));
  const gv = (k, n) => k in vals ? vals[k] : n.textContent;
  const save = async () => {
    for (const [k, v] of Object.entries(vals)) { const p = k.split("/"); let n = d.documentElement; for (const q of p) n = Array.from(n.children).find(c => c.localName === q); if (n) n.textContent = v; }
    try { await api(url, {method: "PUT", headers: full ? {...XH, "X-UI-Full": "1"} : XH, body: serX(d)}); setMsg("Saved."); setVals({}); setXml(serX(d)); }
    catch (e) { setMsg("Not saved: " + e.message); }
  };
  const ctl = f => {
    const k = f.key;
    if (f.kind === "bool") return html`<input type="checkbox" checked=${String(f.cur) === "true"} onChange=${e => set(k, e.target.checked ? "true" : "false")}/>`;
    if (f.kind === "sel") return html`<select value=${f.cur} onChange=${e => set(k, e.target.value)}>${f.o.map(x => html`<option value=${x}>${f.path[f.path.length - 1] === "maxFrameRate" ? (x / 100) : x}</option>`)}${!f.o.includes(f.cur) && html`<option value=${f.cur}>${f.cur}</option>`}</select>`;
    const wide = f.mx - f.mn <= 255;
    return html`<span class="rng2">${wide && html`<input type="range" min=${f.mn} max=${f.mx} value=${f.cur} onInput=${e => set(k, e.target.value)}/>`}<input class="num" type="number" min=${f.mn} max=${f.mx} value=${f.cur} onInput=${e => set(k, e.target.value)}/></span>`;
  };
  // resolution: width/height are paired by index in the capability lists
  const wk = "Video/videoResolutionWidth", hk = "Video/videoResolutionHeight";
  const wg = (groups.Video || []).find(f => f.key === wk), hg = (groups.Video || []).find(f => f.key === hk);
  let resUi = null;
  if (wg && hg) {
    const pairs = wg.o.map((w, i) => w + "x" + hg.o[i]), cur = gv(wk, wg.n) + "x" + gv(hk, hg.n);
    resUi = html`<select value=${cur} onChange=${e => { const [w, h] = e.target.value.split("x"); set(wk, w); set(hk, h); }}>${pairs.map(x => html`<option value=${x}>${x}</option>`)}${!pairs.includes(cur) && html`<option value=${cur}>${cur}</option>`}</select>`;
    groups.Video = groups.Video.filter(f => f.key !== wk && f.key !== hk);
  }
  // functional grouping (Video); other documents are grouped by their top-level element
  const FG = {"Video/videoCodecType": "Encoding", "Video/videoResolutionWidth": "Encoding", "Video/H264Profile": "Encoding", "Video/H265Profile": "Encoding",
    "Video/videoQualityControlType": "Bitrate", "Video/constantBitRate": "Bitrate", "Video/vbrUpperCap": "Bitrate", "Video/fixedQuality": "Bitrate",
    "Video/maxFrameRate": "Frame rate / GOP", "Video/keyFrameInterval": "Frame rate / GOP", "Video/GovLength": "Frame rate / GOP"};
  const FN = {maxFrameRate: "Max frame rate (fps)", keyFrameInterval: "Key frame interval (ms)", GovLength: "GOP length (frames)", constantBitRate: "Bitrate (kbps)", vbrUpperCap: "Max bitrate (kbps)", videoCodecType: "Codec", videoQualityControlType: "Bitrate type", fixedQuality: "Image quality", SmartCodec: "Smart codec", SVC: "SVC"};
  const all = [];
  for (const g of Object.keys(groups)) for (const f of groups[g]) all.push({...f, grp: g === "Video" ? (FG[f.key] || "Advanced") : labelOf(g)});
  if (resUi) all.unshift({res: true, grp: "Encoding", key: "res"});
  const order = ["Encoding", "Bitrate", "Frame rate / GOP", "Advanced"];
  const gnames = Array.from(new Set(all.map(f => f.grp))).sort((x, y) => (order.indexOf(x) + 1 || 99) - (order.indexOf(y) + 1 || 99));
  const lab = f => FN[f.path[f.path.length - 1]] || labelOf(f.path[f.path.length - 1]);
  const rng = f => f.kind === "num" ? f.mn + " – " + f.mx : f.kind === "sel" ? f.o.length + " options" : "";
  const fps = f => f.path[f.path.length - 1] === "maxFrameRate";
  return html`<div class="capform">
    <table class="captbl"><thead><tr><th>Parameter</th><th>Value</th><th>Range</th></tr></thead>
    ${gnames.map(g => html`<tbody><tr class="cgh"><th colspan="3">${g}</th></tr>
      ${all.filter(f => f.grp === g).map(f => f.res ? html`<tr><td>Resolution</td><td>${resUi}</td><td class="s"></td></tr>` : html`<tr><td>${lab(f)}</td><td>${ctl(f)}</td><td class="s">${rng(f)}</td></tr>`)}</tbody>`)}
    </table>
    ${!all.length && html`<div class="s">No adjustable settings reported by this camera.</div>`}
    <div class="row"><button class="p" onClick=${save} disabled=${!Object.keys(vals).length}>Save</button> <span class="s">${msg}</span></div></div>`;
}

function VideoCfg() {
  const cams = useCams(), [cam, setCam] = useState(null), [st, setSt] = useState("01");
  const cur = cams.find(c => c.id === cam) || cams[0];
  if (!cur) return html`<div><h1>Video</h1><div class="s">Loading…</div></div>`;
  const u = "/ISAPI/Streaming/channels/" + cur.id + st;
  return html`<div><h1>Video</h1><div class="row"><${CamPick} cams=${cams} cam=${cur.id} setCam=${setCam}/>
    <label>Stream<select value=${st} onChange=${e => setSt(e.target.value)}><option value="01">Main stream</option><option value="02">Sub stream</option></select></label></div>
    <${CapForm} key=${u} url=${u} capUrl=${u + "/capabilities"} only=${["Video"]} skip=${["Video/vbrLowerCap"]} full=${true}/></div>`;
}
function AudioCfg() {
  const cams = useCams(), [cam, setCam] = useState(null);
  const cur = cams.find(c => c.id === cam) || cams[0];
  if (!cur) return html`<div><h1>Audio</h1><div class="s">Loading…</div></div>`;
  const u = "/ISAPI/Streaming/channels/" + cur.id + "01", t = "/ISAPI/System/TwoWayAudio/channels/" + cur.id;
  return html`<div><h1>Audio</h1><${CamPick} cams=${cams} cam=${cur.id} setCam=${setCam}/>
    <h3>Audio encoding</h3><${CapForm} key=${u} url=${u} capUrl=${u + "/capabilities"} only=${["Audio"]} full=${true}/>
    <h3>Two-way audio</h3><${CapForm} key=${t} url=${t} capUrl=${t + "/capabilities"} full=${true}/></div>`;
}
function DisplayCfg() {
  const cams = useCams(), [cam, setCam] = useState(null);
  const cur = cams.find(c => c.id === cam) || cams[0];
  if (!cur) return html`<div><h1>Display settings</h1><div class="s">Loading…</div></div>`;
  const u = "/ISAPI/Image/channels/" + cur.id;
  return html`<div><h1>Display settings</h1><${CamPick} cams=${cams} cam=${cur.id} setCam=${setCam}/>
    <div class="imgcfg"><div class="imgprev"><${Snap} cid=${cur.id}/><div class="s">Preview refreshes on reload.</div></div>
    <${CapForm} key=${u} url=${u} capUrl=${u + "/capabilities"} skip=${["Color/grayScale", "Color/grayScaleMode"]} full=${true}/></div></div>`;
}


const DSTYLES = ["YYYY-MM-DD", "MM-DD-YYYY", "DD-MM-YYYY", "CHR-YYYY-MM-DD", "CHR-MM-DD-YYYY", "CHR-DD-MM-YYYY"];
function OsdCfg() {
  const cams = useCams(), [cam, setCam] = useState(null), [sel, setSel] = useState("name");
  const cur = cams.find(c => c.id === cam) || cams[0];
  const [xml, setXml] = useState(null), [msg, setMsg] = useState(""), [o, setO] = useState(null), box = useRef(null);
  const url = cur ? "/ISAPI/System/Video/inputs/channels/" + cur.id + "/overlays" : null;
  useEffect(() => {
    if (!url) return;
    setXml(null); setO(null); setMsg("");
    api(url).then(t => {
      if (typeof t !== "string") { setMsg("Cannot read."); return; }
      const d = parseX(t), g = (n, k) => txt(n, k), dt = tagsOf(d, "DateTimeOverlay")[0], cn = tagsOf(d, "channelNameOverlay")[0];
      setXml(t);
      setO({W: +g(d, "normalizedScreenWidth") || 704, H: +g(d, "normalizedScreenHeight") || 576,
        name: {on: g(cn, "enabled") === "true", x: +g(cn, "positionX"), y: +g(cn, "positionY")},
        date: {on: g(dt, "enabled") === "true", x: +g(dt, "positionX"), y: +g(dt, "positionY"), ds: g(dt, "dateStyle"), ts: g(dt, "timeStyle"), wk: g(dt, "displayWeek") === "true"},
        txt: tagsOf(d, "TextOverlay").map(e => ({id: g(e, "id"), on: g(e, "enabled") === "true", x: +g(e, "positionX"), y: +g(e, "positionY"), t: g(e, "displayText")}))});
    }, e => setMsg("Cannot read: " + e.message));
  }, [url]);
  if (!cur) return html`<div><h1>OSD settings</h1><div class="s">Loading…</div></div>`;
  const items = o ? [["name", "Camera name", o.name], ["date", "Date / time", o.date]].concat(o.txt.map((t, i) => ["t" + i, "Text " + t.id, t])) : [];
  const upd = (k, patch) => setO(v => k === "name" ? {...v, name: {...v.name, ...patch}} : k === "date" ? {...v, date: {...v.date, ...patch}} : {...v, txt: v.txt.map((t, i) => "t" + i === k ? {...t, ...patch} : t)});
  const place = e => { const r = box.current.getBoundingClientRect(); upd(sel, {x: Math.round((e.clientX - r.left) / r.width * o.W), y: Math.round(o.H - (e.clientY - r.top) / r.height * o.H)}); };
  const save = async () => {
    const d = parseX(xml), set = (n, k, v) => { const e = tagsOf(n, k)[0]; if (e) e.textContent = v; };
    const dt = tagsOf(d, "DateTimeOverlay")[0], cn = tagsOf(d, "channelNameOverlay")[0];
    set(cn, "enabled", o.name.on); set(cn, "positionX", o.name.x); set(cn, "positionY", o.name.y);
    set(dt, "enabled", o.date.on); set(dt, "positionX", o.date.x); set(dt, "positionY", o.date.y); set(dt, "dateStyle", o.date.ds); set(dt, "timeStyle", o.date.ts); set(dt, "displayWeek", o.date.wk);
    tagsOf(d, "TextOverlay").forEach((e, i) => { const t = o.txt[i]; set(e, "enabled", t.on); set(e, "positionX", t.x); set(e, "positionY", t.y); set(e, "displayText", t.t); });
    try { await api(url, {method: "PUT", headers: XH, body: serX(d)}); setXml(serX(d)); setMsg("Saved."); } catch (x) { setMsg("Not saved: " + x.message); }
  };
  const cur_ = items.find(i => i[0] === sel) || items[0];
  return html`<div><h1>OSD settings</h1><${CamPick} cams=${cams} cam=${cur.id} setCam=${setCam}/>
    ${!o ? html`<div class="s">${msg || "Loading…"}</div>` : html`<div class="imgcfg"><div class="imgprev">
      <${Snap} cid=${cur.id} box=${box} onClick=${place}>${items.filter(i => i[2].on).map(([k, n, v]) => html`<span class=${"osdm " + (k === sel ? "on" : "")} style=${"left:" + (v.x / o.W * 100) + "%;bottom:" + (v.y / o.H * 100) + "%"} onClick=${e => { e.stopPropagation(); setSel(k); }}>${k === "name" ? n : k === "date" ? "date/time" : (v.t || n)}</span>`)}</${Snap}>
      <div class="s">Select an item on the right, then click the picture to move it (position = bottom-left corner of the text).</div></div>
    <div class="capform">${items.map(([k, n, v]) => html`<div class=${"card osdi " + (k === sel ? "sel" : "")} onClick=${() => setSel(k)}>
      <label class="chk"><input type="checkbox" checked=${v.on} onChange=${e => upd(k, {on: e.target.checked})}/> ${n}</label>
      ${k === "date" && html`<label>Date format<select value=${v.ds} onChange=${e => upd(k, {ds: e.target.value})}>${DSTYLES.map(x => html`<option value=${x}>${x}</option>`)}</select></label>
        <label>Time format<select value=${v.ts} onChange=${e => upd(k, {ts: e.target.value})}><option value="24hour">24 hour</option><option value="12hour">12 hour</option></select></label>
        <label class="chk"><input type="checkbox" checked=${v.wk} onChange=${e => upd(k, {wk: e.target.checked})}/> Display week day</label>`}
      ${k.startsWith("t") && html`<label>Text<input maxlength="44" value=${v.t} onInput=${e => upd(k, {t: e.target.value})}/></label>`}
      <div class="s">X <input class="num" type="number" min="0" max=${o.W} value=${v.x} onInput=${e => upd(k, {x: +e.target.value})}/> Y <input class="num" type="number" min="0" max=${o.H} value=${v.y} onInput=${e => upd(k, {y: +e.target.value})}/></div></div>`)}
      <div class="row"><button class="p" onClick=${save}>Save</button> <span class="s">${msg}</span></div></div></div>`}</div>`;
}

function PrivacyCfg() {
  const cams = useCams(), [cam, setCam] = useState(null);
  const cur = cams.find(c => c.id === cam) || cams[0];
  const [xml, setXml] = useState(null), [msg, setMsg] = useState(""), [rs, setRs] = useState([]), [drag, setDrag] = useState(null), [sz, setSz] = useState([704, 576]), box = useRef(null);
  const url = cur ? "/ISAPI/System/Video/inputs/channels/" + cur.id + "/privacyMask" : null;
  useEffect(() => {
    if (!url) return;
    setXml(null); setRs([]); setMsg("");
    api(url).then(t => {
      if (typeof t !== "string") { setMsg("Not supported by this camera."); return; }
      const d = parseX(t); setXml(t); setSz([+txt(d, "normalizedScreenWidth") || 704, +txt(d, "normalizedScreenHeight") || 576]);
      setRs(tagsOf(d, "PrivacyMaskRegion").map(r => { const p = tagsOf(r, "RegionCoordinates").map(c => [+txt(c, "positionX"), +txt(c, "positionY")]); const xs = p.map(a => a[0]), ys = p.map(a => a[1]); return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)]; }).filter(r => r[2] > r[0] && r[3] > r[1]));
    }, e => setMsg("Cannot read: " + e.message));
  }, [url]);
  if (!cur) return html`<div><h1>Privacy mask</h1><div class="s">Loading…</div></div>`;
  const pt = e => { const r = box.current.getBoundingClientRect(); return [Math.max(0, Math.min(sz[0], Math.round((e.clientX - r.left) / r.width * sz[0]))), Math.max(0, Math.min(sz[1], Math.round((e.clientY - r.top) / r.height * sz[1])))]; };
  const down = e => { if (rs.length >= 4) { setMsg("Maximum 4 areas."); return; } e.preventDefault(); const p = pt(e); setDrag([p[0], p[1], p[0], p[1]]); };
  const move = e => { if (drag) { const p = pt(e); setDrag([drag[0], drag[1], p[0], p[1]]); } };
  const up = () => { if (drag) { const r = [Math.min(drag[0], drag[2]), Math.min(drag[1], drag[3]), Math.max(drag[0], drag[2]), Math.max(drag[1], drag[3])]; if (r[2] - r[0] > 8 && r[3] - r[1] > 8) setRs(v => v.concat([r])); setDrag(null); } };
  const save = async () => {
    const items = rs.map((r, i) => "<PrivacyMaskRegion><id>" + (i + 1) + "</id><enabled>true</enabled><RegionCoordinatesList>" + [[r[0], r[1]], [r[2], r[1]], [r[2], r[3]], [r[0], r[3]]].map(p => "<RegionCoordinates><positionX>" + p[0] + "</positionX><positionY>" + p[1] + "</positionY></RegionCoordinates>").join("") + "</RegionCoordinatesList></PrivacyMaskRegion>");
    const b = '<?xml version="1.0" encoding="UTF-8"?><PrivacyMask version="2.0" xmlns="http://www.hikvision.com/ver20/XMLSchema"><enabled>' + (rs.length > 0) + '</enabled><normalizedScreenSize><normalizedScreenWidth>' + sz[0] + '</normalizedScreenWidth><normalizedScreenHeight>' + sz[1] + '</normalizedScreenHeight></normalizedScreenSize><PrivacyMaskRegionList size="4">' + items.join("") + "</PrivacyMaskRegionList></PrivacyMask>";
    try { await api(url, {method: "PUT", headers: XH, body: b}); setMsg("Saved."); } catch (x) { setMsg("Not saved: " + x.message); }
  };
  const all = drag ? rs.concat([[Math.min(drag[0], drag[2]), Math.min(drag[1], drag[3]), Math.max(drag[0], drag[2]), Math.max(drag[1], drag[3])]]) : rs;
  return html`<div><h1>Privacy mask</h1><${CamPick} cams=${cams} cam=${cur.id} setCam=${setCam}/>
    ${xml == null ? html`<div class="s">${msg || "Loading…"}</div>` : html`<div class="s">Drag on the picture to draw a masked area (up to 4). The camera blacks these areas out in every stream.</div>
    <div class="snap" ref=${box} onMouseDown=${down} onMouseMove=${move} onMouseUp=${up} onMouseLeave=${up}><img src=${"/ISAPI/Streaming/channels/" + cur.id + "01/picture?t=" + Date.now()} draggable="false"/>
      <svg viewBox=${"0 0 " + sz[0] + " " + sz[1]} preserveAspectRatio="none" class="shape">${all.map(r => html`<rect x=${r[0]} y=${r[1]} width=${r[2] - r[0]} height=${r[3] - r[1]}/>`)}</svg></div>
    <div class="row"><button onClick=${() => setRs(v => v.slice(0, -1))}>Undo area</button><button onClick=${() => setRs([])}>Clear</button><button class="p" onClick=${save}>Save</button> <span class="s">${msg}</span></div>`}</div>`;
}

const TABS = [["system", "System"], ["live", "Live"], ["intercom", "Intercom"], ["ptz", "PTZ"], ["playback", "Playback"], ["events", "Events"], ["faces", "Faces"], ["eventcfg", "Event settings"], ["manual", "Manual"]];
function Soon({name}) { return html`<div><h1>${name}</h1><div class="soon">This section is coming in the next releases.</div></div>`; }


// Intercom talk: mikrofon przegladarki -> G.711 u-law 8 kHz -> /poc/intercom/talk (POST base64) -> domofon
function ulaw(x) { const s = x < 0 ? 0x80 : 0; let m = Math.min(Math.abs(Math.round(x * 32767)), 32635) + 132, e = 7; for (let k = 0x4000; (m & k) === 0 && e > 0; k >>= 1) e--; return ~(s | (e << 4) | ((m >> (e + 3)) & 15)) & 255; }
function useTalk(cam) {
  const [on, setOn] = useState(false), [err, setErr] = useState(""), r = useRef(null);
  const post = (op, d) => api("/poc/intercom/talk", {method: "POST", body: JSON.stringify({cam, op, d})});
  const stop = async () => { const x = r.current; r.current = null; setOn(false); if (x) { x.node.disconnect(); x.ctx.close(); x.stream.getTracks().forEach(t => t.stop()); } try { await post("stop"); } catch (e) {} };
  const start = async () => {
    setErr("");
    try {
      if (!navigator.mediaDevices) throw new Error("Microphone needs HTTPS");
      const stream = await navigator.mediaDevices.getUserMedia({audio: {echoCancellation: true, noiseSuppression: true}});
      const R = await post("start"); if (!R.ok) throw new Error(R.error || "start failed");
      const ctx = new AudioContext(), src = ctx.createMediaStreamSource(stream), node = ctx.createScriptProcessor(4096, 1, 1);
      const ratio = ctx.sampleRate / 8000; let buf = [], pos = 0;
      node.onaudioprocess = ev => {
        const inp = ev.inputBuffer.getChannelData(0);
        for (; pos < inp.length; pos += ratio) buf.push(ulaw(inp[Math.floor(pos)]));
        pos -= inp.length;
        if (buf.length >= 1600) { const b = String.fromCharCode(...buf.splice(0, buf.length)); post("data", btoa(b)).catch(() => {}); }
      };
      src.connect(node); node.connect(ctx.destination); r.current = {ctx, node, stream}; setOn(true);
    } catch (e) { setErr(e.message || String(e)); stop(); }
  };
  useEffect(() => () => { if (r.current) stop(); }, []);
  return [on, err, () => on ? stop() : start()];
}
function TalkBtn({cam, onTalk}) {
  const [on, err, tog] = useTalk(cam);
  useEffect(() => { onTalk && onTalk(on); }, [on]);
  return html`<button class=${"chip" + (on ? " on" : "")} onClick=${tog} title="Speak through the door station (G.711µ)">${on ? "🔴 Stop talking" : "🎙️ Talk"}</button>${err && html`<span class="s"> ${err}</span>`}`;
}

function PtzPad({cam, presets = []}) {
  const [sp, setSp] = useState(50), [msg, setMsg] = useState("");
  const send = async b => { try { const r = await api("/poc/ptz", {method: "POST", body: JSON.stringify({cam, ...b})}); if (!r.ok) setMsg("Failed"); } catch (e) { setMsg(e.message); } };
  const hold = (pan, tilt) => ({onPointerDown: e => { e.preventDefault(); e.currentTarget.setPointerCapture && e.currentTarget.setPointerCapture(e.pointerId); setMsg(""); send({cmd: "move", pan, tilt, zoom: 0, duration: 8}); }, onPointerUp: () => send({cmd: "stop"}), onPointerCancel: () => send({cmd: "stop"})});
  return html`<div class="ptzpad" onClick=${e => e.stopPropagation()}>
    <button class="ib" ...${hold(0, sp)}>▲</button>
    <button class="ib" ...${hold(-sp, 0)}>◀</button>
    <button class="ib" onClick=${() => send({cmd: "stop"})}>■</button>
    <button class="ib" ...${hold(sp, 0)}>▶</button>
    <button class="ib" ...${hold(0, -sp)}>▼</button>
    <input type="range" min="10" max="100" value=${sp} onInput=${e => setSp(+e.target.value)} title="Speed"/>
    ${presets.length > 0 && html`<select onChange=${e => { e.target.value && send({cmd: "preset_goto", preset: +e.target.value}); e.target.value = ""; }}><option value="">Preset…</option>${presets.map(x => html`<option value=${x.id}>${x.name}</option>`)}</select>`}
    <span>${msg}</span></div>`;
}

function Ptz({me}) {
  const [d, err] = usePoll(["/poc/ptz"], 5000);
  const [msg, setMsg] = useState(""), [sp, setSp] = useState(50);
  const adm = me && me.level === "Administrator";
  const list = ((d["/poc/ptz"] || {}).ptz) || [];
  const act = async (body) => {
    try { const r = await api("/poc/ptz", {method: "POST", body: JSON.stringify(body)}); setMsg(r.ok ? "OK" : "Failed: " + JSON.stringify(r)); } catch (e) { setMsg("Error: " + e.message); }
    setTimeout(() => setMsg(""), 4000);
  };
  const mv = (pan, tilt) => act({cmd: "move", pan, tilt, zoom: 0});
  return html`<div><h1>PTZ</h1>
    ${err && html`<div class="soon">${err}</div>`}
    ${!list.length && !err && html`<div class="soon">No PTZ camera found.</div>`}
    ${list.map(c => html`<div class="card" style="margin-bottom:16px">
      <h2>${c.name}</h2>
      <div class="icview"><${Player} n=${c.id * 100 + 1} active=${true}/></div>
      ${adm && html`<div class="pbbar" style="margin-top:12px">
        <label>Speed <input type="range" min="10" max="100" value=${sp} onInput=${e => setSp(+e.target.value)}/> ${sp}</label>
        <button class="chip" onClick=${() => act({cam: c.id, cmd: "move", pan: 0, tilt: sp})}>▲</button>
        <button class="chip" onClick=${() => act({cam: c.id, cmd: "move", pan: -sp, tilt: 0})}>◀</button>
        <button class="chip" onClick=${() => act({cam: c.id, cmd: "stop"})}>■ Stop</button>
        <button class="chip" onClick=${() => act({cam: c.id, cmd: "move", pan: sp, tilt: 0})}>▶</button>
        <button class="chip" onClick=${() => act({cam: c.id, cmd: "move", pan: 0, tilt: -sp})}>▼</button>
        ${(c.presets || []).length > 0 && html`<select onChange=${e => e.target.value && act({cam: c.id, cmd: "preset_goto", preset: +e.target.value})}><option value="">Preset…</option>${c.presets.map(x => html`<option value=${x.id}>${x.name}</option>`)}</select>`}
        <button class="chip" onClick=${() => { const n = prompt("Save current position as preset number (1-255)?"); if (n) act({cam: c.id, cmd: "preset_set", preset: +n}); }}>Save preset</button>
        <span>${msg}</span>
      </div>`}
    </div>`)}
  </div>`;
}

const dn = (c, n) => (c.doorNames || {})[n] || "door " + n;
function Intercom({me}) {
  const [d, err] = usePoll(["/poc/intercom"], 3000);
  const [hist, setHist] = useState({}), [msg, setMsg] = useState(""), [talk, setTalk] = useState({});
  const adm = me && me.level === "Administrator";
  const list = ((d["/poc/intercom"] || {}).intercoms) || [];
  useEffect(() => { const ld = () => list.forEach(c => api("/poc/intercom/history?cam=" + c.id + "&n=40").then(h => setHist(x => ({...x, [c.id]: h})), () => {})); ld(); const i = setInterval(ld, 10000); return () => clearInterval(i); }, [list.map(c => c.id).join()]);
  const act = async (path, body, ask) => {
    if (ask && !confirm(ask)) return;
    try { const r = await api(path, {method: "POST", body: JSON.stringify(body)}); setMsg(r.ok ? "OK" : "Failed: " + JSON.stringify(r.resp || r)); } catch (e) { setMsg("Error: " + e.message); }
    setTimeout(() => setMsg(""), 5000);
  };
  const CALL = {idle: "Idle", ring: "Ringing", onCall: "In call", unknown: "Unknown"};
  const DOOR = {open: "Open", closed: "Closed", alwaysOpen: "Always open", unknown: "No sensor"};
  return html`<div><h1>Intercom</h1>
    ${err && html`<div class="soon">${err}</div>`}
    ${!list.length && !err && html`<div class="soon">No intercom added. Add a Hikvision door station (DS-KV…) as a camera.</div>`}
    ${list.map(c => html`<div class="card" style="margin-bottom:16px">
      <h2>${c.name || "Intercom"} <small>${c.device && c.device.model} · FW ${c.device && c.device.firmware}</small></h2>
      <div class="icview"><${Player} n=${c.id * 100 + 1} active=${true} audio=${!!talk[c.id]}/></div>
      <p><b>Call:</b> ${CALL[c.call] || c.call}${c.call === "ring" ? " 🔔" : ""} · <b>Network:</b> ${c.netStatus || "–"} · <b>SIP:</b> ${c.sipStatus || "–"} · <b>SD card:</b> ${c.TFCardStatus || "–"}</p>
      <p>${(c.doors || []).map(x => html`<span style="margin-right:16px"><b>${dn(c, x.no)}:</b> ${DOOR[x.state] || x.state}</span>`)} ${c.openDuration && html`<span>(lock open for ${c.openDuration} s)</span>`}</p>
      ${(c.inputs || []).length > 0 && html`<p>${c.inputs.map(x => html`<span style="margin-right:16px"><b>Input ${x.id}:</b> ${x.use}</span>`)}</p>`}
      ${adm && html`<div class="pbbar">
        ${(c.doors || []).filter(x => x.no === 1).map(x => html`<button class="chip" onClick=${() => act("/poc/intercom/door", {cam: c.id, door: x.no, cmd: "open"}, "Open " + dn(c, x.no) + "?")}>Open ${dn(c, x.no)}</button>`)}
        <button class="chip" onClick=${() => act("/poc/intercom/courier", {cam: c.id}, "Play courier message and open door 1?")}>Courier</button>
        <${TalkBtn} cam=${c.id} onTalk=${v => setTalk(t => t[c.id] === v ? t : {...t, [c.id]: v})}/>
        ${c.call !== "idle" && html`<button class="chip" onClick=${() => act("/poc/intercom/call", {cam: c.id, cmd: "answer"})}>Answer</button>
          <button class="chip" onClick=${() => act("/poc/intercom/call", {cam: c.id, cmd: "reject"})}>Reject</button>
          <button class="chip" onClick=${() => act("/poc/intercom/call", {cam: c.id, cmd: "hangUp"})}>Hang up</button>`}
        <span>${msg}</span></div>`}
      <details><summary><b>Device event log${hist[c.id] ? " (last " + Math.min(20, ((hist[c.id] || {}).items || []).length) + ")" : ""}</b></summary>
      <div class="evlist">${((hist[c.id] || {}).items || []).slice(0, 20).map(e => html`<div class="evrow"><span class="evt">${e.major}/${e.minor}</span><span class="evc">door ${e.door || "–"}</span><span class="evw">${(e.time || "").replace("T", " ").slice(0, 19)}</span><span class="evd">${e.host}</span></div>`)}</div></details>
    </div>`)}</div>`;
}

function Boundary({children}) {
  const [err] = useErrorBoundary(e => {
    console.error(e);
    try { if (!sessionStorage.getItem("nvrReloaded")) { sessionStorage.setItem("nvrReloaded", "1"); setTimeout(() => location.reload(), 50); } } catch (x) {}
  });
  if (!err) setTimeout(() => { try { sessionStorage.removeItem("nvrReloaded"); } catch (x) {} }, 3000);
  return err ? html`<div class="soon">UI error: ${String(err && err.message || err)}<br/>Reload the page (F5).</div>` : children;
}

const parseRoute = () => { const p = location.hash.slice(2).split("?")[0].split("/").map(x => { try { return decodeURIComponent(x); } catch { return x; } }); return [p[0] || "system", p.slice(1)]; };
const enc = encodeURIComponent;
function NavTree({tab, sub, me}) {
  const [q, setQ] = useState(""), [open, setOpen] = useState({});
  const [caps, setCaps] = useState({}), [cams, setCams] = useState([]);
  useEffect(() => { api("/poc/capabilities").then(setCaps, () => {}); api("/poc/status").then(s => setCams(s.cams || []), () => {}); }, []);
  const supported = cap => cams.some(c => c.enabled && (cap === "*" || cap === "vloss" || ((caps[String(c.id)] || {}).f || []).includes(cap)));
  const adm = me && me.level === "Administrator";
  const tree = [
    {k: "live", n: "Live", h: "#/live"}, {k: "intercom", n: "Intercom", h: "#/intercom"}, ...(supported("ptz") ? [{k: "ptz", n: "PTZ", h: "#/ptz"}] : []), {k: "playback", n: "Playback", h: "#/playback"}, {k: "events", n: "Events", h: "#/events", gap: 1},
    {k: "system", n: "System", kids: sysSubs(adm).map(([k, n]) => ({n, h: "#/system/" + k, on: tab === "system" && (sub[0] || "Overview") === k}))},
    {k: "cammgmt", n: "Camera management", act: ["video", "image", "eventcfg", "faces"].includes(tab) || (tab === "system" && (sub[0] === "Cameras" || sub[0] === "Schedule")), kids: [
      {n: "Cameras", h: "#/system/Cameras", on: tab === "system" && sub[0] === "Cameras"},
      {hd: "Video / Audio"}, ...[["Video", "video"], ["Audio", "audio"]].map(([n, h]) => ({n, ind: 1, grp: "Video / Audio", h: "#/video/" + h, on: tab === "video" && (sub[0] || "video") === h})),
      {hd: "Image"}, ...[["Display settings", "display"], ["OSD settings", "osd"], ["Privacy mask", "privacy"]].map(([n, h]) => ({n, ind: 1, grp: "Image", h: "#/image/" + h, on: tab === "image" && (sub[0] || "display") === h})),
      {hd: "Event settings"}, ...EVCFG.flatMap(([g, items]) => items.map(([n, c], i) => ({n, ind: 1, grp: "Event settings › " + g, h: "#/eventcfg/" + enc(g) + "/" + i, off: !supported(c),
        on: tab === "eventcfg" && (sub[0] || "Basic Event") === g && +(sub[1] || 0) === i}))),
      {n: "Faces", h: "#/faces", on: tab === "faces"},
      ...(adm ? [{n: "Recording schedule", h: "#/system/Schedule", on: tab === "system" && sub[0] === "Schedule"}] : [])]},
    {k: "manual", n: "Manual", h: "#/manual"},
  ];
  const f = q.trim().toLowerCase(), m = x => x.toLowerCase().includes(f);
  const rows = tree.map(t => {
    if (!t.kids) return (!f || m(t.n)) ? {t, kids: null} : null;
    const kids = f ? t.kids.filter(k => !k.hd && (m(k.n) || m(t.n) || (k.grp && m(k.grp)))) : t.kids;
    return !f || kids.length ? {t, kids} : null;
  }).filter(Boolean);
  const isOpen = t => f ? true : (open[t.k] !== undefined ? open[t.k] : (t.act != null ? t.act : tab === t.k));
  return html`<div class="nvtree"><input class="nvsearch" type="search" placeholder="Search menu…" value=${q} onInput=${e => setQ(e.target.value)}/>
    ${rows.map(({t, kids}) => !kids ? html`<a class=${"nvl " + (tab === t.k ? "on " : "") + (t.gap && !f ? "nvgap" : "")} href=${t.h}>${t.n}</a>` : html`<div class="nvg">
      <a class=${"nvl nvp " + ((t.act != null ? t.act : tab === t.k) ? "nvcur" : "")} href=${kids.length ? kids[0].h : "#/" + t.k} onClick=${e => { if ((t.act != null ? t.act : tab === t.k) && !f) { e.preventDefault(); setOpen({...open, [t.k]: !isOpen(t)}); } else setOpen({...open, [t.k]: true}); }}><span class="nvcar">${isOpen(t) ? "▾" : "▸"}</span> ${t.n}</a>
      ${isOpen(t) && kids.map(k => k.hd ? html`<div class="nvh">${k.hd}</div>` : html`<a class=${"nvk " + (k.ind ? "nvi " : "") + (k.on ? "on " : "") + (k.off ? "off" : "")} href=${k.h} title=${k.off ? "No camera supports this function" : ""}>${k.grp && f ? k.grp + " › " : ""}${k.n}</a>`)}</div>`)}
    ${f && !rows.length && html`<div class="s">No match.</div>`}</div>`;
}

function Shell({onLogout, me, onRelogin}) {
  const [[tab, sub], setR] = useState(parseRoute);
  useEffect(() => { const f = () => setR(parseRoute()); addEventListener("hashchange", f); return () => removeEventListener("hashchange", f); }, []);
  const name = (TABS.find(t => t[0] === tab) || TABS[0])[1];
  const ev = [sub[0] || "Basic Event", +(sub[1] || 0)];
  return html`<div class="shell">
    <nav class="side">
      <img src="/ui/logo.png" alt="CATvision"/>
      <${NavTree} tab=${tab} sub=${sub} me=${me}/>
      <div class="sp"></div>
      <a href="#/system" onClick=${async e => { e.preventDefault(); await api("/poc/logout", {method: "POST"}); onLogout(); }}>Log out</a>
    </nav>
    <main class="main"><${Boundary} key=${tab + "/" + sub.join("/")}>${tab === "system" ? html`<${Dashboard} me=${me} onRelogin=${onRelogin} sub=${sub[0]}/>` : tab === "live" ? html`<${Live}/>` : tab === "intercom" ? html`<${Intercom} me=${me}/>` : tab === "ptz" ? html`<${Ptz} me=${me}/>` : tab === "playback" ? html`<${Playback} key=${location.hash}/>` : tab === "events" ? html`<${Events}/>` : tab === "faces" ? html`<${Faces}/>` : tab === "eventcfg" ? html`<${EventCfg} sel=${ev}/>` : tab === "video" ? (sub[0] === "audio" ? html`<${AudioCfg}/>` : html`<${VideoCfg}/>`) : tab === "image" ? (sub[0] === "osd" ? html`<${OsdCfg}/>` : sub[0] === "privacy" ? html`<${PrivacyCfg}/>` : html`<${DisplayCfg}/>`) : tab === "manual" ? html`<${Manual} slug=${sub[0] || "home"}/>` : html`<${Soon} name=${name}/>`}</${Boundary}></main>
  </div>`;
}

function App() {
  const [me, setMe] = useState(undefined);
  const [setup, setSetup] = useState(false);
  const check = () => api("/poc/me").then(r => setMe(r.user ? r : null), () => setMe(null));
  useEffect(() => { api("/poc/setup").then(r => setSetup(!!r.needed), () => {}).then(check); }, []);
  if (me === undefined) return null;
  if (!me && setup) return html`<${Setup} onOk=${() => { setSetup(false); check(); }}/>`;
  return me ? html`<${Shell} me=${me} onRelogin=${() => setMe(null)} onLogout=${() => setMe(null)}/>` : html`<${Login} onOk=${check}/>`;
}
render(html`<${App}/>`, document.getElementById("app"));
