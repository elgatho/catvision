import {h, render} from "preact";
import {useState, useEffect, useRef, useErrorBoundary} from "preact/hooks";
import htm from "htm";
import {Manual} from "./manual.js";
import {Ic} from "./icons.js";
const html = htm.bind(h);

// ---------- theme ----------
const isDarkEffective = t => t === "dark" || (t !== "light" && typeof window !== "undefined" && window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches);
function applyTheme(t) {
  const root = document.documentElement;
  if (t === "dark" || t === "light") root.setAttribute("data-theme", t);
  else root.removeAttribute("data-theme");
}
const getSavedTheme = () => { try { return localStorage.getItem("cv.theme") || "auto"; } catch { return "auto"; } };
applyTheme(getSavedTheme());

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
const fmtDur = s => { s = Math.floor(s || 0); const d = Math.floor(s / 86400), hh = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60); return (d ? d + "d " : "") + hh + "h " + m + "m"; };
const hhmm = ts => new Date(ts * 1000).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"});
const ago = s => s < 90 ? Math.round(s) + " s ago" : s < 5400 ? Math.round(s / 60) + " min ago" : s < 172800 ? Math.round(s / 3600) + " h ago" : Math.round(s / 86400) + " d ago";
const EV = {vmd: "Motion", motion: "Motion", linedetection: "Line crossed", fielddetection: "Zone intrusion", tamperdetection: "Camera tampered", shelteralarm: "Camera covered",
  videoloss: "Signal lost", diskerror: "Disk problem", diskfull: "Disk full", regionEntrance: "Entered zone", regionExiting: "Left zone", PIR: "Body heat (PIR)", intercom: "Doorbell"};
const evName = t => EV[t] || String(t || "Event").replace(/([a-z])([A-Z])/g, "$1 $2").replace(/^./, c => c.toUpperCase());
const evKey = t => t === "vmd" ? "motion" : t;
const TARGET_TYPE_EVENTS = new Set(["vmd", "linedetection", "fielddetection", "regionentrance", "regionexiting"]);
const EVCOL = {motion: "#e08a00", PIR: "#8e44ad", linedetection: "#2e86de", fielddetection: "#c0392b", tamperdetection: "#d81b60", shelteralarm: "#d81b60",
  videoloss: "#7f8c8d", diskerror: "#6d4c41", diskfull: "#6d4c41", regionEntrance: "#16a085", regionExiting: "#27ae60", intercom: "#0d9488"};
const evCol = t => { t = evKey(t); if (EVCOL[t]) return EVCOL[t]; let h = 0; for (const ch of String(t)) h = (h * 31 + ch.charCodeAt(0)) % 360; return "hsl(" + h + ",60%,45%)"; };

function PageHead({title, sub, children}) {
  return html`<div class="page-hd">
    <div class="page-hd-left">
      <h1>${title}</h1>
      ${sub && html`<p class="page-sub">${sub}</p>`}
    </div>
    ${children && html`<div class="page-hd-acts">${children}</div>`}
  </div>`;
}

function Empty({icon = "info", title, text}) {
  return html`<div class="empty-state">
    <${Ic} name=${icon} size=${32}/>
    <b>${title}</b>
    ${text && html`<p>${text}</p>`}
  </div>`;
}

function useConfirm() {
  const [st, setSt] = useState(null);
  const ask = (title, text, okLabel = "Confirm", danger = false) => new Promise(res => setSt({title, text, okLabel, danger, res}));
  const close = v => { if (st) { st.res(v); setSt(null); } };
  const modal = st ? html`<div class="modal" onClick=${e => e.target === e.currentTarget && close(false)}>
    <div class="mbox" style="max-width:420px" role="dialog" aria-modal="true">
      <h3 style="margin-top:0">${st.title}</h3>
      <p class="s" style="font-size:14px;margin:8px 0 18px">${st.text}</p>
      <div class="row" style="justify-content:flex-end;margin-top:0">
        <button onClick=${() => close(false)}>Cancel</button>
        <button class=${st.danger ? "danger" : "p"} onClick=${() => close(true)}>${st.okLabel}</button>
      </div>
    </div>
  </div>` : null;
  return [ask, modal];
}

function BrandLogo({dark = false, height, theme}) {
  const isDark = dark || theme === "dark" || (theme !== "light" && typeof document !== "undefined" && (document.documentElement.getAttribute("data-theme") === "dark" ||
    (!document.documentElement.getAttribute("data-theme") && window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches)));
  return html`<img src=${isDark ? "/ui/logo-light.svg" : "/ui/logo.svg"} alt="CATvision" style=${height ? "height:" + height + "px;width:auto" : ""}/>`;
}

function AuthThemeBtn({theme, onToggle}) {
  const dk = isDarkEffective(theme);
  return html`<button type="button" class="auth-theme-btn" onClick=${onToggle} title="Switch light / dark theme">
    <${Ic} name=${dk ? "sun" : "moon"} size=${14}/> ${dk ? "Light" : "Dark"}
  </button>`;
}

function PwInput({value, onInput, autocomplete = "current-password", autofocus = false, placeholder = ""}) {
  const [show, setShow] = useState(false);
  return html`<div class="pw-wrap">
    <input type=${show ? "text" : "password"} value=${value} onInput=${onInput} autocomplete=${autocomplete} autofocus=${autofocus} placeholder=${placeholder}/>
    <button type="button" class="pw-eye" tabindex="-1" aria-label=${show ? "Hide password" : "Show password"} title=${show ? "Hide password" : "Show password"} onClick=${() => setShow(s => !s)}>
      <${Ic} name=${show ? "eyeOff" : "eye"} size=${17}/>
    </button>
  </div>`;
}

// ---------- login & setup ----------
function Login({onOk, theme, onToggleTheme}) {
  const [u, setU] = useState("admin"), [p, setP] = useState(""), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  const go = async e => {
    e.preventDefault(); setBusy(true); setErr("");
    try {
      await api("/poc/login", {method: "POST", body: JSON.stringify({user: u, password: p})});
      onOk();
    } catch (x) { setErr(x.code === 401 ? "Wrong user name or password. Please try again." : "Cannot reach the recorder. Check your connection."); }
    setBusy(false);
  };
  return html`<div class="auth-bg"><${AuthThemeBtn} theme=${theme} onToggle=${onToggleTheme}/><div class="login">
    <form class="card" onSubmit=${go}>
      <div class="login-brand">
        <${BrandLogo} height=${44} theme=${theme}/>
        <p class="login-tagline">Home Camera & Recorder System</p>
      </div>
      <label>User name<input value=${u} onInput=${e => setU(e.target.value)} autocomplete="username" placeholder="admin"/></label>
      <label>Password<${PwInput} value=${p} onInput=${e => setP(e.target.value)} autofocus=${true} placeholder="Enter your password"/></label>
      <div class="err">${err}</div>
      <button class="p full" disabled=${busy || !p}>${busy ? "Signing in…" : "Sign in"}</button>
      <div class="login-foot"><${Ic} name="lock" size=${13}/> Local access · Your recordings stay on your hardware</div>
    </form>
  </div></div>`;
}

function Setup({onOk, theme, onToggleTheme}) {
  const [u, setU] = useState("admin"), [p, setP] = useState(""), [p2, setP2] = useState(""), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  const bad = p.length < 8 ? "Use at least 8 characters." : p !== p2 ? "Passwords do not match." : "";
  const go = async e => {
    e.preventDefault(); setBusy(true); setErr("");
    try {
      await api("/poc/setup", {method: "POST", body: JSON.stringify({user: u, password: p})});
      onOk();
    } catch (x) { setErr(x.code === 409 ? "Already set up — reload the page." : x.code === 400 ? "Use 8–64 letters, numbers, or basic symbols and a simple user name." : "Cannot reach the recorder."); }
    setBusy(false);
  };
  return html`<div class="auth-bg"><${AuthThemeBtn} theme=${theme} onToggle=${onToggleTheme}/><div class="login">
    <form class="card" onSubmit=${go}>
      <div class="login-brand">
        <${BrandLogo} height=${44} theme=${theme}/>
        <p class="login-tagline">Welcome! Create your administrator account to get started.</p>
      </div>
      <label>User name<input value=${u} onInput=${e => setU(e.target.value)} autocomplete="username"/></label>
      <label>Password<${PwInput} value=${p} onInput=${e => setP(e.target.value)} autocomplete="new-password" autofocus=${true} placeholder="At least 8 characters"/></label>
      <label>Repeat password<${PwInput} value=${p2} onInput=${e => setP2(e.target.value)} autocomplete="new-password" placeholder="Type password again"/></label>
      <div class="err">${err || (p || p2 ? bad : "")}</div>
      <button class="p full" disabled=${busy || !u || !!bad}>${busy ? "Creating account…" : "Create account"}</button>
      <div class="login-foot"><${Ic} name="shield" size=${13}/> First-time setup · You can add cameras right after</div>
    </form>
  </div></div>`;
}

// ---------- polling ----------
function usePoll(paths, ms) {
  const [d, setD] = useState({});
  const [err, setErr] = useState(null);
  const [rev, setRev] = useState(0);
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
  }, [rev]);
  return [d, err, () => setRev(x => x + 1)];
}

function Bar({frac}) {
  const pct = Math.min(100, Math.max(0, (frac || 0) * 100));
  const cls = frac > 0.92 ? "crit" : frac > 0.78 ? "hi" : "";
  return html`<div class="bar"><i class=${cls} style=${"width:" + pct.toFixed(1) + "%"}></i></div>`;
}

// ---------- System: Overview ----------
function Overview({me}) {
  const [d, err] = usePoll(["/poc/status", "/poc/storage", "/poc/resources", "/poc/about", "/poc/auth"], 5000);
  const st = d["/poc/status"], sto = d["/poc/storage"], res = d["/poc/resources"], ab = d["/poc/about"], au = d["/poc/auth"] || {};
  if (!st) return html`<div class="soon">${err ? "Error: " + err : "Loading system overview…"}</div>`;
  const lastBy = {};
  for (const e of st.events || []) if (e[0] && !(e[0] in lastBy)) lastBy[e[0]] = e;
  const used = res && res.mem_total ? 1 - res.mem_avail / res.mem_total : null;
  const cpu = res ? Math.min(1, res.load[0] / Math.max(1, res.cpus)) : null;
  const sysEv = (st.events || []).filter(e => !e[0] && e[3] > Date.now() / 1000 - 600);
  const enabledCams = (st.cams || []).filter(c => c.enabled);
  const onlineCams = enabledCams.filter(c => c.events_age != null && c.events_age < 90 && !(au[c.id] && au[c.id].blocked));
  const badCams = enabledCams.filter(c => au[c.id] && au[c.id].blocked);
  const bannerState = sysEv.length || badCams.length ? "bad" : onlineCams.length < enabledCams.length ? "warn" : "ok";
  const bannerTitle = !enabledCams.length ? "No active cameras yet"
    : badCams.length ? badCams.length + " camera(s) need attention (login failed)"
    : sysEv.length ? "System alert active"
    : onlineCams.length < enabledCams.length ? onlineCams.length + " of " + enabledCams.length + " cameras are online"
    : "All systems running smoothly";
  const bannerSub = !enabledCams.length ? "Open Camera management to add your first camera."
    : onlineCams.length + " of " + enabledCams.length + " active cameras online · Recording & event monitoring active";

  return html`<div>
    <div class=${"status-banner " + bannerState}>
      <div class=${"card-icon " + bannerState}><${Ic} name=${bannerState === "ok" ? "check" : "alert"} size=${19}/></div>
      <div class="status-banner-txt">
        <b>${bannerTitle}</b>
        <span>${bannerSub}</span>
      </div>
      <a class="chip" href="#/live"><${Ic} name="video" size=${15}/> Open Live View</a>
    </div>

    ${sysEv.length > 0 && html`<div class="card" style="border-color:var(--bad);margin-bottom:16px">
      <div class="t" style="color:var(--bad)"><${Ic} name="alert" size=${16}/> Recent system alerts</div>
      <div>${sysEv.map(e => html`<span class="pill bad">${evName(e[1])} · ${hhmm(e[2])}</span>`)}</div>
    </div>`}

    <div class="grid">
      <div class="card card-hover">
        <div class="card-hd"><span class="s">Processor load</span><span class="card-icon"><${Ic} name="cpu" size=${17}/></span></div>
        <div class="big">${res ? res.load[0].toFixed(2) : "–"}</div>
        <div class="s">${res ? res.cpus + " CPU cores" : ""}</div>
        <${Bar} frac=${cpu || 0}/>
      </div>
      <div class="card card-hover">
        <div class="card-hd"><span class="s">Memory usage</span><span class="card-icon"><${Ic} name="mem" size=${17}/></span></div>
        <div class="big">${used != null ? Math.round(used * 100) + "%" : "–"}</div>
        <div class="s">${res ? fmtBytes(res.mem_total - res.mem_avail) + " of " + fmtBytes(res.mem_total) : ""}</div>
        <${Bar} frac=${used || 0}/>
      </div>
      <div class="card card-hover">
        <div class="card-hd"><span class="s">System uptime</span><span class="card-icon ok"><${Ic} name="clock" size=${17}/></span></div>
        <div class="big">${fmtDur(st.uptime)}</div>
        <div class="s">Recorder API up ${fmtDur(st.api_uptime)}</div>
      </div>
      <div class="card card-hover">
        <div class="card-hd"><span class="s">Software version</span><span class="card-icon"><${Ic} name="tag" size=${17}/></span></div>
        <div class="big">${ab ? ab.build : "–"}</div>
        <div class="s">${ab ? ab.serial + " · " + ab.cams + "/" + ab.max_cams + " cameras" : ""}</div>
      </div>
      ${(sto && sto.disks || []).map(k => {
        const frac = k.total ? (k.total - k.free) / k.total : 0;
        return html`<div class="card card-hover" key=${k.name}>
          <div class="card-hd">
            <span class="s" style="display:flex;align-items:center;gap:6px"><span class=${"dot " + (k.state === "ok" ? "ok" : "bad")}></span>Storage · ${k.name}</span>
            <span class=${"card-icon " + (k.state === "ok" ? (k.full ? "warn" : "ok") : "bad")}><${Ic} name="drive" size=${17}/></span>
          </div>
          <div class="big">${fmtBytes(k.total - k.free)}</div>
          <div class="s">of ${fmtBytes(k.total)} · ${fmtBytes(k.recordings)} video</div>
          <${Bar} frac=${frac}/>
          <div style="margin-top:6px">${k.state !== "ok" && html`<span class="pill bad">${k.reason}</span>`}${k.full && html`<span class="pill warn">Full</span>`}<span class="pill">${k.settings.property === "RW" ? "Read & Write" : "Read-only"}</span></div>
        </div>`;
      })}
    </div>

    <h2><a href="#/system/Cameras" class="hl"><${Ic} name="camera" size=${15}/> Cameras <${Ic} name="chevR" size=${15}/></a></h2>
    <div class="tbl-wrap"><table class="tbl">
      <thead><tr><th>Status</th><th>ID</th><th>Name</th><th>Address</th><th>Protocol</th><th>Model</th><th>Firmware</th><th>Last event</th><th>Saved video</th><th title="Automatic recording restarts in the last 24 hours (and last 1 hour)">Video restarts 24h</th></tr></thead>
      <tbody>
      ${st.cams.map(c => {
        const online = c.enabled && c.events_age != null && c.events_age < 90, blocked = au[c.id] && au[c.id].blocked, last = lastBy[c.id], sz = (sto && sto.cam_sizes || {})[c.id];
        return html`<tr key=${c.id}>
          <td><span class=${"pill " + (!c.enabled ? "" : blocked ? "bad" : online ? "ok" : "warn")} style="margin:0"><span class=${"dot " + (!c.enabled ? "" : blocked ? "bad" : online ? "ok" : "warn")}></span>${!c.enabled ? "Paused" : blocked ? "Login failed" : online ? "Online" : "Offline"}</span></td>
          <td>${c.id}</td>
          <td><b>${c.name || "Camera " + c.id}</b></td>
          <td>${c.ip ? html`<a href=${"http://" + c.ip + "/"} target="_blank" rel="noopener">${c.ip}</a>` : "–"}</td>
          <td><span class="pill" style="margin:0">${c.proto || "–"}</span></td>
          <td>${c.model || "–"}</td>
          <td>${c.firmware || "–"}</td>
          <td>${last ? evName(last[1]) + " · " + hhmm(last[2]) : "–"}</td>
          <td>${sz != null ? fmtBytes(sz) : "–"}</td>
          <td>${c.enabled ? (c.restarts || [0, 0])[0] + " (" + (c.restarts || [0, 0])[1] + " / 1h)" : "–"}</td>
        </tr>`;
      })}
      </tbody>
    </table></div>
  </div>`;
}

// ---------- Camera Management: Cameras list ----------
const FUNC_ICONS = {
  motion: ["🏃", "Motion detection"], tamper: ["🛡️", "Video tampering"], line: ["📏", "Line crossing"], field: ["🔲", "Intrusion (field detection)"],
  regionEntrance: ["➡️", "Region entrance"], regionExiting: ["⬅️", "Region exiting"], face: ["🙂", "Face detection"], pir: ["🔥", "PIR alarm"], scene: ["🎬", "Scene change"],
  audio: ["🔊", "Audio"], twoway: ["🎙️", "Two-way audio"], io: ["🔌", "Alarm I/O"], ptz: ["🕹️", "PTZ"], vehicle: ["🚗", "Vehicle detection"], behavior: ["🧠", "Behavior analysis (VCA)"], other: ["✨", "Other smart events"]
};

function CamList({me}) {
  const [d, err, reload] = usePoll(["/poc/status", "/poc/auth"], 5000);
  const [pop, setPop] = useState(false);
  const [edit, setEdit] = useState(null);
  const [cerr, setCerr] = useState("");
  const st = d["/poc/status"], au = d["/poc/auth"] || {}, adm = me && me.level === "Administrator";
  if (!st) return html`<div class="soon">${err ? "Error: " + err : "Loading cameras…"}</div>`;
  const lastBy = {};
  for (const e of st.events || []) if (e[0] && !(e[0] in lastBy)) lastBy[e[0]] = e;
  const toggle = async c => { setCerr(""); try { await api("/poc/camera/" + c.id + "/enabled", {method: "POST", body: c.enabled ? "0" : "1"}); reload(); } catch (e) { setCerr("Could not update camera: " + e.message); } };
  return html`<div>
    ${adm && html`<div class="row" style="margin-top:0;margin-bottom:14px">
      <button class="plus" onClick=${() => setPop(true)}><${Ic} name="plus" size=${16}/> Add camera</button>
      <span class="s">Manage connected cameras, check recording status, or discover new cameras on your network.</span>
    </div>`}
    ${cerr && html`<div class="err">${cerr}</div>`}
    <div class="tbl-wrap"><table class="tbl">
      <thead><tr><th>#</th><th>Camera</th><th>Address</th><th>Protocol</th><th>Status</th><th>Features</th><th>Last event</th>${adm && html`<th>Actions</th>`}</tr></thead>
      <tbody>
      ${st.cams.map(c => {
        const online = c.enabled && c.events_age != null && c.events_age < 90, blocked = au[c.id] && au[c.id].blocked, last = lastBy[c.id];
        return html`<tr key=${c.id}>
          <td>${c.id}</td>
          <td><b>${c.name || "Camera " + c.id}</b></td>
          <td>${c.ip || "–"}</td>
          <td><span class="pill" style="margin:0">${c.proto || "–"}</span></td>
          <td>
            ${!c.enabled ? html`<span class="pill" style="margin:0">Paused</span>` : blocked ? html`<span class="pill bad" style="margin:0">Login failed</span>` : online ? html`<span class="pill ok" style="margin:0"><span class="dot ok"></span>Online</span>` : html`<span class="pill warn" style="margin:0">Offline</span>`}
            ${c.enabled && c.rec_age != null && c.rec_age < 120 && html` <span class="pill teal" style="margin:0">Recording</span>`}
          </td>
          <td class="fi">${(c.funcs || []).filter(f => FUNC_ICONS[f]).map(f => html`<span key=${f} title=${FUNC_ICONS[f][1]}>${FUNC_ICONS[f][0]}</span>`)}</td>
          <td>${last ? evName(last[1]) + ", " + ago(Date.now() / 1000 - last[2]) : "–"}</td>
          ${adm && html`<td style="white-space:nowrap">
            <button class="sm" onClick=${() => setEdit(c.id)}><${Ic} name="edit" size=${13}/> Edit</button>
            ${" "}
            <button class="sm" onClick=${() => toggle(c)}>${c.enabled ? "Pause" : "Enable"}</button>
          </td>`}
        </tr>`;
      })}
      </tbody>
    </table></div>
    ${!st.cams.length && html`<div style="margin-top:14px"><${Empty} icon="camera" title="No cameras added yet" text="Click 'Add camera' above to connect your first camera."/></div>`}
    ${edit != null && html`<div class="modal" onClick=${e => e.target === e.currentTarget && setEdit(null)}><div class="mbox"><button class="x" onClick=${() => setEdit(null)} aria-label="Close"><${Ic} name="x" size=${16}/></button><${EditCamera} id=${edit} onDone=${() => { setEdit(null); reload(); }}/></div></div>`}
    ${pop && html`<div class="modal" onClick=${e => e.target === e.currentTarget && setPop(false)}><div class="mbox"><button class="x" onClick=${() => setPop(false)} aria-label="Close"><${Ic} name="x" size=${16}/></button><${AddCamera} onAdded=${reload}/></div></div>`}
  </div>`;
}

// ---------- System: Services ----------
function ServerSettings() {
  const [f, setF] = useState(null), [msg, setMsg] = useState("");
  useEffect(() => { api("/poc/server").then(setF, e => setMsg(e.message)); }, []);
  if (!f) return html`<div class="soon">${msg || "Loading settings…"}</div>`;
  const save = async () => { try { setF(await api("/poc/server", {method: "POST", body: JSON.stringify(f)})); setMsg("Saved. Reload live view pages (F5) to apply."); } catch (e) { setMsg("Failed: " + e.message); } };
  return html`<div class="card form-card"><div class="t"><${Ic} name="sliders" size=${17}/> Video streaming preferences</div>
    <label class="chk" style="display:flex;align-items:flex-start;margin-top:12px"><input type="checkbox" style="margin-top:3px" checked=${f.browser_native_passthrough} onChange=${e => setF({...f, browser_native_passthrough: e.target.checked})}/><span><b>Direct browser playback</b><br/><span class="s">Use the camera video format directly (H.264/H.265) without converting. Saves CPU and keeps best sharpness. Falls back automatically if a browser cannot play it.</span></span></label>
    <label class="chk" style="display:flex;align-items:flex-start;margin-top:14px"><input type="checkbox" style="margin-top:3px" checked=${f.sdk_h264_passthrough} onChange=${e => setF({...f, sdk_h264_passthrough: e.target.checked})}/><span><b>Direct H.264 for Hik-Connect / SDK (experimental)</b><br/><span class="s">Keep off unless testing. Default mode converts H.264 to H.265 for best compatibility with the Hik-Connect phone app.</span></span></label>
    <div class="row"><button class="p" onClick=${save}><${Ic} name="check" size=${15}/> Save settings</button><span class="s">${msg}</span></div>
  </div>`;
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
  return html`<div>
    <div class="evtabs">${subs.map(k => html`<a class=${sub === k ? "on" : ""} onClick=${() => setSub(k)}>${k}</a>`)}</div>
    ${sub === "Status" && html`<div class="grid">
      <div class="card"><div class="card-hd"><span class="t">Device</span><span class="card-icon"><${Ic} name="system" size=${17}/></span></div>
        ${ab ? html`<div class="s"><b>${ab.name}</b><br/>Serial: ${ab.serial}<br/>Build: ${ab.build} (${ab.built})<br/>Started: ${ab.started}<br/>Cameras: ${ab.cams} / ${ab.max_cams}</div>` : "…"}</div>
      <div class="card"><div class="card-hd"><span class="t">Runtime</span><span class="card-icon"><${Ic} name="cpu" size=${17}/></span></div>
        ${ab ? html`<div class="s">Python ${ab.python}<br/>ffmpeg ${ab.ffmpeg}<br/>Kernel ${ab.kernel}<br/>${ab.cpus} CPU cores</div>` : "…"}</div>
      <div class="card"><div class="card-hd"><span class="t">Background services</span><span class="card-icon ok"><${Ic} name="activity" size=${17}/></span></div>
        ${st && html`<div class="s">${(Array.isArray(st.services) ? st.services : Object.entries(st.services || {})).map(x => Array.isArray(x) ? html`<span class="pill ok" style="margin:2px 4px 2px 0">${x[0]}: ${x[1]}</span>` : html`<span class="pill">${JSON.stringify(x)}</span>`)}</div>`}</div>
      <div class="card"><div class="card-hd"><span class="t">Uptime</span><span class="card-icon ok"><${Ic} name="clock" size=${17}/></span></div>
        ${st && html`<div class="s">System: <b>${fmtDur(st.uptime)}</b><br/>Recorder API: <b>${fmtDur(st.api_uptime)}</b></div>`}</div>
    </div>`}
    ${sub === "Resources" && res && html`<div>
      <div class="card" style="margin-bottom:14px"><span class="s">Load average: <b>${res.load.map(x => x.toFixed(2)).join(" / ")}</b> · ${res.cpus} CPUs · Memory: <b>${fmtBytes(res.mem_total - res.mem_avail)}</b> of ${fmtBytes(res.mem_total)}</span></div>
      <div class="tbl-wrap"><table class="tbl">
        <thead><tr><th>Service</th><th>CPU</th><th>Memory used</th><th>Processes</th><th>Video workers</th></tr></thead>
        <tbody>${Object.entries(res.svc).map(([k, v]) => html`<tr key=${k}><td><b>${k}</b></td><td>${v.cpu != null ? v.cpu : "–"}</td><td>${v.rss != null ? fmtBytes(v.rss) : "–"}</td><td>${v.procs != null ? v.procs : "–"}</td><td>${v.ffmpeg != null ? v.ffmpeg : "–"}</td></tr>`)}</tbody>
      </table></div>
    </div>`}
    ${sub === "Logs" && html`<div>
      <div class="pb-card">
        <div class="pbbar">
          <select value=${svc} onChange=${e => setSvc(e.target.value)}><option value="">All services</option>${["aio", "relay", "api", "ws", "sdk", "recorder", "motion"].map(x => html`<option>${x}</option>`)}</select>
          <input style="min-width:200px;flex:1" placeholder="Filter log lines…" value=${q} onInput=${e => setQ(e.target.value)}/>
          <a class="btn" href="/poc/logs/export"><${Ic} name="download" size=${15}/> Export logs</a>
          <a class="btn p" href="/poc/logs/export?debug=1"><${Ic} name="download" size=${15}/> Export debug ZIP</a>
        </div>
      </div>
      <pre class="log">${log || "No matching log entries."}</pre>
      <p class="s" style="margin-top:10px">Need help troubleshooting? Download <b>Export debug ZIP</b> (passwords are automatically masked; it also contains the raw answers of your cameras and may take up to a minute) and share it with whoever set up your system, or <a href="https://github.com/elgatho/catvision/issues/new" target="_blank" rel="noopener">open a support request on GitHub</a>.</p>
    </div>`}
    ${sub === "Settings" && html`<${ServerSettings}/>`}
    ${sub === "Backup" && html`<${Backup}/>`}
  </div>`;
}

// ---------- System: SMTP, SSL, MQTT, NTP ----------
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
  if (!f) return html`<div class="soon">${msg || "Loading e-mail settings…"}</div>`;
  const set = k => e => setF({...f, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value});
  const xml = () => `<?xml version="1.0" encoding="UTF-8"?><mailingList version="2.0" xmlns="http://www.hikvision.com/ver20/XMLSchema"><mailing><id>1</id><sender><name>${esc(f.name)}</name><emailAddress>${esc(f.addr)}</emailAddress><smtp><enableAuthorization>${f.auth}</enableAuthorization><enableSSL>${f.ssl}</enableSSL><hostName>${esc(f.host)}</hostName><portNo>${esc(f.port)}</portNo><accountName>${esc(f.user)}</accountName>${f.password ? "<password>" + esc(f.password) + "</password>" : ""}</smtp></sender><receiverList>${f.to.split(/[,;\s]+/).filter(Boolean).map((a, i) => `<receiver><id>${i + 1}</id><name>${esc(a)}</name><emailAddress>${esc(a)}</emailAddress></receiver>`).join("")}</receiverList><attachment><snapshot><enabled>${f.snap}</enabled><interval>${esc(f.interval)}</interval></snapshot></attachment></mailing></mailingList>`;
  const save = async () => { try { await api("/ISAPI/System/Network/mailing", {method: "PUT", headers: {"Content-Type": "application/xml"}, body: xml()}); setMsg("Saved."); } catch (e) { setMsg("Not saved: " + e.message); } };
  const test = async () => { setMsg("Sending test e-mail…"); try { await api("/ISAPI/System/Network/mailing/test", {method: "POST", headers: {"Content-Type": "application/xml"}, body: xml()}); setMsg("Test e-mail sent."); } catch (e) { setMsg("Test failed: " + e.message); } };
  return html`<div class="card form-card">
    <div class="t"><${Ic} name="mail" size=${17}/> Alert e-mail server</div>
    <div class="grid-2" style="gap:12px;margin-top:8px">
      <label>Sender name<input value=${f.name} onInput=${set("name")} placeholder="CATvision NVR"/></label>
      <label>Sender address<input value=${f.addr} onInput=${set("addr")} placeholder="alerts@example.com"/></label>
      <label>Mail server address<input value=${f.host} onInput=${set("host")} placeholder="smtp.example.com"/></label>
      <label>Port<input value=${f.port} onInput=${set("port")} placeholder="587"/></label>
    </div>
    <div style="margin:6px 0">
      <label class="chk"><input type="checkbox" checked=${f.ssl} onChange=${set("ssl")}/> Use SSL / TLS encryption</label>
      <label class="chk"><input type="checkbox" checked=${f.auth} onChange=${set("auth")}/> Require login</label>
    </div>
    <div class="grid-2" style="gap:12px">
      <label>Account user<input value=${f.user} onInput=${set("user")}/></label>
      <label>Password (leave blank to keep)<${PwInput} value=${f.password} onInput=${set("password")} autocomplete="new-password"/></label>
    </div>
    <label>Recipients (comma separated)<input value=${f.to} onInput=${set("to")} placeholder="you@example.com"/></label>
    <div class="row">
      <label class="chk"><input type="checkbox" checked=${f.snap} onChange=${set("snap")}/> Attach camera snapshot</label>
      <label>Interval (s)<input class="num" value=${f.interval} onInput=${set("interval")}/></label>
    </div>
    <div class="row"><button class="p" onClick=${save}><${Ic} name="check" size=${15}/> Save</button><button onClick=${test}><${Ic} name="mail" size=${15}/> Send test e-mail</button><span class="s">${msg}</span></div>
  </div>`;
}

function Ssl() {
  const [i, setI] = useState(null), [msg, setMsg] = useState(""), [cert, setCert] = useState(""), [key, setKey] = useState("");
  const [red, setRed] = useState(false), [port, setPort] = useState("");
  const load = () => api("/poc/tls").then(x => { setI(x); setRed(!!x.redirect); setPort(String(x.port || "")); }, e => setMsg(e.message));
  useEffect(() => { load(); }, []);
  const file = (set) => e => { const r = new FileReader(); r.onload = () => set(String(r.result)); if (e.target.files[0]) r.readAsText(e.target.files[0]); };
  const post = async body => { try { const r = await api("/poc/tls", {method: "POST", body: JSON.stringify(body)}); setMsg(r.restarting ? "Saved. Restarting – reload in ~30 s (HTTPS port " + (body.port || (i && i.port)) + ")." : "Saved."); if (!r.restarting) load(); } catch (e) { setMsg("Not saved: " + e.message); } };
  if (!i) return html`<div class="soon">${msg || "Loading certificate info…"}</div>`;
  return html`<div>
    <div class="grid-2">
      <div class="card">
        <div class="card-hd"><span class="t">Active certificate</span><span class=${"card-icon " + (i.selfsigned ? "warn" : "ok")}><${Ic} name="shield" size=${17}/></span></div>
        <div class="s"><b>Issued to:</b> ${i.subject}<br/><b>Issued by:</b> ${i.issuer}<br/><b>Valid until:</b> ${i.not_after}<br/><b>Addresses:</b> ${i.san}</div>
        <div style="margin-top:8px"><span class=${"pill " + (i.selfsigned ? "warn" : "ok")}>${i.selfsigned ? "Self-signed certificate" : "Trusted CA certificate"}</span></div>
      </div>
      <div class="card">
        <div class="card-hd"><span class="t">Upload custom certificate</span><span class="card-icon"><${Ic} name="upload" size=${17}/></span></div>
        <label>Certificate file (.pem)<input type="file" onChange=${file(setCert)}/></label>
        <label>Private key file (.pem)<input type="file" onChange=${file(setKey)}/></label>
        <div class="row"><button class="p" disabled=${!cert || !key} onClick=${() => post({cert, key})}>Install & restart</button></div>
      </div>
      <div class="card">
        <div class="card-hd"><span class="t">Redirect HTTP to HTTPS</span><span class="card-icon"><${Ic} name="lock" size=${17}/></span></div>
        <label class="chk"><input type="checkbox" checked=${red} onChange=${e => setRed(e.target.checked)}/> Redirect browser traffic to HTTPS automatically</label>
        <label>Public HTTPS port<input value=${port} onInput=${e => setPort(e.target.value)}/></label>
        <p class="s">Used only for browser redirects. Camera/Home Assistant API clients are unaffected.</p>
        <div class="row"><button class="p" onClick=${() => post({redirect: red, port: +port})}>Save</button></div>
      </div>
    </div>
    ${msg && html`<p class="s" style="margin-top:12px">${msg}</p>`}
  </div>`;
}

function Mqtt() {
  const [f, setF] = useState(null), [msg, setMsg] = useState("");
  const load = () => api("/poc/mqtt").then(x => setF({...x, password: "", clear: false}), e => setMsg(e.message));
  useEffect(() => { load(); const t = setInterval(() => api("/poc/mqtt").then(x => setF(p => p && {...p, connected: x.connected, error: x.error}), () => {}), 5000); return () => clearInterval(t); }, []);
  if (!f) return html`<div class="soon">${msg || "Loading MQTT settings…"}</div>`;
  const set = k => e => setF({...f, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value});
  const body = () => JSON.stringify({host: f.host, port: +f.port || 1883, user: f.user, password: f.password, clear_password: f.clear});
  const save = async () => { try { await api("/poc/mqtt", {method: "POST", body: body()}); setMsg("Saved. Reconnecting…"); load(); } catch (e) { setMsg("Not saved: " + e.message); } };
  const test = async () => { setMsg("Testing connection…"); try { const r = await api("/poc/mqtt/test", {method: "POST", body: body()}); setMsg(r.ok ? "Connection successful." : "Failed: " + r.error); } catch (e) { setMsg("Test failed: " + e.message); } };
  const stCls = !f.host ? "" : f.connected ? "ok" : "bad";
  return html`<div class="card form-card">
    <div class="card-hd">
      <span class="t"><${Ic} name="mqtt" size=${17}/> Home Assistant connection</span>
      <span class=${"pill " + stCls} style="margin:0"><span class=${"dot " + stCls}></span>${!f.host ? "Disabled" : f.connected ? "Connected" : "Disconnected"}</span>
    </div>
    ${f.error && !f.connected && f.host && html`<div class="err">${f.error}</div>`}
    <div class="grid-2" style="gap:12px">
      <label>Server address (empty = off)<input value=${f.host} onInput=${set("host")} placeholder="192.168.1.10"/></label>
      <label>Port<input value=${f.port} onInput=${set("port")} placeholder="1883"/></label>
    </div>
    <label>Username<input value=${f.user} onInput=${set("user")} autocomplete="off"/></label>
    <label>Password ${f.password_set ? "(saved — leave empty to keep)" : ""}<${PwInput} value=${f.password} onInput=${set("password")} autocomplete="new-password"/></label>
    ${f.password_set && html`<label class="chk"><input type="checkbox" checked=${f.clear} onChange=${set("clear")}/> Remove saved password</label>`}
    <div class="row"><button class="p" onClick=${save}><${Ic} name="check" size=${15}/> Save</button><button onClick=${test}>Test connection</button><span class="s">${msg}</span></div>
    <p class="s" style="margin-top:10px">Entities appear automatically in Home Assistant under prefix <code>catvision/…</code>.</p>
  </div>`;
}

function Ntp() {
  const [f, setF] = useState(null), [msg, setMsg] = useState("");
  const load = () => api("/poc/ntp").then(setF, e => setMsg(e.message));
  useEffect(() => { load(); const t = setInterval(load, 5000); return () => clearInterval(t); }, []);
  if (!f) return html`<div class="soon">${msg || "Loading time server settings…"}</div>`;
  const post = async (url, b, m) => { try { setF(await api(url, {method: "POST", body: JSON.stringify(b)})); setMsg(m); } catch (e) { setMsg("Failed: " + e.message); } };
  const set = k => e => setF({...f, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value});
  const save = apply => post("/poc/ntp", {enabled: f.enabled, auto_cams: f.auto_cams, address: f.address, tz: f.tz, tz_cams: f.tz_cams, apply}, apply ? "Saved. Applying to all cameras…" : "Saved.");
  const stCls = !f.enabled ? "" : f.running ? "ok" : "bad";
  return html`<div>
    <div class="card form-card">
      <div class="card-hd">
        <span class="t"><${Ic} name="clock" size=${17}/> Automatic clock sync</span>
        <span class=${"pill " + stCls} style="margin:0"><span class=${"dot " + stCls}></span>${!f.enabled ? "Disabled" : f.running ? "Running (" + f.served + " req)" : "Stopped"}</span>
      </div>
      <label class="chk" style="display:flex"><input type="checkbox" checked=${f.enabled} onChange=${set("enabled")}/> Keep all camera clocks matched to this recorder</label>
      <label class="chk" style="display:flex"><input type="checkbox" checked=${f.auto_cams} onChange=${set("auto_cams")}/> Configure new cameras automatically</label>
      <label>NVR address sent to cameras (blank = auto-detect)<input value=${f.address} onInput=${set("address")}/></label>
      <label>Time zone<select value=${f.tz} onChange=${set("tz")}>${f.zones.map(z => html`<option value=${z}>${z}</option>`)}</select></label>
      <label class="chk" style="display:flex"><input type="checkbox" checked=${f.tz_cams} onChange=${set("tz_cams")}/> Sync this time zone to cameras</label>
      <div class="row"><button class="p" onClick=${() => save(false)}>Save</button><button onClick=${() => save(true)}>Save & apply to all cameras</button><span class="s">${msg}</span></div>
    </div>
    ${f.cams.length > 0 && html`<div class="tbl-wrap" style="margin-top:16px;max-width:720px"><table class="tbl"><thead><tr><th>Camera</th><th>Result</th><th>Time</th></tr></thead><tbody>${f.cams.map(c => html`<tr key=${c.id}><td><b>${c.name || c.id}</b></td><td><span class=${"pill " + (c.ok ? "ok" : "bad")} style="margin:0">${c.ok ? "OK" : "Error"}</span> ${c.msg}</td><td>${hhmm(c.ts)}</td></tr>`)}</tbody></table></div>`}
  </div>`;
}

// ---------- System router ----------
const sysSubs = adm => [["Overview", "Overview"], ["Services", "Services"]].concat(adm ? [["Storage", "Storage"], ["Holidays", "Holidays"], ["SMTP", "E-mail alerts"], ["MQTT", "Home Assistant"], ["NTP", "Clock sync"], ["SSL", "Secure access"], ["Users", "Users"]] : []);
const SYS_DESCS = {
  Overview: "Quick health check for your recorder, storage disks, and connected cameras.",
  Services: "System details, resource usage, live logs, video preferences, and backups.",
  Cameras: "Add, edit, pause, or remove cameras connected to CATvision.",
  Storage: "Control how much disk space and history is kept for each camera.",
  Schedule: "Choose when each camera records continuously or only on motion/events.",
  Holidays: "Define special dates that use the holiday recording schedule.",
  SMTP: "Send e-mail alerts with snapshots when important events occur.",
  MQTT: "Connect CATvision to Home Assistant using automatic MQTT discovery.",
  NTP: "Keep all camera clocks synchronized with this recorder.",
  SSL: "Manage your HTTPS certificate for secure browser and phone access.",
  Users: "Manage administrator and view-only family accounts."
};

function Dashboard({me, onRelogin, sub}) {
  const subs = sysSubs(me && me.level === "Administrator");
  const cur = subs.some(x => x[0] === sub) || sub === "Cameras" || (sub === "Schedule" && me && me.level === "Administrator") ? sub : "Overview";
  const title = cur === "Cameras" ? "Cameras" : cur === "Schedule" ? "Recording schedule" : (subs.find(x => x[0] === cur) || subs[0])[1];
  return html`<div>
    <${PageHead} title=${title} sub=${SYS_DESCS[cur]}/>
    <${Boundary} key=${cur}>${cur === "Overview" ? html`<${Overview} me=${me}/>` : cur === "Services" ? html`<${Services} me=${me}/>` : cur === "Cameras" ? html`<${CamList} me=${me}/>`
      : cur === "Storage" ? html`<${StorageMgmt}/>` : cur === "Schedule" ? html`<${RecSchedule}/>` : cur === "Holidays" ? html`<${Holidays}/>`
      : cur === "SMTP" ? html`<${Smtp}/>` : cur === "MQTT" ? html`<${Mqtt}/>` : cur === "NTP" ? html`<${Ntp}/>` : cur === "SSL" ? html`<${Ssl}/>` : html`<${Users} me=${me} onRelogin=${onRelogin}/>`}</${Boundary}>
  </div>`;
}

// ---------- Storage ----------
const gbs = x => (x / 1073741824).toFixed(1) + " GB";
function StorageMgmt() {
  const [ask, confirmModal] = useConfirm();
  const [S, setS] = useState(null), [msg, setMsg] = useState(""), [cams, setCams] = useState([]);
  const [dd, setDd] = useState({}), [cc, setCc] = useState({});
  const load = () => Promise.all([api("/poc/storage"), api("/poc/status")]).then(([st, sx]) => {
    setS(st); setCams(sx.cams || []);
    const d = {}; st.disks.forEach(x => { const q = x.settings || {}; d[x.name] = {property: q.property || "RW", loop: !!q.loop, keep_days: q.keep_days || 0, quota_gb: q.quota_gb || 0, min_free_gb: q.min_free_gb || 0}; }); setDd(d);
    const c = {}; (sx.cams || []).forEach(k => { const q = (st.cams || {})[k.id] || {}; c[k.id] = {disk: q.disk || "auto", keep: q.keep_days || "", cont: q.cont_hours || "", audio: !!q.audio}; }); setCc(c);
  }, e => setMsg("Cannot read: " + e.message));
  useEffect(() => { load(); const t = setInterval(() => api("/poc/storage").then(setS, () => {}), 10000); return () => clearInterval(t); }, []);
  const put = o => api("/poc/storage", {method: "PUT", headers: {"Content-Type": "application/json"}, body: JSON.stringify(o)});
  const save = async () => {
    try {
      for (const [n, v] of Object.entries(dd)) await put({disk: n, settings: {property: v.property, loop: v.loop, keep_days: +v.keep_days || 0, quota_gb: +v.quota_gb || 0, min_free_gb: +v.min_free_gb || 0}});
      for (const [id, v] of Object.entries(cc)) await put({cam: +id, disk: v.disk, keep_days: v.keep === "" ? null : +v.keep, cont_hours: v.cont === "" ? null : +v.cont, audio: v.audio});
      setMsg("Saved."); load();
    } catch (e) { setMsg("Save failed: " + e.message); }
  };
  const fmt = async d => {
    if (!(await ask("Format disk " + d.name + "?", "All NVR recordings on this disk (.mkv files in the cam* folders) will be permanently deleted" + (S.disks.length === 1 ? ", together with the event history" : "") + ". Other files are kept. This cannot be undone.", "Format disk", true))) return;
    try { await api("/ISAPI/ContentMgmt/Storage/hdd/" + d.id + "/format", {method: "PUT"}); setMsg("Formatting started."); setTimeout(load, 3000); } catch (e) { setMsg("Format failed: " + e.message); }
  };
  const adopt = async d => {
    if (!(await ask("Confirm disk " + d.name + "?", "Mark this disk as the expected recording disk for CATvision.", "Confirm disk"))) return;
    try { await api("/poc/storage/adopt?disk=" + encodeURIComponent(d.name), {method: "POST", body: ""}); setMsg("Confirmed."); load(); } catch (e) { setMsg("Failed: " + e.message); }
  };
  if (!S) return html`<div class="soon">${msg || "Loading storage info…"}</div>`;
  const sd = (n, k, v) => setDd(o => ({...o, [n]: {...o[n], [k]: v}}));
  return html`<div>
    <h2>Recording disks</h2>
    <div class="tbl-wrap"><table class="tbl"><thead><tr><th>#</th><th>Disk</th><th>Capacity</th><th>Free space</th><th>Recordings</th><th>Mode</th><th>Overwrite</th><th>Keep (days)</th><th>Quota (GB)</th><th>Min free (GB)</th><th>Status</th><th></th></tr></thead><tbody>
      ${S.disks.length === 0 && html`<tr><td colspan="12" class="s">No disks found under /disks/.</td></tr>`}
      ${S.disks.map(d => { const v = dd[d.name]; if (!v) return null; const used = d.total ? Math.round((d.total - d.free) * 100 / d.total) : 0;
        return html`<tr key=${d.name}><td>${d.id}</td><td title=${d.path}><b>${d.name}</b></td><td>${gbs(d.total)}</td><td>${gbs(d.free)} <span class="bar"><i class=${used > 90 ? "crit" : used > 78 ? "hi" : ""} style=${"width:" + used + "%"}></i></span></td><td>${gbs(d.recordings)}</td>
          <td><select value=${v.property} onChange=${e => sd(d.name, "property", e.target.value)}><option value="RW">Read & Write</option><option value="RO">Read-only</option></select></td>
          <td><input type="checkbox" checked=${v.loop} onChange=${e => sd(d.name, "loop", e.target.checked)}/></td>
          <td><input class="num" type="number" min="0" step="0.5" value=${v.keep_days} onInput=${e => sd(d.name, "keep_days", e.target.value)}/></td>
          <td><input class="num" type="number" min="0" value=${v.quota_gb} onInput=${e => sd(d.name, "quota_gb", e.target.value)}/></td>
          <td><input class="num" type="number" min="0" step="0.5" value=${v.min_free_gb} onInput=${e => sd(d.name, "min_free_gb", e.target.value)}/></td>
          <td>${d.formatting ? html`<span class="pill warn" style="margin:0">Formatting</span>` : d.state && d.state !== "ok" ? html`<span class="pill bad" style="margin:0" title=${d.reason || ""}>${d.state}</span>` : d.full ? html`<span class="pill warn" style="margin:0">Full</span>` : html`<span class="pill ok" style="margin:0">OK</span>`}</td>
          <td>${d.state && d.state !== "ok" && html`<button class="sm" title="Confirm this disk is the intended replacement recording disk" onClick=${() => adopt(d)}>Confirm disk</button> `}<button class="sm danger" onClick=${() => fmt(d)}>Format</button></td></tr>`; })}
    </tbody></table></div>
    <p class="s" style="margin-top:8px">With <b>Overwrite</b> enabled, the oldest video is automatically removed when a disk fills up. Set 0 for no age or quota limit.</p>

    <h2>Per-camera retention</h2>
    <div class="tbl-wrap"><table class="tbl"><thead><tr><th>Camera</th><th>Assigned disk</th><th>Keep (days, blank = disk default)</th><th>Full continuous (hours, 0 = off)</th><th>Audio recording</th></tr></thead><tbody>
      ${cams.map(k => cc[k.id] && html`<tr key=${k.id}><td><b>${k.name || "Camera " + k.id}</b> <span class="s">#${k.id}</span></td>
        <td><select value=${cc[k.id].disk} onChange=${e => setCc(o => ({...o, [k.id]: {...o[k.id], disk: e.target.value}}))}><option value="auto">Auto</option>${S.disks.map(d => html`<option value=${d.name}>${d.name}</option>`)}</select></td>
        <td><input class="num" type="number" min="0" step="0.5" value=${cc[k.id].keep} onInput=${e => setCc(o => ({...o, [k.id]: {...o[k.id], keep: e.target.value}}))}/></td>
        <td><input class="num" type="number" min="0" step="1" value=${cc[k.id].cont} onInput=${e => setCc(o => ({...o, [k.id]: {...o[k.id], cont: e.target.value}}))}/></td>
        <td><label class="chk"><input type="checkbox" checked=${cc[k.id].audio} onChange=${e => setCc(o => ({...o, [k.id]: {...o[k.id], audio: e.target.checked}}))}/> Record audio</label></td></tr>`)}
    </tbody></table></div>
    <div class="row"><button class="p" onClick=${save}><${Ic} name="check" size=${15}/> Save storage settings</button> <span class="s">${msg}</span></div>
    ${confirmModal}
  </div>`;
}

// ---------- Recording schedule ----------
const REC_MODES = [["CMR", "Continuous"], ["MOTION", "Motion only"], ["ALARM", "Alarm only"], ["EDR", "Either motion or alarm"], ["ALARMANDMOTION", "Both motion and alarm"], ["AllEvent", "Any event"]];
const WEEK = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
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
  return html`<div>
    <div class="pb-card">
      <div class="pbbar">
        <select value=${cid || ""} onChange=${e => setCid(+e.target.value)}>${cams.map(c => html`<option value=${c.id}>${c.name || "Camera " + c.id}</option>`)}</select>
        <select value=${sub} onChange=${e => setSub(e.target.value)}><option value="01">Main stream (high quality)</option><option value="02">Sub stream (lighter)</option></select>
      </div>
    </div>
    ${!st ? html`<div class="soon">${msg || "Loading schedule…"}</div>` : html`<div class="card">
      <div class="row" style="margin-top:0;margin-bottom:14px">
        <label class="chk"><input type="checkbox" checked=${st.enable} onChange=${e => setSt({...st, enable: e.target.checked})}/> Enable recording</label>
        <label class="chk"><input type="checkbox" checked=${st.audio} onChange=${e => setSt({...st, audio: e.target.checked})}/> Record audio</label>
        <label>Pre-record <select value=${st.pre} onChange=${e => setSt({...st, pre: e.target.value})}>${["0", "5", "10", "15", "20", "25", "30"].map(v => html`<option>${v}</option>`)}</select> s</label>
        <label>Post-record <select value=${st.post} onChange=${e => setSt({...st, post: e.target.value})}>${["5", "10", "30", "60", "120", "300", "600"].map(v => html`<option>${v}</option>`)}</select> s</label>
      </div>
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
        ${!st.hol.length && html`<span class="s">Empty = recorded like a normal day</span>`}</div></div>
      <div class="s sleg" style="margin-top:10px"><i class="sc"></i> Continuous <i class="se"></i> Event / motion only</div>
      <div class="row">
        <button onClick=${() => setSt({...st, days: st.days.map(() => [["00:00", "24:00", "CMR"]])})}>Set continuous all week</button>
        <button class="p" onClick=${() => doSave(false)}><${Ic} name="check" size=${15}/> Save</button>
        <button onClick=${() => confirm("Apply this schedule to the " + (sub === "01" ? "main" : "sub") + " stream of ALL active cameras?") && doSave(true)}>Apply to all cameras</button>
        <span class="s">${msg}</span>
      </div>
    </div>`}
  </div>`;
}

// ---------- Holidays ----------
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
  if (!list) return html`<div class="soon">${msg || "Loading holidays…"}</div>`;
  const mSel = (v, f) => html`<select value=${v} onChange=${e => f(+e.target.value)}>${MONTHS.map((m, i) => html`<option value=${i + 1}>${m}</option>`)}</select>`;
  return html`<div>
    <div class="tbl-wrap"><table class="tbl"><thead><tr><th>On</th><th>Name</th><th>Type</th><th>Start</th><th>End</th><th></th></tr></thead><tbody>
      ${list.length === 0 && html`<tr><td colspan="6" class="s">No holidays defined yet.</td></tr>`}
      ${list.map((h, i) => html`<tr key=${i}><td><input type="checkbox" checked=${h.on} onChange=${e => upd(i, "on", e.target.checked)}/></td>
        <td>${h.raw ? h.name : html`<input style="margin:0;min-width:140px" value=${h.name} maxlength="32" onInput=${e => upd(i, "name", e.target.value)}/>`}</td>
        <td><span class="pill" style="margin:0">${h.mode === "date" ? "By date" : h.mode === "month" ? "By month" : "By week"}</span></td>
        ${h.mode === "date" ? html`<td><input style="margin:0" type="date" value=${h.a} onInput=${e => upd(i, "a", e.target.value)}/></td><td><input style="margin:0" type="date" value=${h.b} onInput=${e => upd(i, "b", e.target.value)}/></td>`
          : h.mode === "month" ? html`<td>${mSel(h.am, v => upd(i, "am", v))} <input class="num" type="number" min="1" max="31" value=${h.ad} onInput=${e => upd(i, "ad", +e.target.value)}/></td><td>${mSel(h.bm, v => upd(i, "bm", v))} <input class="num" type="number" min="1" max="31" value=${h.bd} onInput=${e => upd(i, "bd", +e.target.value)}/></td>`
          : html`<td colspan="2" class="s">Week-based entry (kept unchanged)</td>`}
        <td><a class="x" onClick=${() => setList(l => l.filter((_, j) => j !== i))}>✕</a></td></tr>`)}
    </tbody></table></div>
    <div class="row">${list.length < 32 && html`<button onClick=${() => { const t = new Date().toISOString().slice(0, 10); setList(l => l.concat([{on: true, name: "Holiday " + (l.length + 1), mode: "date", a: t, b: t, raw: null}])); }}><${Ic} name="plus" size=${14}/> Add by date</button>
      <button onClick=${() => setList(l => l.concat([{on: true, name: "Holiday " + (l.length + 1), mode: "month", am: 1, ad: 1, bm: 1, bd: 1, raw: null}]))}><${Ic} name="plus" size=${14}/> Add by month</button>`}
      <button class="p" onClick=${doSave}><${Ic} name="check" size=${15}/> Save</button> <span class="s">${msg}</span></div>
  </div>`;
}

// ---------- Users ----------
function Users({me, onRelogin}) {
  const [list, setList] = useState([]);
  const [msg, setMsg] = useState("");
  const [pw, setPw] = useState(""), [vn, setVn] = useState("viewer"), [vp, setVp] = useState("");
  const load = () => api("/poc/users").then(r => setList(Array.isArray(r) ? r : (r && r.users) || []), () => {});
  useEffect(() => { load(); }, []);
  const put = async (name, password) => {
    try { await api("/poc/users/" + encodeURIComponent(name), {method: "PUT", body: JSON.stringify({password})}); setMsg("Saved."); load(); return true; }
    catch (x) { setMsg("Not saved (password must be 8–64 letters, numbers, or basic symbols)."); return false; }
  };
  const viewer = list.find(u => u.level === "Viewer");
  return html`<div>
    <div class="grid-2">
      <div class="card">
        <div class="card-hd"><span class="t">Administrator</span><span class="pill teal" style="margin:0">${me.user}</span></div>
        <label>New password<${PwInput} value=${pw} onInput=${e => setPw(e.target.value)} autocomplete="new-password" placeholder="At least 8 characters"/></label>
        <div class="row"><button class="p" disabled=${pw.length < 8} onClick=${async () => { if (await put(me.user, pw)) { setPw(""); onRelogin(); } }}>Change password</button></div>
        <p class="s" style="margin-top:10px">Remember to update the password in Home Assistant or Hik-Connect after changing it here.</p>
      </div>
      <div class="card">
        <div class="card-hd"><span class="t">Family / viewer account</span>${viewer ? html`<span class="pill ok" style="margin:0">${viewer.name}</span>` : html`<span class="pill" style="margin:0">Not set</span>`}</div>
        <p class="s">Can watch live cameras and playback recordings, without changing settings.</p>
        <label>User name<input value=${vn} onInput=${e => setVn(e.target.value)}/></label>
        <label>Password<${PwInput} value=${vp} onInput=${e => setVp(e.target.value)} autocomplete="new-password" placeholder="At least 8 characters"/></label>
        <div class="row">
          <button class="p" disabled=${vp.length < 8 || !vn} onClick=${async () => { if (await put(vn, vp)) setVp(""); }}>${viewer ? "Update viewer" : "Create viewer"}</button>
          ${viewer && html`<button class="danger" onClick=${async () => { await api("/poc/users/" + encodeURIComponent(viewer.name), {method: "DELETE"}); setMsg("Viewer account removed."); load(); }}>Remove</button>`}
        </div>
      </div>
    </div>
    ${msg && html`<p class="s" style="margin-top:12px">${msg}</p>`}
  </div>`;
}

// ---------- Add / Edit camera ----------
function AddIsapi({onAdded}) {
  const [f, setF] = useState({host: "", port: "80", rtsp_port: "554", user: "admin", pass: "", name: ""});
  const [r, setR] = useState(null), [msg, setMsg] = useState(""), [busy, setBusy] = useState(false);
  const set = k => e => { setF({...f, [k]: e.target.value}); setR(null); };
  const go = async path => {
    setBusy(true); setMsg("");
    try { const x = await api(path, {method: "POST", body: JSON.stringify(f)}); setR(x); if (path.endsWith("/add")) { setMsg("Camera added as channel " + x.id + "."); onAdded && onAdded(); } }
    catch (e) { setR(null); setMsg("Could not connect: " + (e.message || e)); }
    setBusy(false);
  };
  return html`<div>
    <p class="s" style="margin-top:0">Enter the camera's address and password from the label or setup app.</p>
    <div class="grid-2" style="gap:10px">
      <label>Camera address (IP)<input value=${f.host} onInput=${set("host")} placeholder="192.168.1.50"/></label>
      <label>Friendly name<input value=${f.name} onInput=${set("name")} placeholder="Front door"/></label>
      <label>Username<input value=${f.user} onInput=${set("user")} autocomplete="off"/></label>
      <label>Password<${PwInput} value=${f.pass} onInput=${set("pass")} autocomplete="new-password"/></label>
    </div>
    <details class="adv-ports"><summary>Advanced port settings (defaults work for most cameras)</summary>
      <div class="grid-2" style="gap:10px;margin-top:6px">
        <label>Web (ISAPI) port<input value=${f.port} onInput=${set("port")}/></label>
        <label>Video (RTSP) port<input value=${f.rtsp_port} onInput=${set("rtsp_port")}/></label>
      </div>
    </details>
    <div class="row">
      <button disabled=${busy || !f.host} onClick=${() => go("/poc/isapi/probe")}>${busy ? "Checking…" : "Detect camera"}</button>
      ${r && html`<button class="p" disabled=${busy} onClick=${() => go("/poc/isapi/add")}>Add camera</button>`}
    </div>
    ${r && html`<p class="msg-ok" style="margin-top:8px">Found: ${r.info.model} (firmware ${r.info.firmware})</p>`}
    ${msg && html`<p class="s" style="margin-top:6px">${msg}</p>`}
  </div>`;
}

function EditCamera({id, onDone}) {
  const [ask, confirmModal] = useConfirm();
  const [f, setF] = useState(null), [msg, setMsg] = useState(""), [busy, setBusy] = useState(false), [hasPw, setHasPw] = useState(false);
  useEffect(() => { api("/poc/camera/" + id).then(x => { setHasPw(x.has_password); setF({name: x.name || "", ip: x.ip || "", port: String(x.port || 554), user: x.user || "", password: "", rtsp_main: x.rtsp_main || "", rtsp_sub: x.rtsp_sub || "", proto: x.proto || ""}); }).catch(e => setMsg("Failed: " + (e.message || e))); }, [id]);
  if (!f) return html`<div class="soon">${msg || "Loading camera…"}</div>`;
  const set = k => e => setF({...f, [k]: e.target.value});
  const save = async () => { setBusy(true); setMsg(""); try { await api("/poc/camera/" + id + "/edit", {method: "POST", body: JSON.stringify(f)}); onDone(); } catch (e) { setMsg("Failed: " + (e.message || e)); setBusy(false); } };
  const del = async () => {
    if (!(await ask("Delete \"" + f.name + "\"?", "All recordings, snapshots, and events from this camera will be permanently removed. This cannot be undone.", "Delete camera", true))) return;
    setBusy(true); setMsg("");
    try { await api("/poc/camera/" + id, {method: "DELETE"}); onDone(); } catch (e) { setMsg("Failed: " + (e.message || e)); setBusy(false); }
  };
  const custom = (f.proto || "").startsWith("CUSTOM:") || f.rtsp_main || f.rtsp_sub;
  return html`<div>
    <h3 style="margin-top:0">Edit camera #${id}</h3>
    <div class="grid-2" style="gap:10px">
      <label>Name<input value=${f.name} onInput=${set("name")}/></label>
      <label>IP address<input value=${f.ip} onInput=${set("ip")}/></label>
      <label>Port<input value=${f.port} onInput=${set("port")}/></label>
      <label>Username<input value=${f.user} onInput=${set("user")}/></label>
    </div>
    <label>Password<${PwInput} placeholder=${hasPw ? "Leave empty to keep unchanged" : ""} value=${f.password} onInput=${set("password")} autocomplete="new-password"/></label>
    ${custom && html`<label>RTSP main stream<input value=${f.rtsp_main} onInput=${set("rtsp_main")}/></label><label>RTSP sub stream<input value=${f.rtsp_sub} onInput=${set("rtsp_sub")}/></label>`}
    <div class="row" style="margin-top:16px">
      <button class="p" disabled=${busy} onClick=${save}><${Ic} name="check" size=${15}/> Save changes</button>
      <span style="flex:1"></span>
      <button class="danger" disabled=${busy} onClick=${del}><${Ic} name="trash" size=${14}/> Delete camera</button>
    </div>
    ${msg && html`<div class="err" style="margin-top:8px">${msg}</div>`}
    ${confirmModal}
  </div>`;
}

function AddSadp({onAdded}) {
  const [timeout, setTimeoutVal] = useState("5");
  const [devs, setDevs] = useState([]), [msg, setMsg] = useState(""), [busy, setBusy] = useState(false);
  const [sel, setSel] = useState(null), [mode, setMode] = useState("add");
  const [f, setF] = useState({name: "", user: "admin", pass: "", rtsp_port: "554", ip: "", mask: "255.255.255.0", gateway: "", port: "8000", dhcp: false});
  const scan = async () => {
    setBusy(true); setMsg("Searching your home network for cameras…"); setSel(null);
    try {
      const x = await api("/poc/sadp/scan", {method: "POST", body: JSON.stringify({timeout: +timeout || 5})});
      setDevs(x.devices || []);
      setMsg((x.devices || []).length ? "Found " + x.devices.length + " camera(s)." : "No cameras found. Make sure they are plugged in and on the same router/Wi-Fi.");
    } catch (e) { setMsg("Search failed: " + (e.message || e)); }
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
      setMsg("Camera added as channel " + x.id + "."); setSel(null); onAdded && onAdded(); scan();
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
    <p class="s" style="margin-top:0">Find cameras connected to the same home router or Wi-Fi automatically.</p>
    <div class="row" style="margin-top:0">
      <button class="p" disabled=${busy} onClick=${scan}>${busy ? "Searching…" : "Search my network"}</button>
      <label style="margin:0">Wait (s) <input class="num" value=${timeout} onInput=${e => setTimeoutVal(e.target.value)}/></label>
    </div>
    ${devs.length > 0 && html`<div class="tbl-wrap" style="margin-top:12px"><table class="tbl">
      <thead><tr><th>Camera / Model</th><th>Address</th><th>Status</th><th></th></tr></thead>
      <tbody>${devs.map(d => html`<tr key=${d.mac}>
        <td title=${"MAC " + d.mac + " · Ports " + d.http_port + "/" + d.command_port}><b>${d.device_description || d.device_type || "Camera"}</b>${d.serial ? html`<div class="s">${d.serial}</div>` : ""}</td>
        <td>${d.ip}</td>
        <td>${d.state}${d.dhcp ? " (auto IP)" : ""}</td>
        <td style="white-space:nowrap">
          ${d.added ? html`<span class="pill ok" style="margin:0">Added (#${d.cam_id})</span> ` : html`<button class="sm p" disabled=${busy} onClick=${() => open(d, "add")}>Add</button> `}
          <button class="sm" disabled=${busy} onClick=${() => open(d, d.activated ? "net" : "activate")}>${d.activated ? "Network" : "Set password"}</button>
        </td>
      </tr>`)}</tbody>
    </table></div>`}
    ${sel && mode === "add" && html`<div class="card" style="margin-top:12px">
      <div class="t">Add ${sel.ip}</div>
      <label>Friendly name<input value=${f.name} onInput=${set("name")}/></label>
      <label>Username<input value=${f.user} onInput=${set("user")} autocomplete="off"/></label>
      <label>Password<${PwInput} value=${f.pass} onInput=${set("pass")} autocomplete="new-password"/></label>
      <details class="adv-ports"><summary>Advanced port settings</summary>
        <label>Video (RTSP) port<input value=${f.rtsp_port} onInput=${set("rtsp_port")}/></label>
      </details>
      <div class="row"><button class="p" disabled=${busy} onClick=${add}>Add camera</button><button disabled=${busy} onClick=${() => setSel(null)}>Cancel</button></div>
    </div>`}
    ${sel && mode === "activate" && html`<div class="card" style="margin-top:12px">
      <div class="t">Activate ${sel.ip} <span class="s">(${sel.mac})</span></div>
      <label>New device password<${PwInput} value=${f.pass} onInput=${set("pass")} autocomplete="new-password"/></label>
      <div class="row"><button class="p" disabled=${busy || !f.pass} onClick=${() => runCmd("activate")}>Activate</button><button disabled=${busy} onClick=${() => setSel(null)}>Cancel</button></div>
    </div>`}
    ${sel && mode === "net" && html`<div class="card" style="margin-top:12px">
      <div class="t">Network settings for ${sel.ip} <span class="s">(${sel.mac})</span></div>
      <label class="chk"><input type="checkbox" checked=${f.dhcp} onChange=${set("dhcp")}/> Enable DHCP</label>
      ${!f.dhcp && html`<label>IPv4 address<input value=${f.ip} onInput=${set("ip")}/></label>
        <label>Subnet mask<input value=${f.mask} onInput=${set("mask")}/></label>
        <label>Gateway<input value=${f.gateway} onInput=${set("gateway")}/></label>`}
      <label>Command port<input value=${f.port} onInput=${set("port")}/></label>
      <label>Device password<${PwInput} value=${f.pass} onInput=${set("pass")} autocomplete="new-password"/></label>
      <div class="row">
        <button class="p" disabled=${busy || !f.pass} onClick=${() => runCmd("update")}>Save network</button>
        <button disabled=${busy || !f.pass} onClick=${() => runCmd("reboot")}>Reboot</button>
        <button disabled=${busy} onClick=${() => setSel(null)}>Cancel</button>
      </div>
    </div>`}
    ${msg && html`<p class="s" style="margin-top:10px">${msg}</p>`}
  </div>`;
}

function AddCamera({onAdded}) {
  const [t, setT] = useState("sadp");
  return html`<div>
    <h3 style="margin-top:0">Add a camera</h3>
    <div class="evtabs">
      <a class=${t === "sadp" ? "on" : ""} onClick=${() => setT("sadp")}>Find on my network</a>
      <a class=${t === "isapi" ? "on" : ""} onClick=${() => setT("isapi")}>Hikvision / Annke</a>
      <a class=${t === "onvif" ? "on" : ""} onClick=${() => setT("onvif")}>Other (ONVIF)</a>
    </div>
    ${t === "sadp" ? html`<${AddSadp} onAdded=${onAdded}/>` : t === "isapi" ? html`<${AddIsapi} onAdded=${onAdded}/>` : html`<${AddOnvif} onAdded=${onAdded}/>`}
  </div>`;
}

function AddOnvif({onAdded}) {
  const [f, setF] = useState({host: "", port: "80", user: "", pass: "", name: ""});
  const [r, setR] = useState(null), [msg, setMsg] = useState(""), [busy, setBusy] = useState(false);
  const set = k => e => setF({...f, [k]: e.target.value});
  const go = async path => {
    setBusy(true); setMsg("");
    try { const x = await api(path, {method: "POST", body: JSON.stringify(f)}); setR(x); if (path.endsWith("/add")) { setMsg("Camera added as channel " + x.id + "."); onAdded && onAdded(); } }
    catch (e) { setR(null); setMsg("Could not connect: " + (e.message || e)); }
    setBusy(false);
  };
  const row = p => p && html`<div class="s">${p.name}: ${p.codec} ${p.w}×${p.h} @${p.fps}</div>`;
  return html`<div>
    <div class="grid-2" style="gap:10px">
      <label>IP address<input value=${f.host} onInput=${set("host")} placeholder="192.168.1.51"/></label>
      <label>ONVIF port<input value=${f.port} onInput=${set("port")}/></label>
      <label>Username<input value=${f.user} onInput=${set("user")} autocomplete="off"/></label>
      <label>Password<${PwInput} value=${f.pass} onInput=${set("pass")} autocomplete="new-password"/></label>
    </div>
    <label>Name (optional)<input value=${f.name} onInput=${set("name")} placeholder="Backyard"/></label>
    <div class="row">
      <button disabled=${busy || !f.host} onClick=${() => go("/poc/onvif/probe")}>${busy ? "Checking…" : "Detect"}</button>
      ${r && html`<button class="p" disabled=${busy} onClick=${() => go("/poc/onvif/add")}>Add camera</button>`}
    </div>
    ${r && html`<div style="margin-top:8px"><div class="msg-ok">${r.info.manufacturer} ${r.info.model} (fw ${r.info.firmware})</div>${row(r.main)}${row(r.sub)}</div>`}
    ${msg && html`<p class="s" style="margin-top:6px">${msg}</p>`}
  </div>`;
}

function Backup() {
  const [ask, confirmModal] = useConfirm();
  const [msg, setMsg] = useState(""), [ev, setEv] = useState(false);
  const restore = async f => {
    if (!f || !(await ask("Restore backup?", "Restore settings from \"" + f.name + "\"? Current settings are saved first and the recorder will restart.", "Restore"))) return;
    try { const r = await fetch("/poc/restore", {method: "POST", body: f, credentials: "same-origin", headers: {"X-UI": "1"}}); const j = await r.json();
      setMsg(r.ok ? "Restored " + j.restored.length + " files. Restarting — reload in a minute." : "Restore failed: " + (j.error || r.status)); }
    catch (x) { setMsg("Restore failed."); }
  };
  return html`<div class="grid-2">
    <div class="card">
      <div class="card-hd"><span class="t">Download backup</span><span class="card-icon"><${Ic} name="download" size=${17}/></span></div>
      <p class="s">Saves your cameras, schedules, users, and SSL certificate. Video recordings are not included.</p>
      <label class="chk" style="margin-bottom:10px"><input type="checkbox" checked=${ev} onChange=${() => setEv(!ev)}/> Include event history</label>
      <div><a class="btn p" href=${"/poc/backup" + (ev ? "?events=1" : "")}><${Ic} name="download" size=${15}/> Export backup</a></div>
    </div>
    <div class="card">
      <div class="card-hd"><span class="t">Restore from file</span><span class="card-icon warn"><${Ic} name="upload" size=${17}/></span></div>
      <p class="s">Select a previously exported <code>.tar.gz</code> backup file. Current settings are kept safely before restoring.</p>
      <input type="file" accept=".gz,.tgz" onChange=${e => restore(e.target.files[0])}/>
      ${msg && html`<p class="s">${msg}</p>`}
    </div>
    ${confirmModal}
  </div>`;
}

// ---------- live view ----------
const MS = window.ManagedMediaSource || window.MediaSource;
const NATIVE_VIDEO_PASSTHROUGH = new URLSearchParams(location.search).get("nativeVideo") === "1" ||
  (window.CATVISION_CONFIG && window.CATVISION_CONFIG.native_video_passthrough === true);
const WSURL = (n, audio, transcode = false) => (location.protocol === "https:" ? "wss://" + location.hostname + ":7682/" : "ws://" + location.hostname + ":7681/") + n + "?fmp4=1" + (audio ? "&audio=1" : "") + (transcode ? "&transcode=1" : "");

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
        if (live && end - v.currentTime > (audio ? 4 : 1.5)) v.currentTime = end - (audio ? 1 : 0.3);
        else if (end - st > 12 && !sb.updating) sb.remove(st, end - 6);
      } catch (e) {}
    };
    const cleanup = () => {
      try { ws && (ws.onclose = null, ws.close()); } catch (e) {}
      try { if (url) URL.revokeObjectURL(url); } catch (e) {}
      v.removeAttribute("src"); v.load(); sb = ms = ws = url = null; q = [];
    };
    const fallbackToTranscode = () => {
      if (transcode) { state("error"); return; }
      transcode = true; cleanup(); connect();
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
              try { sb.mode = "sequence"; } catch (x) {}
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
    watch = setInterval(() => { if (Date.now() - last > 10000 && ws) ws.close(); }, 4000);
    return () => { dead = true; clearTimeout(retry); clearInterval(watch); cleanup(); };
  }, [n, active, wsUrl, audio]);
  return html`<video ref=${vr} muted=${!audio} autoplay playsinline disablepictureinpicture></video>`;
}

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
  const [snd, setSnd] = useState(false), [noSnd, setNoSnd] = useState(false), [toast, setToast] = useState("");
  const n = c.id * 100 + stream;
  const P = MS ? Player : SnapPlayer;
  const toggleSnd = () => {
    if (noSnd) { setToast("No microphone on this camera"); setTimeout(() => setToast(""), 2400); return; }
    setSnd(x => !x);
  };
  return html`<div class=${"tile" + (motion ? " mo" : "") + (big ? " big" : "")} ref=${box}>
    ${active ? html`<${P} n=${n} active=${active} onState=${st => { if (st === "error" && snd) { setSnd(false); setNoSnd(true); setToast("No microphone on this camera"); setTimeout(() => setToast(""), 2800); } else setState(st); }} audio=${snd}/>` : html`<div class="ph">Paused</div>`}
    <div class="cap">
      <span class=${"dot " + (state === "live" ? "ok pulse" : state === "offline" ? "bad" : "warn")}></span>
      <span>${c.name || "Camera " + c.id}</span>
      ${motion && html`<span class="pill bad" style="margin:0 0 0 auto;background:rgba(220,38,38,.85);color:#fff;border-color:transparent">Motion</span>`}
    </div>
    <div class="tb">
      <a class="ib" title="Take snapshot" href=${"/ISAPI/Streaming/channels/" + c.id + "01/picture"} download=${"cam" + c.id + "_" + Date.now() + ".jpg"} onClick=${e => e.stopPropagation()}><${Ic} name="camera" size=${15}/></a>
      ${MS && html`<button class=${"ib" + (noSnd ? " dim" : "")} title=${noSnd ? "No microphone on this camera" : snd ? "Mute" : "Listen"} onClick=${toggleSnd}><${Ic} name=${snd ? "volume" : "mute"} size=${15}/></button>`}
      ${!big && html`<button class="ib" title="Full screen (HD)" onClick=${() => onOpen(c)}><${Ic} name="max" size=${15}/></button>`}
    </div>
    ${toast && html`<div class="tile-toast">${toast}</div>`}
    ${active && (state === "offline" || state === "connecting") && html`<div class="ph"><${Ic} name="video" size=${24}/><span>${state === "offline" ? "Reconnecting…" : "Connecting…"}</span></div>`}
  </div>`;
}

function Live() {
  const [d] = usePoll(["/poc/status", "/poc/alarms", "/poc/ptz"], 3000);
  const phone = innerWidth < 720;
  const ld = (k, def) => { try { const v = JSON.parse(localStorage.getItem(k)); return v == null ? def : v; } catch { return def; } };
  const [lay, setLay] = useState(ld("live.lay", phone ? 1 : 4)), [sel, setSel] = useState(ld("live.sel", null)), [page, setPage] = useState(0);
  const [full, setFull] = useState(null), [hid, setHid] = useState(document.hidden), [edit, setEdit] = useState(false), [ed, setEd] = useState(false), [drag, setDrag] = useState({});
  useEffect(() => { const f = () => setHid(document.hidden); document.addEventListener("visibilitychange", f); return () => document.removeEventListener("visibilitychange", f); }, []);
  useEffect(() => { const f = e => e.key === "Escape" && setFull(null); addEventListener("keydown", f); return () => removeEventListener("keydown", f); }, []);
  const save = (k, v, set) => { set(v); try { localStorage.setItem(k, JSON.stringify(v)); } catch {} };
  const st = d["/poc/status"], al = d["/poc/alarms"];
  if (!st) return html`<div class="soon">Loading live cameras…</div>`;
  const ord = ld("live.order", []);
  const all = st.cams.filter(c => c.enabled).sort((a, b) => { const x = ord.indexOf(a.id), y = ord.indexOf(b.id); return (x < 0 ? 1e9 : x) - (y < 0 ? 1e9 : y) || a.id - b.id; });
  const move = (from, to) => {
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
    <div class="bar2">
      <div class="page-hd-left"><h1 style="margin:0">Live view</h1><p class="page-sub">${chosen.length} camera${chosen.length === 1 ? "" : "s"} visible · Click expand for HD & sound</p></div>
      <span class="sp"></span>
      <div class="seg-grp" role="group" aria-label="Grid layout">
        ${[1, 4, 9, 16].map(k => html`<button class=${"sg" + (lay === k ? " on" : "")} title=${k + " per screen"} onClick=${() => { save("live.lay", k, setLay); setPage(0); }}>${k}</button>`)}
      </div>
      <button class=${"sg-btn" + (edit ? " on" : "")} onClick=${() => setEdit(!edit)}><${Ic} name="sliders" size=${15}/> Filter</button>
      <button class=${"sg-btn" + (ed ? " on" : "")} title="Drag cameras to change their order" onClick=${() => { setEd(!ed); setDrag({}); }}><${Ic} name=${ed ? "check" : "layers"} size=${15}/> ${ed ? "Done" : "Reorder"}</button>
      ${pages > 1 && html`<div class="seg-grp"><button class="sg" onClick=${() => setPage((pg + pages - 1) % pages)}>‹</button><span class="pg" style="display:flex;align-items:center">${pg + 1}/${pages}</span><button class="sg" onClick=${() => setPage((pg + 1) % pages)}>›</button></div>`}
    </div>
    ${edit && html`<div class="card" style="margin-bottom:14px">${all.map(c => html`<label class="chk"><input type="checkbox" checked=${(sel || all.map(x => x.id)).includes(c.id)} onChange=${() => toggle(c.id)}/> ${c.name || "Camera " + c.id}</label>`)}</div>`}
    ${ed && html`<div class="edhint">Drag any camera onto another to reorder (or use ‹ › buttons). Your layout is saved in this browser.</div>`}
    <div class="vgrid" style=${"--cols:" + cols}>${shown.map(c => html`<div key=${c.id} class=${"dw" + (ed ? " ed" : "") + (drag.id === c.id ? " dragging" : "") + (drag.over === c.id && drag.id !== c.id ? " over" : "")}
        draggable=${ed} onDragStart=${e => { e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", String(c.id)); setDrag({id: c.id}); }}
        onDragOver=${e => { if (ed && drag.id != null) { e.preventDefault(); if (drag.over !== c.id) setDrag({...drag, over: c.id}); } }}
        onDrop=${e => { e.preventDefault(); if (drag.id != null) move(drag.id, c.id); setDrag({}); }} onDragEnd=${() => setDrag({})}>
      <${Tile} c=${c} stream=${2} motion=${act.has(c.id)} visible=${!hid && !full} onOpen=${setFull}/>
      ${ed && html`<div class="dgov"><button class="ib" title="Move earlier" onClick=${() => { const i = all.findIndex(x => x.id === c.id); if (i > 0) move(c.id, all[i - 1].id); }}>‹</button><span>⠿ ${c.name || "Camera " + c.id}</span><button class="ib" title="Move later" onClick=${() => { const i = all.findIndex(x => x.id === c.id); if (i < all.length - 1) move(c.id, all[i + 1].id); }}>›</button></div>`}
    </div>`)}</div>
    ${shown.length === 0 && html`<div style="margin-top:16px"><${Empty} icon="camera" title="No cameras selected" text="Click 'Filter' above to choose which cameras to show here."/></div>`}
    ${full && html`<div class="ov" onClick=${() => setFull(null)}><div class="ovin" onClick=${e => e.stopPropagation()}>
      <${Tile} c=${full} stream=${1} motion=${act.has(full.id)} visible=${!hid} big=${true}/>
      ${((d["/poc/ptz"] || {}).ptz || []).filter(x => x.id === full.id).map(x => html`<${PtzPad} cam=${x.id} presets=${x.presets}/>`)}
      <button class="ib x" onClick=${() => setFull(null)} aria-label="Close"><${Ic} name="x" size=${18}/></button></div></div>`}
  </div>`;
}

// ---------- Playback, Events, Faces ----------
const pad2 = n => String(n).padStart(2, "0");
const dayStr = d => d.getFullYear() + "-" + pad2(d.getMonth() + 1) + "-" + pad2(d.getDate());
const tsStr = t => { const d = new Date(t * 1000); return dayStr(d) + "T" + pad2(d.getHours()) + ":" + pad2(d.getMinutes()) + ":" + pad2(d.getSeconds()); };
const hms = t => new Date(t * 1000).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit", second: "2-digit"});
const hashQ = () => { const q = location.hash.split("?")[1] || ""; return Object.fromEntries(new URLSearchParams(q)); };

function Events() {
  const [cams, setCams] = useState([]);
  const [f, setF] = useState({cam: "", type: "", day: ""});
  const [list, setList] = useState([]), [types, setTypes] = useState([]), [more, setMore] = useState(true), [busy, setBusy] = useState(false), [err, setErr] = useState("");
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
      setTypes(d.types); setList(reset ? d.events : list.concat(d.events)); setMore(d.events.length === 50); setErr("");
    } catch (e) { setErr("Could not load events right now. Please try again."); } setBusy(false);
  };
  useEffect(() => { api("/poc/status").then(s => setCams(s.cams || []), () => {}); }, []);
  useEffect(() => { load(true); const i = setInterval(() => { if (!f.day) load(true); }, 5000); return () => clearInterval(i); }, [f.cam, f.type, f.day]);
  const open = e => { location.hash = "#/playback?cam=" + e.cam + "&t=" + Math.floor(e.start - 5); };
  return html`<div>
    <${PageHead} title="Events" sub="Motion, doorbell presses, and alerts detected by your cameras. Click any event to jump to its recording."/>
    <div class="pb-card">
      <div class="pbbar">
        <select value=${f.cam} onChange=${e => setF({...f, cam: e.target.value})}><option value="">All cameras</option>${cams.filter(c => c.enabled).map(c => html`<option value=${c.id}>${c.name || "Camera " + c.id}</option>`)}</select>
        <select value=${f.type} onChange=${e => setF({...f, type: e.target.value})}><option value="">All event types</option>${types.map(t => html`<option value=${t}>${evName(t)}</option>`)}</select>
        <input type="date" value=${f.day} max=${dayStr(new Date())} onChange=${e => setF({...f, day: e.target.value})}/>
        ${f.day ? html`<button class="chip" onClick=${() => setF({...f, day: ""})}>Back to live list</button>` : html`<span class="pill ok" style="margin:0 0 0 auto"><span class="dot ok pulse"></span>Auto-refreshing</span>`}
      </div>
    </div>
    ${err && html`<div class="err" style="margin-bottom:10px">${err}</div>`}
    <div class="evlist">
      ${list.map(e => html`<a class="evrow" key=${e.id} href="javascript:void 0" onClick=${() => open(e)}>
        <span class="evt"><span class="evdot" style=${"background:" + evCol(e.type)}></span>${evName(e.type)}${(TARGET_TYPE_EVENTS.has(e.type.toLowerCase()) && e.target_type) ? html`<span class="evtag">${e.target_type.charAt(0).toUpperCase() + e.target_type.slice(1)}</span>` : ""}</span>
        <span class="evc">${cn(e.cam)}</span>
        <span class="evw">${new Date(e.start * 1000).toLocaleString([], {day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit"})}</span>
        <span class="evd">${Math.max(0, Math.round(e.end - e.start))} s</span>
        <span class="evgo"><${Ic} name="playSm" size=${15}/></span>
      </a>`)}
      ${!list.length && !err && html`<${Empty} icon="events" title="No events found" text="Try changing the camera, event type, or date filter above."/>`}
    </div>
    ${more && list.length > 0 && html`<div class="row" style="justify-content:center"><button class="chip" disabled=${busy} onClick=${() => load(false)}>${busy ? "Loading…" : "Load more events"}</button></div>`}
  </div>`;
}

function Faces() {
  const [cams, setCams] = useState([]), [cam, setCam] = useState(""), [list, setList] = useState([]), [more, setMore] = useState(true), [big, setBig] = useState(null), [err, setErr] = useState("");
  const cn = id => { const c = cams.find(x => x.id === id); return c ? (c.name || "Camera " + id) : "Camera " + id; };
  const load = async reset => {
    const p = new URLSearchParams({limit: 60}); if (cam) p.set("cam", cam);
    if (!reset && list.length) p.set("before_id", list[list.length - 1].id);
    try { const d = await api("/poc/faces?" + p); setList(reset ? d.faces : list.concat(d.faces)); setMore(d.faces.length === 60); setErr(""); } catch (e) { setErr("Could not load snapshots. Please try again."); }
  };
  useEffect(() => { api("/poc/status").then(s => setCams(s.cams || []), () => {}); }, []);
  useEffect(() => { load(true); const i = setInterval(() => load(true), 10000); return () => clearInterval(i); }, [cam]);
  const when = f => new Date(f.ts * 1000).toLocaleString([], {day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit"});
  return html`<div>
    <${PageHead} title="Faces" sub="Snapshots captured by cameras with face detection enabled."/>
    <div class="pb-card">
      <div class="pbbar"><select value=${cam} onChange=${e => setCam(e.target.value)}><option value="">All cameras</option>${cams.filter(c => c.enabled).map(c => html`<option value=${c.id}>${c.name || "Camera " + c.id}</option>`)}</select></div>
    </div>
    ${err && html`<div class="err" style="margin-bottom:10px">${err}</div>`}
    <div class="facegrid">${list.map(f => html`<a class="face" key=${f.id} href="javascript:void 0" onClick=${() => setBig(f)}>
      <img loading="lazy" src=${"/poc/faces/" + f.id + ".jpg"} alt=""/>
      <div class="face-meta"><b>${cn(f.cam)}</b><span>${when(f)}</span></div>
    </a>`)}</div>
    ${!list.length && !err && html`<${Empty} icon="face" title="No face snapshots yet" text="Face snapshots appear automatically when a supported camera detects a face."/>`}
    ${more && list.length > 0 && html`<div class="row" style="justify-content:center"><button class="chip" onClick=${() => load(false)}>Load more</button></div>`}
    ${big && html`<div class="ov" onClick=${() => setBig(null)}><div class="ovin facebig" onClick=${e => e.stopPropagation()}>
      <img src=${"/poc/faces/" + big.id + ".jpg"} alt=""/>
      <div class="pbbar"><span>${cn(big.cam)} · ${when(big)}</span><a class="chip on" href=${"#/playback?cam=" + big.cam + "&t=" + Math.floor(big.ts - 5)}><${Ic} name="playSm" size=${14}/> Open recording</a><button class="chip" onClick=${() => setBig(null)}>Close</button></div>
    </div></div>`}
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
  const [tlErr, setTlErr] = useState("");
  const [zoom, setZoom] = useState(24);
  const [win, setWin] = useState(null);
  const [play, setPlay] = useState(null);
  const [pausedAt, setPausedAt] = useState(null);
  const [speed, setSpeed] = useState(1);
  const [pos, setPos] = useState(null);
  const [sel, setSel] = useState([null, null]);
  const [evf, setEvf] = useState(null);
  const [audio, setAudio] = useState(false);
  const t0ref = useRef(0);
  const cid = cam || (cams[0] && cams[0].id) || 0;
  useEffect(() => { try { localStorage.setItem("pb.cam", cid); } catch (e) {} }, [cid]);
  useEffect(() => {
    if (!cid) return;
    setTlErr("");
    api("/poc/timeline?cam=" + cid + "&day=" + day).then(d => { setTl(d); setWin(d.t0); setPlay(null); setPausedAt(null); setSel([null, null]); if (jump.current) { const t = jump.current; jump.current = null; setZoom(1); setWin(t - 1800); t0ref.current = Date.now(); setPos(t); setPlay({t, speed: 1, audio: false, k: Math.random()}); } }, () => { setTl(null); setTlErr("Could not load recordings for this day."); });
  }, [cid, day]);
  useEffect(() => {
    if (!play) return;
    const i = setInterval(() => setPos(play.t + (Date.now() - t0ref.current) / 1000 * play.speed), 500);
    return () => clearInterval(i);
  }, [play]);
  if (!cams.length || !tl) return html`<div><${PageHead} title="Playback" sub="Browse saved video recordings and jump straight to events."/>${tlErr ? html`<div class="err">${tlErr}</div>` : html`<div class="soon">${cams.length ? "Loading timeline…" : "No cameras available."}</div>`}</div>`;
  const span = zoom * 3600, w0 = Math.min(Math.max(win ?? tl.t0, tl.t0), tl.t1 - span);
  const x = t => ((t - w0) / span * 100).toFixed(2);
  const start = (t, sp = speed, au = audio) => { t0ref.current = Date.now(); setPausedAt(null); setPos(t); setPlay({t, speed: sp, audio: au, k: Math.random()}); };
  const togglePause = () => { if (play) { setPausedAt(pos || play.t); setPlay(null); } else if (pausedAt != null) { start(pausedAt, speed, audio); } };
  const toggleAudio = () => { const na = !audio; setAudio(na); if (play) start(pos || play.t, speed, na); };
  const click = e => {
    const r = e.currentTarget.getBoundingClientRect();
    const clickPos = w0 + (e.clientX - r.left) / r.width * span;
    // W srodku nagrania: odtwarzaj od miejsca klikniecia; w luki pomiedzy segmentami:
    // przeskocz do poczatku nastepnego segmentu (tak sam startuje strumien)
    const inRec = tl.rec.some(v => v[0] <= clickPos && v[1] >= clickPos);
    const nextRec = inRec ? null : tl.rec.find(v => v[0] > clickPos);
    start(nextRec ? nextRec[0] : clickPos);
  };
  const evs = tl.ev.filter(v => !evf || evKey(v[0]) === evf);
  const evTypes = {}; tl.ev.forEach(v => { const k = evKey(v[0]); evTypes[k] = (evTypes[k] || 0) + 1; });
  const preSec = tl.pre || 0;
  const nextEv = () => { const p = pos || tl.t0; const e = evs.find(v => v[1] > p + 2); if (e) start(e[1] - preSec); };
  const url = play && (WSURL(cid * 100 + 2, play.audio) + "&start=" + tsStr(play.t) + "&speed=" + play.speed);
  const tstep = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200].find(v => span / v <= 12) || 7200;
  const ticks = []; for (let t = Math.ceil(w0 / tstep) * tstep; t < w0 + span; t += tstep) ticks.push(t);
  const tlab = t => { const d = new Date(t * 1000), hm = pad2(d.getHours()) + (tstep >= 3600 ? "" : ":" + pad2(d.getMinutes())); return tstep < 60 ? hm + ":" + pad2(d.getSeconds()) : hm; };
  const zoomAt = (f, frac) => { const ns = Math.min(Math.max(span * f, 10), 86400), c = w0 + span * frac; setZoom(ns / 3600); setWin(c - ns * frac); };
  const wheel = e => { e.preventDefault(); const r = e.currentTarget.getBoundingClientRect(); zoomAt(e.deltaY < 0 ? 0.6 : 1 / 0.6, (e.clientX - r.left) / r.width); };
  const exp = sel[0] != null && sel[1] != null && sel[1] > sel[0] ? "/poc/export?cam=" + cid + "&from=" + Math.floor(sel[0]) + "&to=" + Math.ceil(sel[1]) : null;
  return html`<div>
    <${PageHead} title="Playback" sub="Pick a camera and date, then click anywhere on the timeline to watch saved video."/>
    <div class="pb-card">
      <div class="pbbar">
        <select value=${cid} onChange=${e => setCam(+e.target.value)}>${cams.map(c => html`<option value=${c.id}>${c.name || "Camera " + c.id}</option>`)}</select>
        <input type="date" value=${day} max=${dayStr(new Date())} onChange=${e => e.target.value && setDay(e.target.value)}/>
        <div class="seg-grp">${[1, 2, 4].map(s => html`<button class=${"sg" + (speed === s ? " on" : "")} onClick=${() => { setSpeed(s); if (play) start(pos || play.t, s); }}>${s}×</button>`)}</div>
        ${(play || pausedAt != null) && html`<button class="chip" onClick=${togglePause}>${play ? "Pause" : "Resume"}</button>`}
        <button class="chip" onClick=${toggleAudio}><${Ic} name=${audio ? "volume" : "mute"} size=${14}/> ${audio ? "Sound on" : "Sound off"}</button>
        <button class="chip" onClick=${nextEv}>Next event <${Ic} name="chevR" size=${14}/></button>
      </div>
    </div>
    <div class="pbvid">
      ${play ? html`<${Player} n=${cid * 100 + 2} active=${true} live=${false} audio=${play.audio} url=${url} key=${play.k}/>` : pausedAt != null ? html`<div class="soon"><${Ic} name="play" size=${40}/><div style="margin-top:8px">Paused at ${hms(pausedAt)} — click Resume or the timeline to continue</div></div>` : html`<div class="soon"><${Ic} name="play" size=${40}/><div style="margin-top:8px">${tl.rec.length ? "Click anywhere on the green timeline below to start playback" : "No recordings saved for this day"}</div></div>`}
      ${pos && html`<div class="pbpos">${hms(pos)}</div>`}
    </div>
    <div class="pb-card">
      <div class="pbbar">
        <div class="seg-grp">${[[24, "24h"], [6, "6h"], [1, "1h"], [1 / 4, "15m"], [1 / 12, "5m"], [1 / 60, "1m"], [1 / 360, "10s"]].map(([z, l]) => html`<button class=${"sg" + (Math.abs(zoom - z) < 1e-6 ? " on" : "")} onClick=${() => { setZoom(z); setWin((pos || w0 + span / 2) - z * 1800); }}>${l}</button>`)}</div>
        <button class="chip" title="Zoom out" onClick=${() => zoomAt(2, 0.5)}>−</button>
        <button class="chip" title="Zoom in (or scroll mouse wheel on timeline)" onClick=${() => zoomAt(0.5, 0.5)}>+</button>
        ${zoom < 24 && html`<button class="chip" onClick=${() => setWin(w0 - span / 2)}>◂ Earlier</button><button class="chip" onClick=${() => setWin(w0 + span / 2)}>Later ▸</button>`}
      </div>
      <div class="tl" onClick=${click} onWheel=${wheel}>
        ${tl.rec.map(([a, b]) => html`<i class="rec" style=${"left:" + x(a) + "%;width:" + Math.max(0.15, x(b) - x(a)) + "%"}></i>`)}
        ${evs.map(([ty, a, b, tt]) => html`<i class="evm${TARGET_TYPE_EVENTS.has(ty.toLowerCase()) ? ' evm-tt-' + (tt || 'basic') : ''}" title=${evName(ty) + (TARGET_TYPE_EVENTS.has(ty.toLowerCase()) && tt && tt !== 'basic' ? " (" + tt.charAt(0).toUpperCase() + tt.slice(1) + ")" : "") + " " + hms(a)} onClick=${e => { e.stopPropagation(); start(a - preSec); }} style=${"background:" + evCol(ty) + ";left:" + x(a) + "%;width:" + Math.max(0.3, x(b) - x(a)) + "%"}></i>`)}
        ${ticks.map(t => html`<b class="tk" style=${"left:" + x(t) + "%"}><span>${tlab(t)}</span></b>`)}
        ${sel[0] != null && sel[1] != null && sel[1] > sel[0] && html`<i class="selr" style=${"left:" + x(sel[0]) + "%;width:" + (x(sel[1]) - x(sel[0])) + "%"}></i>`}
        ${pos != null && pos >= w0 && pos <= w0 + span && html`<u class="cur" style=${"left:" + x(pos) + "%"}></u>`}
      </div>
      <div class="pbbar">
        <button class="chip" disabled=${pos == null} onClick=${() => setSel([pos, sel[1]])}>Mark start${sel[0] != null ? " (" + hms(sel[0]) + ")" : ""}</button>
        <button class="chip" disabled=${pos == null} onClick=${() => setSel([sel[0], pos])}>Mark end${sel[1] != null ? " (" + hms(sel[1]) + ")" : ""}</button>
        ${exp ? (sel[1] - sel[0] <= 3600 ? html`<a class="chip on" href=${exp} download><${Ic} name="download" size=${14}/> Export MP4 (${Math.round(sel[1] - sel[0])} s)</a>` : html`<span class="s">Max clip length is 1 hour.</span>`) : html`<span class="s">Click Mark start and Mark end to save a clip as MP4.</span>`}
      </div>
      <div class="pbbar evleg" style="margin-top:10px;padding-top:10px;border-top:1px solid var(--line)">
        <span class="pill ok" style="margin:0"><i class="evsw" style="background:var(--ok)"></i>Recorded video</span>
        ${Object.keys(evTypes).length ? Object.keys(evTypes).map(k => html`<button class=${"chip" + (evf === k ? " on" : "")} title="Filter timeline to this event type" onClick=${() => setEvf(evf === k ? null : k)}><i class="evsw" style=${"background:" + evCol(k)}></i>${evName(k)} (${evTypes[k]})</button>`) : html`<span class="s">No events recorded on this day.</span>`}
        ${evf && html`<button class="chip" onClick=${() => setEvf(null)}>Show all events</button>`}
      </div>
    </div>
  </div>`;
}

// ---------- Event settings ----------
const EVCFG = [
  ["Basic Event", [["Motion detection", "motion", "/ISAPI/System/Video/inputs/channels/{c}/motionDetection"],
                   ["Camera tampered", "tamper", "/ISAPI/System/Video/inputs/channels/{c}/tamperDetection"],
                   ["Signal lost", "vloss", null], ["System alerts", "*", null]]],
  ["Smart detection", [["Line crossed", "line", "/ISAPI/Smart/LineDetection/{c}"], ["Zone intrusion", "field", "/ISAPI/Smart/FieldDetection/{c}"],
                 ["Entered zone", "regionEntrance", "/ISAPI/Smart/regionEntrance/{c}"], ["Left zone", "regionExiting", "/ISAPI/Smart/regionExiting/{c}"],
                 ["Face detection", "face", "/ISAPI/Smart/FaceDetect/{c}"], ["Scene change", "scene", "/ISAPI/Smart/SceneChangeDetection/{c}"]]],
  ["Other alerts", [["Loud sound / audio", "audio", "/ISAPI/Smart/AudioDetection/channels/{c}"], ["Body heat (PIR)", "pir", null], ["Wired alarm input", "io", null], ["Other smart events", "other", null]]],
  ["Vehicle detection", [["Vehicle detection", "vehicle", null]]],
  ["Smart behavior", [["Behavior rules", "behavior", null]]],
];
const setEnabled = (xml, on) => xml.replace(/<enabled>(true|false)<\/enabled>/, "<enabled>" + (on ? "true" : "false") + "</enabled>");
const getSens = xml => { const m = /<sensitivityLevel>(\d+)<\/sensitivityLevel>/.exec(xml); return m ? +m[1] : null; };
const setSens = (xml, v) => xml.replace(/<sensitivityLevel>\d+<\/sensitivityLevel>/g, "<sensitivityLevel>" + v + "</sensitivityLevel>");
const getHighlight = xml => { const m = /<enableHighlight>(true|false)<\/enableHighlight>/.exec(xml); return m ? m[1] === "true" : null; };
const setHighlight = (xml, v) => xml.replace(/<enableHighlight>(true|false)<\/enableHighlight>/g, "<enableHighlight>" + v + "</enableHighlight>");
const getTargetType = xml => { const m = /<targetType>([^<]*)<\/targetType>/.exec(xml); return m ? m[1].split(",").map(s => s.trim()).filter(Boolean) : []; };
const setTargetType = (xml, types) => {
  const t = types.join(",");
  const m = /<targetType>[^<]*<\/targetType>/.exec(xml);
  if (m) return xml.replace(/<targetType>[^<]*<\/targetType>/g, "<targetType>" + t + "</targetType>");
  return xml.replace("</MotionDetectionLayout>", "<targetType>" + t + "</targetType></MotionDetectionLayout>");
};
const getEnabled = xml => { const m = /<enabled>(true|false)<\/enabled>/.exec(xml); return m ? m[1] === "true" : null; };

const XH = {"Content-Type": "application/xml"};
const parseX = t => new DOMParser().parseFromString(t, "application/xml");
const serX = d => new XMLSerializer().serializeToString(d);
const tagsOf = (n, tag) => Array.from(n.getElementsByTagName(tag));
const txt = (n, tag) => { const e = tagsOf(n, tag)[0]; return e ? e.textContent : ""; };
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
  const [gridLen, setGridLen] = useState(108);
  const paint = useRef(null);
  useEffect(() => {
    setCells(null);
    if (!xml) return;
    const doc = parseX(xml), g = txt(doc, "gridMap");
    // kamera moze zwrocic pusty gridMap (starsze modele) - domyslnie cala klatka aktywna; nieznanego formatu nie nadpisujemy
    if (!tagsOf(doc, "gridMap")[0] || (g && g.length !== 108 && g.length !== 90)) { setMsg("Unsupported grid format."); return; }
    const len = g.length || 108;
    setGridLen(len);
    const grid = g || "f".repeat(len);
    const rows = len / 6;
    setCells(Array.from({length: rows * 22}, (_, i) => { const r = Math.floor(i / 22), c = i % 22; return (parseInt(grid.substr(r * 6 + (c >> 2), 1), 16) >> (3 - (c & 3)) & 1) === 1; }));
  }, [xml]);
  const set = (i, v) => setCells(cs => cs[i] === v ? cs : cs.map((x, j) => j === i ? v : x));
  const doSave = () => {
    let g = "";
    const rows = gridLen / 6;
    for (let r = 0; r < rows; r++) for (let q = 0; q < 6; q++) { let n = 0; for (let b = 0; b < 4; b++) { const c = q * 4 + b; n = n << 1 | (c < 22 && cells[r * 22 + c] ? 1 : 0); } g += n.toString(16); }
    const d = parseX(xml); tagsOf(d, "gridMap")[0].textContent = g; save(serX(d));
  };
  if (!cells) return html`<div class="s">${msg || "Loading detection grid…"}</div>`;
  return html`<div><div class="s">Click or drag on the image to highlight the areas where motion should trigger an alert.</div>
    <${Snap} cid=${cid}><div class="gridov" style=${"--grid-rows:" + (gridLen / 6)} onPointerUp=${() => paint.current = null} onPointerLeave=${() => paint.current = null}>
      ${cells.map((v, i) => html`<i class=${v ? "on" : ""} onPointerDown=${e => { e.preventDefault(); paint.current = !v; set(i, !v); }} onPointerEnter=${() => paint.current !== null && set(i, paint.current)}></i>`)}</div></${Snap}>
    <div class="row"><button onClick=${() => setCells(cells.map(() => true))}>Select all</button><button onClick=${() => setCells(cells.map(() => false))}>Clear</button><button class="p" onClick=${doSave}><${Ic} name="check" size=${15}/> Save area</button> <span class="s">${msg}</span></div></div>`;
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
  return html`<div><div class="s">${line ? "Click two points on the picture to draw the tripwire line." : "Click to add corners of the detection area (3–10 points)."}</div>
    <${Snap} cid=${cid} box=${box} onClick=${click}><svg viewBox=${"0 0 " + sz[0] + " " + sz[1]} preserveAspectRatio="none" class="shape">
      ${pts.length > 1 && (line ? html`<polyline points=${path}/>` : html`<polygon points=${path}/>`)}
      ${pts.map(p => html`<circle cx=${p[0]} cy=${p[1]} r=${sz[0] / 110}/>`)}</svg></${Snap}>
    <div class="row">${line && html`<label>Direction <select value=${dir} onChange=${e => setDir(e.target.value)}><option value="any">Both</option><option value="left-right">A → B</option><option value="right-left">B → A</option></select></label>`}
      <button onClick=${() => setPts(ps => line ? [] : ps.slice(0, -1))}>${line ? "Clear" : "Undo point"}</button>${!line && html`<button onClick=${() => setPts([])}>Clear</button>`}
      <button class="p" onClick=${doSave}><${Ic} name="check" size=${15}/> Save area</button> <span class="s">${msg}</span></div></div>`;
}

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
  if (!days) return html`<div class="s">${msg || "Loading schedule…"}</div>`;
  return html`<div><div class="s">Hours when this detection is active. Empty day = disarmed.</div>
    ${DAYS.map((n, di) => html`<div class="sched"><b style="width:42px">${n}</b>
      ${days[di].map(([a, b], ri) => html`<span class="rng"><input value=${a} size="5" onInput=${e => upd(di, ri, 0, e.target.value)}/> – <input value=${b} size="5" onInput=${e => upd(di, ri, 1, e.target.value)}/>
        <a class="x" onClick=${() => setDays(ds => ds.map((r, i) => i === di ? r.filter((_, j) => j !== ri) : r))}>✕</a></span>`)}
      ${days[di].length < 4 && html`<a class="x" onClick=${() => setDays(ds => ds.map((r, i) => i === di ? r.concat([["00:00", "24:00"]]) : r))}>+ range</a>`}</div>`)}
    <div class="row"><button onClick=${() => setDays(days.map(() => [["00:00", "24:00"]]))}>All day, every day</button><button class="p" onClick=${doSave}><${Ic} name="check" size=${15}/> Save schedule</button> <span class="s">${msg}</span></div></div>`;
}

const METHODS = [["record", "Record video"], ["center", "Notify recorder & Home Assistant"], ["email", "Send e-mail alert"]];
function LinkageEditor({url}) {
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
  if (!on) return html`<div class="s">${msg || "Loading actions…"}</div>`;
  const other = on.filter(m => !METHODS.some(x => x[0] === m));
  return html`<div><div class="s">Choose what should happen when this event is triggered.</div>
    <div style="margin:8px 0">${METHODS.map(([m, n]) => html`<label class="chk" style="display:flex"><input type="checkbox" checked=${on.includes(m)} onChange=${e => setOn(e.target.checked ? on.concat([m]) : on.filter(x => x !== m))}/> ${n}</label>`)}</div>
    ${other.length > 0 && html`<div class="s">Other actions kept as is: ${other.join(", ")}</div>`}
    <div class="row"><button class="p" onClick=${doSave}><${Ic} name="check" size=${15}/> Save actions</button> <span class="s">${msg}</span></div></div>`;
}

function EventExtras({cap, cid}) {
  const ex = EXTRA[cap], [sub, setSub] = useState("area");
  if (!ex) return null;
  const tabs = [ex.area && ["area", "Detection area"], ex.sch && ["sched", "Schedule"], ["link", "Actions"]].filter(Boolean);
  const cur = tabs.some(t => t[0] === sub) ? sub : tabs[0][0], f = u => u.replace("{c}", cid);
  return html`<div class="evx"><div class="evtabs">${tabs.map(([k, n]) => html`<a class=${cur === k ? "on" : ""} onClick=${() => setSub(k)}>${n}</a>`)}</div>
    <${Boundary} key=${cap + cid + cur}>${cur === "area" ? (ex.area === "grid" ? html`<${GridEditor} url=${f(ex.base)} cid=${cid}/>` : html`<${ShapeEditor} url=${f(ex.base)} cid=${cid} kind=${ex.area} item=${ex.item}/>`)
      : cur === "sched" ? html`<${ScheduleEditor} url=${f(ex.sch)}/>` : html`<${LinkageEditor} url=${f(ex.trg)}/>`}</${Boundary}></div>`;
}

const EXC = [["diskfull", "Disk full"], ["diskerror", "Disk error"], ["nicbroken", "Network lost"], ["ipconflict", "IP conflict"], ["illaccess", "Illegal login"]];
function ExceptionCfg() {
  const [t, setT] = useState("diskfull");
  return html`<div>
    <${PageHead} title="System exceptions" sub="Choose how CATvision alerts you about disk or system issues."/>
    <div class="card">
      <div class="evtabs">${EXC.map(([k, n]) => html`<a class=${t === k ? "on" : ""} onClick=${() => setT(k)}>${n}</a>`)}</div>
      <${Boundary} key=${t}><${LinkageEditor} url=${"/ISAPI/Event/triggers/" + t}/></${Boundary}>
      <p class="s" style="margin-top:10px">Currently raised: Disk full and Disk error. Other types are stored for compatibility.</p>
    </div>
  </div>`;
}

function EventCfg({sel}) {
  const g = EVCFG.find(x => x[0] === sel[0]) || EVCFG[0], it = g[1][sel[1]] || g[1][0];
  return it[1] === "*" ? html`<${ExceptionCfg}/>` : html`<${EventCfgBody} sel=${sel}/>`;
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
  const url = cur && path ? path.replace("{c}", cur.id) : null;
  useEffect(() => {
    setXml(null); setMsg("");
    if (!url) return;
    api(url).then(t => setXml(typeof t === "string" ? t : null), e => setMsg("Cannot read: " + e.message));
  }, [url]);
  const toggle = async on => {
    try { await api(url, {method: "PUT", headers: XH, body: setEnabled(xml, on)}); setXml(setEnabled(xml, on)); setMsg("Saved."); }
    catch (e) { setMsg("Not saved: " + e.message); }
  };
  const en = xml ? getEnabled(xml) : null;
  const sens = xml ? getSens(xml) : null;
  const hl = xml ? getHighlight(xml) : null;
  const tt = xml ? getTargetType(xml) : [];
  const hasTarget = !!xml && /<targetType>/.test(xml);
  const [sv, setSv] = useState(null);
  const [hlv, setHlv] = useState(hl);
  const [ttv, setTtv] = useState(tt);
  // zaleznosc od xml, nie od tt: tt to nowa tablica przy kazdym renderze (petla renderowania)
  const syncFromXml = () => { setHlv(hl); setTtv(tt); setSv(sens); };
  useEffect(syncFromXml, [xml]);
  const onHighlightChange = async e => { const v = e.target.checked; setHlv(v); await saveAll({hlv: v}); };
  const onTargetChange = async (t, e) => { const v = e.target.checked; const i = ttv.indexOf(t); const nv = v && i < 0 ? [...ttv, t] : (!v && i >= 0 ? ttv.filter(x => x !== t) : ttv); setTtv(nv); await saveAll({ttv: nv}); };
  const onSensChange = async e => { const v = +e.target.value; setSv(v); await saveAll({sv: v}); };  // zapis dopiero po puszczeniu suwaka
  const saveAll = async (updates = {}) => {
    try {
      let x = xml;
      if (updates.hlv != null) x = setHighlight(x, updates.hlv);
      if (updates.ttv != null) x = setTargetType(x, updates.ttv);
      if (updates.sv != null) x = setSens(x, updates.sv);
      await api(url, {method: "PUT", headers: XH, body: x});
      setXml(x); setMsg("Saved.");
    } catch (e) { syncFromXml(); setMsg("Not saved: " + e.message); }
  };
  const highlightCtrl = cap === "motion" && hl != null ? html`<label class="chk"><input type="checkbox" checked=${!!hlv} onChange=${onHighlightChange}/> Enable Dynamic Analysis for Motion</label>` : null;
  const targetCtrl = cap === "motion" && hasTarget ? html`<div style="margin:8px 0"><b>Detection Target:</b> ${["human", "vehicle"].map(t => html`<label class="chk" style="display:inline-block;margin-right:12px"><input type="checkbox" checked=${ttv.includes(t)} onChange=${e => onTargetChange(t, e)}/> ${t.charAt(0).toUpperCase() + t.slice(1)}</label>`)}</div>` : null;
  const sensCtrl = sens != null && sv != null ? html`<label style="max-width:340px">Sensitivity: <b>${sv}</b><input style="width:100%" type="range" min=${cap === "face" ? 1 : 0} max=${cap === "face" ? 5 : 100} value=${sv} onInput=${e => setSv(+e.target.value)} onChange=${onSensChange}/></label>` : null;
  return html`<div>
    <${PageHead} title=${fname} sub=${"Configure " + fname.toLowerCase() + " detection, zones, and alerts."}/>
    ${err && html`<div class="err">Cannot load capabilities: ${err}</div>`}
    <div class="card">
      ${without.length > 0 && html`<p class="s" style="margin-top:0">Not supported on: ${without.map(x => x.name || "Camera " + x.id).join(", ")}</p>`}
      ${!list.length ? html`<${Empty} icon="events" title="No camera supports this feature" text="None of your currently active cameras report support for this detection type."/>` : html`
        <div class="pbbar" style="margin-bottom:12px"><label style="margin:0;display:inline-flex;align-items:center;gap:8px">Camera <select style="margin:0;width:auto" value=${cur.id} onChange=${e => setCam(+e.target.value)}>${list.map(c => html`<option value=${c.id}>${c.name || "Camera " + c.id}</option>`)}</select></label></div>
        ${path ? (xml == null ? html`<div class="s">${msg || "Loading camera settings…"}</div>` : html`
          <label class="chk"><input type="checkbox" checked=${!!en} onChange=${e => toggle(e.target.checked)}/> Enable ${fname.toLowerCase()}</label>
          ${highlightCtrl}
          ${targetCtrl}
          ${sensCtrl}
          ${msg && html`<div class="s" style="margin-top:4px">${msg}</div>`}`) : html`<div class="s">${cap === "*" || cap === "vloss" ? "Supported by all cameras." : "Supported by this camera."} No additional settings needed.</div>`}
        ${EXTRA[cap] && html`<${EventExtras} cap=${cap} cid=${cur.id}/>`}`}
    </div>
  </div>`;
}

// ---------- Video / Audio / Image ----------
function useCams() {
  const [d] = usePoll(["/poc/status"], 60000);
  return ((d["/poc/status"] || {}).cams || []).filter(c => c.enabled);
}
function CamPick({cams, cam, setCam}) {
  return html`<label style="margin:0;display:inline-flex;align-items:center;gap:8px">Camera <select style="margin:0;width:auto" value=${cam} onChange=${e => setCam(+e.target.value)}>${cams.map(c => html`<option value=${c.id}>${c.name || "Camera " + c.id}</option>`)}</select></label>`;
}
const labelOf = k => k.replace(/([a-z])([A-Z])/g, "$1 $2").replace(/^./, c => c.toUpperCase());
function leafPath(n) { const a = []; for (let e = n; e && e.parentNode && e.parentNode.nodeType === 1; e = e.parentNode) { if (/List$/.test(e.parentNode.localName)) return null; a.unshift(e.localName); } return a; }
function capNode(cdoc, path) { let n = cdoc.documentElement; for (const k of path) { n = Array.from(n.children).find(c => c.localName === k); if (!n) return null; } return n; }

function CapForm({url, capUrl, full, skip = [], only, onSaved}) {
  const [xml, setXml] = useState(null), [cx, setCx] = useState(null), [msg, setMsg] = useState(""), [vals, setVals] = useState({});
  useEffect(() => {
    setXml(null); setCx(null); setMsg(""); setVals({});
    api(url).then(t => setXml(typeof t === "string" ? t : null), e => setMsg("Cannot read: " + e.message));
    api(capUrl).then(t => setCx(typeof t === "string" ? t : ""), () => setCx(""));
  }, [url]);
  if (xml == null || cx == null) return html`<div class="s">${msg || "Loading settings…"}</div>`;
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
    try { await api(url, {method: "PUT", headers: full ? {...XH, "X-UI-Full": "1"} : XH, body: serX(d)}); setMsg("Saved."); setVals({}); setXml(serX(d)); onSaved && onSaved(); }
    catch (e) { setMsg("Not saved: " + e.message); }
  };
  const EV_LBL = {CBR: "Constant (CBR)", VBR: "Variable (VBR)", H264: "H.264 (best compatibility)", H265: "H.265 (smaller files)"};
  const ctl = f => {
    const k = f.key;
    if (f.kind === "bool") return html`<input type="checkbox" checked=${String(f.cur) === "true"} onChange=${e => set(k, e.target.checked ? "true" : "false")}/>`;
    if (f.kind === "sel") return html`<select value=${f.cur} onChange=${e => set(k, e.target.value)}>${f.o.map(x => html`<option value=${x}>${f.path[f.path.length - 1] === "maxFrameRate" ? (x / 100) + " fps" : (EV_LBL[x] || x)}</option>`)}${!f.o.includes(f.cur) && html`<option value=${f.cur}>${f.cur}</option>`}</select>`;
    const wide = f.mx - f.mn <= 255;
    return html`<span class="rng2">${wide && html`<input type="range" min=${f.mn} max=${f.mx} value=${f.cur} onInput=${e => set(k, e.target.value)}/>`}<input class="num" type="number" min=${f.mn} max=${f.mx} value=${f.cur} onInput=${e => set(k, e.target.value)}/></span>`;
  };
  const wk = "Video/videoResolutionWidth", hk = "Video/videoResolutionHeight";
  const wg = (groups.Video || []).find(f => f.key === wk), hg = (groups.Video || []).find(f => f.key === hk);
  let resUi = null;
  if (wg && hg) {
    const pairs = wg.o.map((w, i) => w + "x" + hg.o[i]), cur = gv(wk, wg.n) + "x" + gv(hk, hg.n);
    resUi = html`<select value=${cur} onChange=${e => { const [w, h] = e.target.value.split("x"); set(wk, w); set(hk, h); }}>${pairs.map(x => html`<option value=${x}>${x}</option>`)}${!pairs.includes(cur) && html`<option value=${cur}>${cur}</option>`}</select>`;
    groups.Video = groups.Video.filter(f => f.key !== wk && f.key !== hk);
  }
  const FG = {"Video/videoCodecType": "Video format", "Video/videoResolutionWidth": "Video format", "Video/H264Profile": "Video format", "Video/H265Profile": "Video format",
    "Video/videoQualityControlType": "Quality & size", "Video/constantBitRate": "Quality & size", "Video/vbrUpperCap": "Quality & size", "Video/fixedQuality": "Quality & size",
    "Video/maxFrameRate": "Smoothness", "Video/keyFrameInterval": "Smoothness", "Video/GovLength": "Smoothness"};
  const FN = {maxFrameRate: "Frame rate (fps)", keyFrameInterval: "Keyframe interval (ms)", GovLength: "Keyframe gap (frames)", constantBitRate: "Bitrate (kbps)", vbrUpperCap: "Max bitrate (kbps)", videoCodecType: "Video format", videoQualityControlType: "Bitrate mode", fixedQuality: "Image quality", SmartCodec: "Smart compression", SVC: "Scalable video (SVC)"};
  const all = [];
  for (const g of Object.keys(groups)) for (const f of groups[g]) all.push({...f, grp: g === "Video" ? (FG[f.key] || "Advanced") : labelOf(g)});
  if (resUi) all.unshift({res: true, grp: "Video format", key: "res"});
  const order = ["Video format", "Quality & size", "Smoothness", "Advanced"];
  const gnames = Array.from(new Set(all.map(f => f.grp))).sort((x, y) => (order.indexOf(x) + 1 || 99) - (order.indexOf(y) + 1 || 99));
  const lab = f => FN[f.path[f.path.length - 1]] || labelOf(f.path[f.path.length - 1]);
  const rng = f => f.kind === "num" ? f.mn + " – " + f.mx : f.kind === "sel" ? f.o.length + " options" : "";
  return html`<div class="capform">
    ${all.length > 0 && html`<div class="tbl-wrap" style="max-width:820px"><table class="captbl"><thead><tr><th>Setting</th><th>Value</th><th>Range</th></tr></thead>
    ${gnames.map(g => html`<tbody><tr class="cgh"><th colspan="3">${g}</th></tr>
      ${all.filter(f => f.grp === g).map(f => f.res ? html`<tr><td>Resolution</td><td>${resUi}</td><td class="s"></td></tr>` : html`<tr><td>${lab(f)}</td><td>${ctl(f)}</td><td class="s">${rng(f)}</td></tr>`)}</tbody>`)}
    </table></div>`}
    ${!all.length && html`<div class="s">No adjustable settings reported by this camera.</div>`}
    <div class="row"><button class="p" onClick=${save} disabled=${!Object.keys(vals).length}><${Ic} name="check" size=${15}/> Save changes</button> <span class="s">${msg}</span></div>
  </div>`;
}

function VideoCfg() {
  const cams = useCams(), [cam, setCam] = useState(null), [st, setSt] = useState("01");
  const cur = cams.find(c => c.id === cam) || cams[0];
  if (!cur) return html`<div><${PageHead} title="Video settings" sub="Adjust resolution, codec, frame rate, and bitrate."/><div class="soon">Loading…</div></div>`;
  const u = "/ISAPI/Streaming/channels/" + cur.id + st;
  return html`<div><${PageHead} title="Video settings" sub="Adjust resolution, codec, frame rate, and bitrate for each camera stream."/>
    <div class="pb-card"><div class="pbbar"><${CamPick} cams=${cams} cam=${cur.id} setCam=${setCam}/>
      <label style="margin:0;display:inline-flex;align-items:center;gap:8px">Stream <select style="margin:0;width:auto" value=${st} onChange=${e => setSt(e.target.value)}><option value="01">Main stream (HD)</option><option value="02">Sub stream (preview)</option></select></label></div></div>
    <${CapForm} key=${u} url=${u} capUrl=${u + "/capabilities"} only=${["Video"]} skip=${["Video/vbrLowerCap"]} full=${true}/></div>`;
}

function AudioCfg() {
  const cams = useCams(), [cam, setCam] = useState(null);
  const cur = cams.find(c => c.id === cam) || cams[0];
  if (!cur) return html`<div><${PageHead} title="Audio settings" sub="Configure microphone and two-way talk audio."/><div class="soon">Loading…</div></div>`;
  const u = "/ISAPI/Streaming/channels/" + cur.id + "01", t = "/ISAPI/System/TwoWayAudio/channels/" + cur.id;
  return html`<div><${PageHead} title="Audio settings" sub="Configure camera microphone encoding and two-way speaker audio."/>
    <div class="pb-card"><div class="pbbar"><${CamPick} cams=${cams} cam=${cur.id} setCam=${setCam}/></div></div>
    <h2>Audio encoding</h2><${CapForm} key=${u} url=${u} capUrl=${u + "/capabilities"} only=${["Audio"]} full=${true}/>
    <h2>Two-way audio</h2><${CapForm} key=${t} url=${t} capUrl=${t + "/capabilities"} full=${true}/></div>`;
}

function DisplayCfg() {
  const cams = useCams(), [cam, setCam] = useState(null), [rev, setRev] = useState(Date.now());
  const cur = cams.find(c => c.id === cam) || cams[0];
  if (!cur) return html`<div><${PageHead} title="Display settings" sub="Tune brightness, contrast, saturation, and image style."/><div class="soon">Loading…</div></div>`;
  const u = "/ISAPI/Image/channels/" + cur.id;
  return html`<div><${PageHead} title="Display settings" sub="Tune brightness, contrast, sharpness, and night-vision image controls."/>
    <div class="pb-card"><div class="pbbar"><${CamPick} cams=${cams} cam=${cur.id} setCam=${setCam}/><button class="chip" onClick=${() => setRev(Date.now())}>Refresh preview</button></div></div>
    <div class="imgcfg"><div class="imgprev"><div class="snap"><img src=${"/ISAPI/Streaming/channels/" + cur.id + "01/picture?t=" + rev} draggable="false"/></div><div class="s">Preview updates when you click Save changes or Refresh preview.</div></div>
    <${CapForm} key=${u} url=${u} capUrl=${u + "/capabilities"} skip=${["Color/grayScale", "Color/grayScaleMode"]} full=${true} onSaved=${() => setTimeout(() => setRev(Date.now()), 600)}/></div></div>`;
}

const _td = new Date(), _Y = _td.getFullYear(), _M = pad2(_td.getMonth() + 1), _D = pad2(_td.getDate());
const DSTYLES = [
  ["YYYY-MM-DD", `${_Y}-${_M}-${_D}`],
  ["MM-DD-YYYY", `${_M}-${_D}-${_Y}`],
  ["DD-MM-YYYY", `${_D}-${_M}-${_Y}`],
  ["CHR-YYYY-MM-DD", `${_Y}年${_M}月${_D}日`],
  ["CHR-MM-DD-YYYY", `${_M}月${_D}日${_Y}年`],
  ["CHR-DD-MM-YYYY", `${_D}日${_M}月${_Y}年`],
];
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
  if (!cur) return html`<div><${PageHead} title="OSD settings" sub="Customize camera name and timestamp text shown on video."/><div class="soon">Loading…</div></div>`;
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
  return html`<div><${PageHead} title="OSD settings" sub="Select an overlay label, then click anywhere on the image to place it."/>
    <div class="pb-card"><div class="pbbar"><${CamPick} cams=${cams} cam=${cur.id} setCam=${setCam}/></div></div>
    ${!o ? html`<div class="s">${msg || "Loading…"}</div>` : html`<div class="imgcfg"><div class="imgprev">
      <${Snap} cid=${cur.id} box=${box} onClick=${place}>${items.filter(i => i[2].on).map(([k, n, v]) => html`<span class=${"osdm " + (k === sel ? "on" : "")} style=${"left:" + (v.x / o.W * 100) + "%;bottom:" + (v.y / o.H * 100) + "%"} onClick=${e => { e.stopPropagation(); setSel(k); }}>${k === "name" ? n : k === "date" ? "date/time" : (v.t || n)}</span>`)}</${Snap}>
      <div class="s">Click the picture to move the selected text overlay.</div></div>
    <div class="capform">${items.map(([k, n, v]) => html`<div key=${k} class=${"card osdi " + (k === sel ? "sel" : "")} onClick=${() => setSel(k)}>
      <label class="chk"><input type="checkbox" checked=${v.on} onChange=${e => upd(k, {on: e.target.checked})}/> <b>${n}</b></label>
      ${k === "date" && html`<label>Date format<select value=${v.ds} onChange=${e => upd(k, {ds: e.target.value})}>${DSTYLES.map(([val, lbl]) => html`<option value=${val}>${lbl}</option>`)}</select></label>
        <label>Time format<select value=${v.ts} onChange=${e => upd(k, {ts: e.target.value})}><option value="24hour">24 hour</option><option value="12hour">12 hour</option></select></label>
        <label class="chk"><input type="checkbox" checked=${v.wk} onChange=${e => upd(k, {wk: e.target.checked})}/> Display weekday</label>`}
      ${k.startsWith("t") && html`<label>Text<input maxlength="44" value=${v.t} onInput=${e => upd(k, {t: e.target.value})}/></label>`}
      <div class="row" style="margin-top:6px"><span class="s">X</span><input class="num" type="number" min="0" max=${o.W} value=${v.x} onInput=${e => upd(k, {x: +e.target.value})}/><span class="s">Y</span><input class="num" type="number" min="0" max=${o.H} value=${v.y} onInput=${e => upd(k, {y: +e.target.value})}/></div></div>`)}
      <div class="row"><button class="p" onClick=${save}><${Ic} name="check" size=${15}/> Save overlays</button> <span class="s">${msg}</span></div></div></div>`}</div>`;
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
  if (!cur) return html`<div><${PageHead} title="Privacy mask" sub="Black out sensitive areas such as neighbor windows or public streets."/><div class="soon">Loading…</div></div>`;
  const pt = e => { const r = box.current.getBoundingClientRect(); return [Math.max(0, Math.min(sz[0], Math.round((e.clientX - r.left) / r.width * sz[0]))), Math.max(0, Math.min(sz[1], Math.round((e.clientY - r.top) / r.height * sz[1])))]; };
  const down = e => { if (rs.length >= 4) { setMsg("Maximum 4 masked areas."); return; } e.preventDefault(); e.currentTarget.setPointerCapture && e.currentTarget.setPointerCapture(e.pointerId); const p = pt(e); setDrag([p[0], p[1], p[0], p[1]]); };
  const move = e => { if (drag) { const p = pt(e); setDrag([drag[0], drag[1], p[0], p[1]]); } };
  const up = () => { if (drag) { const r = [Math.min(drag[0], drag[2]), Math.min(drag[1], drag[3]), Math.max(drag[0], drag[2]), Math.max(drag[1], drag[3])]; if (r[2] - r[0] > 8 && r[3] - r[1] > 8) setRs(v => v.concat([r])); setDrag(null); } };
  const save = async () => {
    const items = rs.map((r, i) => "<PrivacyMaskRegion><id>" + (i + 1) + "</id><enabled>true</enabled><RegionCoordinatesList>" + [[r[0], r[1]], [r[2], r[1]], [r[2], r[3]], [r[0], r[3]]].map(p => "<RegionCoordinates><positionX>" + p[0] + "</positionX><positionY>" + p[1] + "</positionY></RegionCoordinates>").join("") + "</RegionCoordinatesList></PrivacyMaskRegion>");
    const b = '<?xml version="1.0" encoding="UTF-8"?><PrivacyMask version="2.0" xmlns="http://www.hikvision.com/ver20/XMLSchema"><enabled>' + (rs.length > 0) + '</enabled><normalizedScreenSize><normalizedScreenWidth>' + sz[0] + '</normalizedScreenWidth><normalizedScreenHeight>' + sz[1] + '</normalizedScreenHeight></normalizedScreenSize><PrivacyMaskRegionList size="4">' + items.join("") + "</PrivacyMaskRegionList></PrivacyMask>";
    try { await api(url, {method: "PUT", headers: XH, body: b}); setMsg("Saved."); } catch (x) { setMsg("Not saved: " + x.message); }
  };
  const all = drag ? rs.concat([[Math.min(drag[0], drag[2]), Math.min(drag[1], drag[3]), Math.max(drag[0], drag[2]), Math.max(drag[1], drag[3])]]) : rs;
  return html`<div><${PageHead} title="Privacy mask" sub="Drag rectangles on the image with your mouse or finger to block private areas (up to 4)."/>
    <div class="pb-card"><div class="pbbar"><${CamPick} cams=${cams} cam=${cur.id} setCam=${setCam}/></div></div>
    ${xml == null ? html`<div class="s">${msg || "Loading…"}</div>` : html`<div class="card">
      <div class="snap draw" ref=${box} onPointerDown=${down} onPointerMove=${move} onPointerUp=${up} onPointerCancel=${up}><img src=${"/ISAPI/Streaming/channels/" + cur.id + "01/picture?t=" + Date.now()} draggable="false"/>
        <svg viewBox=${"0 0 " + sz[0] + " " + sz[1]} preserveAspectRatio="none" class="shape">${all.map(r => html`<rect x=${r[0]} y=${r[1]} width=${r[2] - r[0]} height=${r[3] - r[1]}/>`)}</svg></div>
      <div class="row"><button onClick=${() => setRs(v => v.slice(0, -1))}>Undo area</button><button onClick=${() => setRs([])}>Clear all</button><button class="p" onClick=${save}><${Ic} name="check" size=${15}/> Save mask</button> <span class="s">${msg}</span></div>
    </div>`}</div>`;
}

// ---------- Intercom & PTZ ----------
function ulaw(x) { const s = x < 0 ? 0x80 : 0; let m = Math.min(Math.abs(Math.round(x * 32767)), 32635) + 132, e = 7; for (let k = 0x4000; (m & k) === 0 && e > 0; k >>= 1) e--; return ~(s | (e << 4) | ((m >> (e + 3)) & 15)) & 255; }
function useTalk(cam) {
  const [on, setOn] = useState(false), [err, setErr] = useState(""), r = useRef(null);
  const post = (op, d) => api("/poc/intercom/talk", {method: "POST", body: JSON.stringify({cam, op, d})});
  const stop = async () => { const x = r.current; r.current = null; setOn(false); if (x) { x.node.disconnect(); x.ctx.close(); x.stream.getTracks().forEach(t => t.stop()); } try { await post("stop"); } catch (e) {} };
  const start = async () => {
    setErr("");
    try {
      if (!navigator.mediaDevices) throw new Error("Microphone requires HTTPS");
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
  return html`<span><button class=${"chip btn-talk" + (on ? " on" : "")} onClick=${tog} title="Speak through the door station"><${Ic} name="mic" size=${15}/> ${on ? "Stop talking" : "Talk"}</button>${err && html`<span class="err" style="margin-left:8px">${err}</span>`}</span>`;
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
  const [msg, setMsg] = useState(""), [sp, setSp] = useState(50), [ps, setPs] = useState("");
  const adm = me && me.level === "Administrator";
  const list = ((d["/poc/ptz"] || {}).ptz) || [];
  const act = async (body, okMsg = "OK") => {
    try { const r = await api("/poc/ptz", {method: "POST", body: JSON.stringify(body)}); setMsg(r.ok ? okMsg : "Could not move camera."); } catch (e) { setMsg("Error: " + e.message); }
    setTimeout(() => setMsg(""), 4000);
  };
  const hold = (cam, pan, tilt) => ({
    onPointerDown: e => { e.preventDefault(); e.currentTarget.setPointerCapture && e.currentTarget.setPointerCapture(e.pointerId); act({cam, cmd: "move", pan, tilt, zoom: 0, duration: 8}, "Moving…"); },
    onPointerUp: () => act({cam, cmd: "stop"}, "Stopped"),
    onPointerCancel: () => act({cam, cmd: "stop"}, "Stopped"),
  });
  return html`<div>
    <${PageHead} title="PTZ control" sub="Hold an arrow to move the camera, release to stop. Jump to saved viewpoints below."/>
    ${err && html`<div class="err">${err}</div>`}
    ${!list.length && !err && html`<${Empty} icon="ptz" title="No PTZ cameras found" text="Cameras that support pan, tilt, or zoom will appear here automatically."/>`}
    ${list.map(c => html`<div class="card" key=${c.id} style="margin-bottom:18px">
      <div class="card-hd"><span class="t"><${Ic} name="ptz" size=${17}/> ${c.name}</span>${msg && html`<span class="pill teal" style="margin:0">${msg}</span>`}</div>
      <div class="ic-layout">
        <div class="icview"><${Player} n=${c.id * 100 + 1} active=${true}/></div>
        ${adm ? html`<div class="card" style="background:var(--card-alt)">
          <div class="ptz-dpad" style="touch-action:none">
            <div></div><button ...${hold(c.id, 0, sp)} aria-label="Up">▲</button><div></div>
            <button ...${hold(c.id, -sp, 0)} aria-label="Left">◀</button>
            <button class="p" onClick=${() => act({cam: c.id, cmd: "stop"}, "Stopped")} aria-label="Stop">■</button>
            <button ...${hold(c.id, sp, 0)} aria-label="Right">▶</button>
            <div></div><button ...${hold(c.id, 0, -sp)} aria-label="Down">▼</button><div></div>
          </div>
          <label>Move speed: <b>${sp}%</b><input style="width:100%" type="range" min="10" max="100" value=${sp} onInput=${e => setSp(+e.target.value)}/></label>
          ${(c.presets || []).length > 0 && html`<div class="row" style="margin-top:10px">
            <select style="flex:1;margin:0" onChange=${e => { e.target.value && act({cam: c.id, cmd: "preset_goto", preset: +e.target.value}, "Moving to preset…"); e.target.value = ""; }}><option value="">Go to saved viewpoint…</option>${c.presets.map(x => html`<option value=${x.id}>${x.name} (#${x.id})</option>`)}</select>
          </div>`}
          <div class="preset-inline">
            <input type="number" min="1" max="255" placeholder="Slot #" value=${ps} onInput=${e => setPs(e.target.value)}/>
            <button class="sm" disabled=${!ps || +ps < 1 || +ps > 255} onClick=${() => { act({cam: c.id, cmd: "preset_set", preset: +ps}, "Saved viewpoint #" + ps); setPs(""); }}>Save current view</button>
          </div>
        </div>` : html`<div class="s">Only administrator accounts can move PTZ cameras.</div>`}
      </div>
    </div>`)}
  </div>`;
}

const dn = (c, n) => (c.doorNames || {})[n] || "door " + n;
const ACS_HUMAN = {"5/1": "Unlocked by card", "5/21": "Door unlocked", "5/22": "Door locked", "5/75": "Doorbell / button pressed", "5/76": "Unlocked from app"};
const acsLabel = e => ACS_HUMAN[e.major + "/" + e.minor] || "Door event (" + e.major + "/" + e.minor + ")";
function Intercom({me}) {
  const [askModal, confirmModal] = useConfirm();
  const [d, err] = usePoll(["/poc/intercom"], 3000);
  const [hist, setHist] = useState({}), [msg, setMsg] = useState(""), [talk, setTalk] = useState({});
  const adm = me && me.level === "Administrator";
  const list = ((d["/poc/intercom"] || {}).intercoms) || [];
  useEffect(() => { const ld = () => list.forEach(c => api("/poc/intercom/history?cam=" + c.id + "&n=40").then(h => setHist(x => ({...x, [c.id]: h})), () => {})); ld(); const i = setInterval(ld, 10000); return () => clearInterval(i); }, [list.map(c => c.id).join()]);
  const act = async (path, body, askText, okLabel = "Confirm") => {
    if (askText && !(await askModal("Please confirm", askText, okLabel))) return;
    try { const r = await api(path, {method: "POST", body: JSON.stringify(body)}); setMsg(r.ok ? "Done!" : "Could not complete this action. Please try again."); } catch (e) { setMsg("Error: " + e.message); }
    setTimeout(() => setMsg(""), 5000);
  };
  const CALL = {idle: "Ready", ring: "Ringing!", onCall: "In call", unknown: "Checking…"};
  const DOOR = {open: "Open", closed: "Closed", alwaysOpen: "Always open", unknown: "No sensor"};
  return html`<div>
    <${PageHead} title="Intercom" sub="See who is at the door, talk to visitors, and unlock the gate."/>
    ${err && html`<div class="err">${err}</div>`}
    ${!list.length && !err && html`<${Empty} icon="bell" title="No intercom connected" text="Add a Hikvision door station (for example DS-KV6113 or DS-KV8113) as a camera to use it here."/>`}
    ${list.map(c => html`<div class="card" key=${c.id} style="margin-bottom:18px">
      <div class="card-hd">
        <span class="t"><${Ic} name="bell" size=${18}/> ${c.name || "Intercom"}</span>
        <span class=${"pill " + (c.call === "ring" ? "warn" : c.call === "onCall" ? "ok" : "")} style="margin:0"><span class=${"dot " + (c.call === "ring" ? "warn pulse" : c.call === "onCall" ? "ok pulse" : "ok")}></span>${CALL[c.call] || c.call}</span>
      </div>
      <div class="ic-layout">
        <div class="icview"><${Player} n=${c.id * 100 + 1} active=${true} audio=${!!talk[c.id]}/></div>
        <div>
          <div class="ic-stat-grid">
            ${(c.doors || []).map(x => html`<div class="ic-stat" key=${x.no}><small>${dn(c, x.no)}</small><b>${DOOR[x.state] || x.state}</b></div>`)}
            <div class="ic-stat"><small>Status</small><b>${c.netStatus || "Online"}</b></div>
          </div>
          ${adm ? html`<div class="ic-actions">
            ${(c.doors || []).filter(x => x.no === 1).map(x => html`<button class="chip btn-door" onClick=${() => act("/poc/intercom/door", {cam: c.id, door: x.no, cmd: "open"}, "Open " + dn(c, x.no) + "?")}><${Ic} name="door" size=${16}/> Open ${dn(c, x.no)}</button>`)}
            <button class="chip btn-talk" title="Plays your delivery message and unlocks the gate" onClick=${() => act("/poc/intercom/courier", {cam: c.id}, "Play your delivery message and unlock door 1?")}><${Ic} name="package" size=${15}/> Courier mode</button>
            <${TalkBtn} cam=${c.id} onTalk=${v => setTalk(t => t[c.id] === v ? t : {...t, [c.id]: v})}/>
            ${c.call !== "idle" && html`<button class="chip on" onClick=${() => act("/poc/intercom/call", {cam: c.id, cmd: "answer"})}><${Ic} name="phone" size=${15}/> Answer</button>
              <button class="chip danger" onClick=${() => act("/poc/intercom/call", {cam: c.id, cmd: "reject"})}>Reject</button>
              <button class="chip danger" onClick=${() => act("/poc/intercom/call", {cam: c.id, cmd: "hangUp"})}>Hang up</button>`}
          </div>` : html`<div class="s">View-only account — ask an administrator to unlock the door or talk through the panel.</div>`}
          ${adm && html`<p class="s" style="margin-top:8px"><b>Courier mode</b> plays your saved delivery message and briefly unlocks the gate.</p>`}
          ${msg && html`<p class="msg-ok" style="margin-top:8px">${msg}</p>`}
          ${c.openDuration && html`<p class="s" style="margin-top:6px">Lock stays unlocked for ${c.openDuration} s after opening.</p>`}
          <details class="ic-hist"><summary>Technical details</summary>
            <p class="s" style="margin:6px 0 0">Model: ${c.device && c.device.model || "–"} · Firmware: ${c.device && c.device.firmware || "–"} · SIP: ${c.sipStatus || "–"} · SD card: ${c.TFCardStatus || "–"}</p>
          </details>
        </div>
      </div>
      <details class="ic-hist"><summary>Recent door activity ${hist[c.id] ? "(" + Math.min(20, ((hist[c.id] || {}).items || []).length) + ")" : ""}</summary>
        <div class="evlist">${((hist[c.id] || {}).items || []).slice(0, 20).map((e, i) => html`<div class="evrow" key=${i}><span class="evt" title=${"Code " + e.major + "/" + e.minor}>${acsLabel(e)}</span><span class="evc">Door ${e.door || "–"}</span><span class="evw">${(e.time || "").replace("T", " ").slice(0, 19)}</span><span class="evd">${e.host === "app" ? "App" : e.host === "local" ? "Panel" : "Network"}</span><span></span></div>`)}</div>
      </details>
    </div>`)}
    ${confirmModal}
  </div>`;
}

// ---------- Shell, Navigation & Error Boundary ----------
const TABS = [["system", "System"], ["live", "Live"], ["intercom", "Intercom"], ["ptz", "PTZ"], ["playback", "Playback"], ["events", "Events"], ["faces", "Faces"], ["eventcfg", "Event settings"], ["manual", "Manual"]];
function Soon({name}) { return html`<div><${PageHead} title=${name}/><${Empty} icon="info" title="Coming soon" text="This section is planned for a future release."/></div>`; }

function Boundary({children}) {
  const [err] = useErrorBoundary(e => {
    console.error(e);
    try { if (!sessionStorage.getItem("nvrReloaded")) { sessionStorage.setItem("nvrReloaded", "1"); setTimeout(() => location.reload(), 50); } } catch (x) {}
  });
  if (!err) setTimeout(() => { try { sessionStorage.removeItem("nvrReloaded"); } catch (x) {} }, 3000);
  return err ? html`<${Empty} icon="alert" title="Something went wrong" text=${String(err && err.message || err) + " — Please reload the page."}/>` : children;
}

const parseRoute = () => { const p = location.hash.slice(2).split("?")[0].split("/").map(x => { try { return decodeURIComponent(x); } catch { return x; } }); return [p[0] || "live", p.slice(1)]; };
const enc = encodeURIComponent;

function NavTree({tab, sub, me, onNav}) {
  const [q, setQ] = useState(""), [open, setOpen] = useState({});
  const [caps, setCaps] = useState({}), [cams, setCams] = useState([]);
  useEffect(() => { api("/poc/capabilities").then(setCaps, () => {}); api("/poc/status").then(s => setCams(s.cams || []), () => {}); }, []);
  const supported = cap => cams.some(c => c.enabled && (cap === "*" || cap === "vloss" || ((caps[String(c.id)] || {}).f || []).includes(cap)));
  const adm = me && me.level === "Administrator";
  const sections = [
    {label: "Monitoring", items: [
      {k: "live", n: "Live view", ic: "grid", h: "#/live"},
      {k: "intercom", n: "Intercom", ic: "bell", h: "#/intercom"},
      ...(supported("ptz") ? [{k: "ptz", n: "PTZ control", ic: "ptz", h: "#/ptz"}] : []),
      {k: "playback", n: "Playback", ic: "play", h: "#/playback"},
      {k: "events", n: "Events", ic: "events", h: "#/events"},
      {k: "faces", n: "Faces", ic: "face", h: "#/faces"},
    ]},
    {label: "Settings", items: [
      {k: "system", n: "System", ic: "system", kids: sysSubs(adm).map(([k, n]) => ({n, h: "#/system/" + k, on: tab === "system" && (sub[0] || "Overview") === k}))},
      {k: "cammgmt", n: "Cameras & rules", ic: "camera", act: ["video", "image", "eventcfg"].includes(tab) || (tab === "system" && (sub[0] === "Cameras" || sub[0] === "Schedule")), kids: [
        {n: "All cameras", h: "#/system/Cameras", on: tab === "system" && sub[0] === "Cameras"},
        ...(adm ? [{n: "Recording schedule", h: "#/system/Schedule", on: tab === "system" && sub[0] === "Schedule"}] : []),
        {hd: "Video & Audio"}, ...[["Video", "video"], ["Audio", "audio"]].map(([n, h]) => ({n, ind: 1, grp: "Video & Audio", h: "#/video/" + h, on: tab === "video" && (sub[0] || "video") === h})),
        {hd: "Image"}, ...[["Display settings", "display"], ["OSD overlays", "osd"], ["Privacy mask", "privacy"]].map(([n, h]) => ({n, ind: 1, grp: "Image", h: "#/image/" + h, on: tab === "image" && (sub[0] || "display") === h})),
        {hd: "Event detection"}, ...EVCFG.flatMap(([g, items]) => items.map(([n, c], i) => ({n, ind: 1, grp: "Events › " + g, h: "#/eventcfg/" + enc(g) + "/" + i, off: !supported(c),
          on: tab === "eventcfg" && (sub[0] || "Basic Event") === g && +(sub[1] || 0) === i}))),
      ]},
    ]},
    {label: "Help", items: [
      {k: "manual", n: "User manual", ic: "book", h: "#/manual"},
    ]},
  ];
  const f = q.trim().toLowerCase(), m = x => x.toLowerCase().includes(f);
  const isOpen = t => f ? true : (open[t.k] !== undefined ? open[t.k] : (t.act != null ? t.act : tab === t.k));
  const filtered = sections.map(sec => ({
    label: sec.label,
    rows: sec.items.map(t => {
      if (!t.kids) return (!f || m(t.n)) ? {t, kids: null} : null;
      const kids = f ? t.kids.filter(k => !k.hd && (m(k.n) || m(t.n) || (k.grp && m(k.grp)))) : t.kids;
      return !f || kids.length ? {t, kids} : null;
    }).filter(Boolean)
  })).filter(sec => sec.rows.length);

  return html`<div class="nv-search-wrap">
    <${Ic} name="search" size=${15}/>
    <input class="nvsearch" type="search" placeholder="Find a page or setting…" value=${q} onInput=${e => setQ(e.target.value)}/>
  </div>
  <div class="nvtree">
    ${filtered.map(sec => html`<div key=${sec.label}>
      ${!f && html`<div class="nv-sec">${sec.label}</div>`}
      ${sec.rows.map(({t, kids}) => !kids
        ? html`<a key=${t.k} class=${"nvl" + (tab === t.k ? " on" : "")} href=${t.h} onClick=${onNav}><${Ic} name=${t.ic} size=${17}/><span>${t.n}</span></a>`
        : html`<div key=${t.k} class="nvg">
            <a class=${"nvl nvp" + ((t.act != null ? t.act : tab === t.k) ? " nvcur" : "")} href=${kids.length ? kids[0].h : "#/" + t.k} onClick=${e => { if (!f) { e.preventDefault(); setOpen({...open, [t.k]: !isOpen(t)}); } }}>
              <${Ic} name=${t.ic} size=${17}/><span>${t.n}</span>
              <span class="nvcar"><${Ic} name=${isOpen(t) ? "chevD" : "chevR"} size=${15}/></span>
            </a>
            ${isOpen(t) && html`<div class="nv-kids">${kids.map(k => k.hd ? html`<div class="nvh">${k.hd}</div>` : html`<a class=${"nvk" + (k.ind ? " nvi" : "") + (k.on ? " on" : "") + (k.off ? " off" : "")} href=${k.h} onClick=${onNav} title=${k.off ? "No camera supports this feature" : ""}>${k.grp && f ? k.grp + " › " : ""}${k.n}</a>`)}</div>`}
          </div>`)}
    </div>`)}
    ${f && !filtered.length && html`<div class="nv-empty">No matching settings found.</div>`}
  </div>`;
}

function Shell({onLogout, me, onRelogin}) {
  const [[tab, sub], setR] = useState(parseRoute);
  const [drawer, setDrawer] = useState(false);
  const [theme, setTheme] = useState(getSavedTheme);
  useEffect(() => { const f = () => { setR(parseRoute()); setDrawer(false); }; addEventListener("hashchange", f); return () => removeEventListener("hashchange", f); }, []);
  const cycleTheme = () => {
    const next = isDarkEffective(theme) ? "light" : "dark";
    setTheme(next); applyTheme(next);
    try { localStorage.setItem("cv.theme", next); } catch {}
  };
  const name = (TABS.find(t => t[0] === tab) || TABS[0])[1];
  const ev = [sub[0] || "Basic Event", +(sub[1] || 0)];
  const initial = (me && me.user ? me.user[0] : "A").toUpperCase();
  return html`<div class="shell">
    <div class="mob-top">
      <a href="#/live"><img src="/ui/logo-light.svg" alt="CATvision"/></a>
      <button class="mob-menu-btn" onClick=${() => setDrawer(true)} aria-label="Open menu"><${Ic} name="menu" size=${20}/></button>
    </div>
    <div class=${"side-backdrop" + (drawer ? " open" : "")} onClick=${() => setDrawer(false)}></div>
    <nav class=${"side" + (drawer ? " open" : "")} aria-label="Main navigation">
      <div class="side-brand">
        <a href="#/live" onClick=${() => setDrawer(false)}><img src="/ui/logo-light.svg" alt="CATvision"/></a>
        <button class="side-close" onClick=${() => setDrawer(false)} aria-label="Close menu"><${Ic} name="x" size=${18}/></button>
      </div>
      <${NavTree} tab=${tab} sub=${sub} me=${me} onNav=${() => setDrawer(false)}/>
      <div class="side-foot">
        <div class="side-user">
          <div class="avatar">${initial}</div>
          <div class="side-user-meta">
            <div class="side-user-name">${me.user}</div>
            <div class="side-user-role">${me.level === "Administrator" ? "Administrator" : "Viewer"}</div>
          </div>
        </div>
        <div class="side-foot-acts">
          <button type="button" class="side-btn" onClick=${cycleTheme} title="Switch light / dark theme">
            <${Ic} name=${isDarkEffective(theme) ? "sun" : "moon"} size=${14}/> ${isDarkEffective(theme) ? "Light" : "Dark"}
          </button>
          <button type="button" class="side-btn" onClick=${async () => { await api("/poc/logout", {method: "POST"}); onLogout(); }}>
            <${Ic} name="logout" size=${14}/> Log out
          </button>
        </div>
      </div>
    </nav>
    <main class="main"><${Boundary} key=${tab + "/" + sub.join("/")}>${tab === "system" ? html`<${Dashboard} me=${me} onRelogin=${onRelogin} sub=${sub[0]}/>` : tab === "live" ? html`<${Live}/>` : tab === "intercom" ? html`<${Intercom} me=${me}/>` : tab === "ptz" ? html`<${Ptz} me=${me}/>` : tab === "playback" ? html`<${Playback} key=${location.hash}/>` : tab === "events" ? html`<${Events}/>` : tab === "faces" ? html`<${Faces}/>` : tab === "eventcfg" ? html`<${EventCfg} sel=${ev}/>` : tab === "video" ? (sub[0] === "audio" ? html`<${AudioCfg}/>` : html`<${VideoCfg}/>`) : tab === "image" ? (sub[0] === "osd" ? html`<${OsdCfg}/>` : sub[0] === "privacy" ? html`<${PrivacyCfg}/>` : html`<${DisplayCfg}/>`) : tab === "manual" ? html`<${Manual} slug=${sub[0] || "home"}/>` : html`<${Soon} name=${name}/>`}</${Boundary}></main>
    <nav class="mob-nav" aria-label="Quick navigation">
      <a class=${tab === "live" ? "on" : ""} href="#/live"><${Ic} name="grid" size=${19}/><span>Live</span></a>
      <a class=${tab === "intercom" ? "on" : ""} href="#/intercom"><${Ic} name="bell" size=${19}/><span>Door</span></a>
      <a class=${tab === "playback" ? "on" : ""} href="#/playback"><${Ic} name="play" size=${19}/><span>Playback</span></a>
      <a class=${tab === "events" ? "on" : ""} href="#/events"><${Ic} name="events" size=${19}/><span>Events</span></a>
      <button onClick=${() => setDrawer(true)}><${Ic} name="more" size=${19}/><span>More</span></button>
    </nav>
  </div>`;
}

function App() {
  const [me, setMe] = useState(undefined);
  const [setup, setSetup] = useState(false);
  const [theme, setTheme] = useState(getSavedTheme);
  const toggleTheme = () => {
    const next = isDarkEffective(theme) ? "light" : "dark";
    setTheme(next); applyTheme(next);
    try { localStorage.setItem("cv.theme", next); } catch {}
  };
  const check = () => api("/poc/me").then(r => setMe(r.user ? r : null), () => setMe(null));
  useEffect(() => { api("/poc/setup").then(r => setSetup(!!r.needed), () => {}).then(check); }, []);
  if (me === undefined) return null;
  if (!me && setup) return html`<${Setup} theme=${theme} onToggleTheme=${toggleTheme} onOk=${() => { setSetup(false); check(); }}/>`;
  return me ? html`<${Shell} me=${me} onRelogin=${() => setMe(null)} onLogout=${() => setMe(null)}/>` : html`<${Login} theme=${theme} onToggleTheme=${toggleTheme} onOk=${check}/>`;
}
render(html`<${App}/>`, document.getElementById("app"));
