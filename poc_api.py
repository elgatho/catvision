"""Funkcje JSON dla /poc/*: status, zasoby, logi, about, enabled, capabilities."""
import subprocess, json, threading, time, sys, argparse, hashlib, os, secrets, re, mimetypes
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from xml.sax.saxutils import escape

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import db as _dbm
import conf
import mailer, mqttha
import cams, playback, storage, events
import camproxy

# ---------- System > Maintenance (logi, zasoby, status) ----------
LOG_FILE = os.environ.get("NVR_LOG", "/data/logs/nvr.log")
_SVC_SCRIPTS = {"relay.py": "relay", "isapi_server.py": "api", "ws_stream.py": "ws", "sdk_server.py": "sdk", "recorder.py": "recorder", "motion.py": "motion", "aio.py": "aio"}
_RES = {"ts": 0, "svc": {}}
_T0 = time.time()


def _proc_table():
    out, tck = {}, os.sysconf("SC_CLK_TCK")
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        try:
            st = open(f"/proc/{d}/stat").read()
            r = st[st.rindex(")") + 2:].split()
            cmd = open(f"/proc/{d}/cmdline", "rb").read().split(b"\0")
            out[int(d)] = (int(r[1]), (int(r[11]) + int(r[12])) / tck, int(r[21]) * os.sysconf("SC_PAGE_SIZE"),
                           " ".join(c.decode(errors="replace") for c in cmd if c), cmd[0].decode(errors="replace"))
        except Exception:
            pass
    return out


def _svc_of(pid, tab):
    seen = 0
    while pid in tab and seen < 10:
        for sc, nm in _SVC_SCRIPTS.items():
            if sc in tab[pid][3].split("/")[-1].split(" ")[0] or ("/" + sc) in tab[pid][3]:
                return nm
        pid, seen = tab[pid][0], seen + 1
    return None


def res_sampler():
    prev, pt = {}, time.time()
    while True:
        time.sleep(2)
        tab, now = _proc_table(), time.time()
        svc, dt = {}, max(now - pt, 0.1)
        for pid, (pp, cpu, rss, cmd, exe) in tab.items():
            nm = _svc_of(pid, tab)
            if not nm:
                continue
            e = svc.setdefault(nm, {"cpu": 0.0, "rss": 0, "procs": 0, "ffmpeg": 0})
            e["rss"] += rss; e["procs"] += 1
            if os.path.basename(exe) == "ffmpeg":
                e["ffmpeg"] += 1
            if pid in prev:
                e["cpu"] += max(0.0, cpu - prev[pid]) / dt * 100
        _RES["svc"], _RES["ts"] = svc, now
        prev, pt = {p: v[1] for p, v in tab.items()}, now


def resources_json():
    import shutil
    mem = {}
    for l in open("/proc/meminfo"):
        k, v = l.split(":"); mem[k] = int(v.split()[0]) * 1024
    cg = {}
    for k, f in (("current", "/sys/fs/cgroup/memory.current"), ("max", "/sys/fs/cgroup/memory.max")):
        try:
            cg[k] = int(open(f).read().strip())
        except Exception:
            pass
    du = shutil.disk_usage("/data")
    return json.dumps({"ts": _RES["ts"], "cpus": os.cpu_count(), "load": os.getloadavg(),
                       "svc": _RES["svc"], "mem_total": mem.get("MemTotal"), "mem_avail": mem.get("MemAvailable"),
                       "cg": cg, "disk": {"total": du.total, "used": du.used, "free": du.free}})


_RED = [
    # XML: <password>..</password>, <sharedKey>, <userName>; JSON z kontroli dostepu: nazwisko, karta, nr pracownika
    (re.compile(r"(?i)(<(?:\w+:)?\w*(?:password|passwd|username|sharedkey|presharekey|secretkey|token)(?:\s[^<>]*)?>)[^<]+(?=</)"), r"\1***"),
    (re.compile(r'(?i)("(?:name|cardNo|employeeNo(?:String)?|userName)"\s*:\s*")[^"]+(?=")'), r"\1***"),
    (re.compile(r"(?i)(\b[a-z][a-z0-9+.-]*://[^\s/:@]*):[^\s/@]+@"), r"\1:***@"),
    (re.compile(r"(?i)((?:pass(?:word|wd)?|pwd|secret|token|auth(?:orization)?|cookie|session|api[_-]?key|private[_-]?key|p256dh|vapid)[\"']?\s*[:=]\s*[\"']?)(?:(?:Basic|Bearer|Digest)\s+)?[^\s\"',;&}]+"), r"\1***"),
    (re.compile(r"(?i)\b((?:set-)?cookie|authorization)(\s*:\s*).*"), r"\1\2***"),
    (re.compile(r"(?i)(response=\")[^\"]+"), r"\1***"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)", re.S), "***PRIVATE KEY***"),
]


def redact(text):
    for rx, rep in _RED:
        text = rx.sub(rep, text)
    return text


def logs_export():
    """Pelny, zanonimizowany (bez hasel/tokenow) pakiet diagnostyczny do zgloszenia na GitHub."""
    try:
        ab = json.loads(about_json())
    except Exception:
        ab = {}
    hdr = ["CATvision diagnostic log", "build: %s (%s)" % (ab.get("build"), ab.get("built")),
           "python: %s, ffmpeg: %s, kernel: %s, cpus: %s" % (ab.get("python"), ab.get("ffmpeg"), ab.get("kernel"), ab.get("cpus")),
           "cameras: %s/%s" % (ab.get("cams"), ab.get("max_cams")), "exported: " + time.strftime("%Y-%m-%d %H:%M:%S %z"),
           "passwords, tokens and cookies are masked; IP addresses are NOT - review before posting publicly", "-" * 60]
    try:
        for c in cams.list_cams():
            hdr.append("cam %s: proto=%s addr=%s:%s user=%s" % (c.get("id"), c.get("proto"), c.get("ip"), c.get("port"), c.get("user")))
    except Exception:
        pass
    hdr.append("-" * 60)
    return redact("\n".join(hdr) + "\n" + logs_text(5000))


def logs_text(n=500, svc="", q=""):
    try:
        with open(LOG_FILE, "rb") as f:
            f.seek(0, 2); sz = f.tell(); f.seek(max(0, sz - 2_000_000)); lines = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return "(brak pliku logow %s - kontener uruchomiony bez aio.py?)" % LOG_FILE
    if svc:
        lines = [l for l in lines if l.startswith("[%s]" % svc)]
    if q:
        lines = [l for l in lines if q.lower() in l.lower()]
    return redact("\n".join(lines[-n:]))


_FFV = []


def about_json():
    import platform, socket
    if not _FFV:
        try:
            _FFV.append(subprocess.run([os.environ.get("FFMPEG", "ffmpeg"), "-version"], capture_output=True, text=True, timeout=5).stdout.split("\n")[0].split(" Copyright")[0])
        except Exception:
            _FFV.append("?")
    try:
        cc = os.stat("/.dockerenv").st_ctime
    except OSError:
        cc = _T0
    n = len(cams.list_cams())
    return json.dumps({"name": "NVR-PoC", "serial": "PoC0000000001", "build": os.environ.get("NVR_BUILD", "dev"),
                       "built": os.environ.get("NVR_BUILT", ""), "container_created": cc, "started": _T0,
                       "container_id": socket.gethostname(), "python": platform.python_version(), "ffmpeg": _FFV[0],
                       "kernel": platform.release(), "cpus": os.cpu_count(), "cams": n, "max_cams": cams.MAX_CH, "now": time.time()})


def status_json():
    import sqlite3, shutil
    now = time.time()
    hb, ev = {}, []
    try:
        c = _dbm.connect(os.path.join(playback.REC_DIR, "events.db"))
        hb = {r[0]: r[1] for r in c.execute("SELECT cam,ts FROM src")}
        ev = [list(r) for r in c.execute("SELECT cam,type,start,end FROM ev ORDER BY start DESC LIMIT 10")]
    except Exception:
        pass
    rec = {}
    try:
        ci = _dbm.connect(os.path.join(playback.REC_DIR, "index.db"))
        rec = {r[0]: r[1] for r in ci.execute("SELECT cam,MAX(CASE WHEN closed=0 THEN ? ELSE end END) FROM rec GROUP BY cam", (now,))}
    except Exception:
        pass
    caps = {}
    try:
        caps = json.loads(caps_json())
    except Exception:
        pass
    cl = []
    try: rr = cams.restart_counts()
    except Exception: rr = {}
    for c_ in cams.list_cams():
        cl.append({"id": c_["id"], "name": c_.get("name"), "ip": c_.get("ip"), "enabled": bool(c_.get("enabled", 1)), "proto": c_.get("proto") or "ISAPI",
                   "restarts": (rr.get(c_["id"]) or [0, 0]), "events_age": (now - hb[c_["id"]]) if c_["id"] in hb else None, "rec_age": (now - rec[c_["id"]]) if rec.get(c_["id"]) else None, "funcs": (caps.get(str(c_["id"])) or {}).get("f", []),
                   "model": cams.device_info(c_).get("model", ""), "firmware": cams.device_info(c_).get("firmware", "")})
    up = 0
    try:
        up = float(open("/proc/uptime").read().split()[0]) - int(open("/proc/1/stat").read().rsplit(")", 1)[1].split()[19]) / os.sysconf("SC_CLK_TCK")
    except Exception:
        up = now - _T0
    du = shutil.disk_usage("/data")
    return json.dumps({"now": now, "uptime": up, "api_uptime": now - _T0, "cams": cl, "events": ev,
                       "services": sorted(_RES["svc"].keys()), "disk": {"total": du.total, "free": du.free},
                       "image": os.environ.get("NVR_IMAGE", "")})



def enabled_json():
    return json.dumps({str(c["id"]): bool(c.get("enabled", 1)) for c in cams.list_cams()})


def auth_json():
    return json.dumps(cams.auth_list())


def caps_json():
    """{cam: {"f": [...], "ts": ...}} dla kamer z zapisanym wynikiem; brakujace/zmienione dostaja probe w tle."""
    saved, out = camproxy._cap_load(), {}
    for c in cams.list_cams():
        r = saved.get(c["id"])
        if r and r[0] == camproxy._cap_sig(c):
            out[str(c["id"])] = {"f": [x for x in (r[2] or "").split(",") if x], "ts": r[1]}
        else:
            threading.Thread(target=camproxy.cap_probe, args=(c["id"],), daemon=True).start()
    return json.dumps(out)


def timeline_json(cam, day):
    """Os czasu doby (czas lokalny): zakresy nagran (polaczone) i zdarzenia. day = YYYY-MM-DD."""
    t0 = time.mktime(time.strptime(day, "%Y-%m-%d")); t1 = t0 + 86400
    rows = sorted((r[1], r[2]) for r in playback._rows(cam, t0, t1))
    rec = []
    for a, b in rows:
        a, b = max(a, t0), min(b, t1)
        if rec and a - rec[-1][1] <= 3: rec[-1][1] = max(rec[-1][1], b)
        else: rec.append([a, b])
    ev = []
    try:
        c = _dbm.connect(os.path.join(playback.REC_DIR, "events.db"))
        events._evdb()   # ensure target_type column exists on pre-existing events.db
        ev = [list(r) for r in c.execute("SELECT type,start,end,COALESCE(target_type,'') FROM ev WHERE cam=? AND end>=? AND start<=? ORDER BY start", (cam, t0, t1))]
    except Exception:
        pass
    pre = 5
    try: pre = storage.schedule_mode(cam, t0 + 43200, None, 1)[1]
    except Exception: pass
    return json.dumps({"t0": t0, "t1": t1, "rec": rec, "ev": ev, "pre": pre, "now": time.time()})


def export_mp4(cam, t0, t1, stream=0):
    """Eksport zakresu [t0,t1] (epoch) do MP4 (-c copy). Audio is re-encoded to AAC for MP4 compatibility.
    Zwraca sciezke pliku tymczasowego albo None."""
    import tempfile
    rows = playback._rows(cam, t0, t1)
    if not rows: return None
    off = max(0.0, t0 - rows[0][1])
    lst = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False)
    for r in rows: lst.write("file '%s'\n" % r[0].replace("'", "'\\''"))
    lst.close()
    out = tempfile.NamedTemporaryFile(suffix=".mp4", delete=False); out.close()
    try:
        # -map 0:v:0 -map 0:a? -c:v copy -c:a aac: video copied, audio re-encoded from G.711/etc to AAC
        r = subprocess.run([os.environ.get("FFMPEG", "ffmpeg"), "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst.name,
                            "-ss", "%.2f" % off, "-t", "%.2f" % (t1 - t0),
                            "-map", "0:v:0", "-map", "0:a?",
                            "-c:v", "copy", "-c:a", "aac",
                            "-movflags", "+faststart", out.name],
                           capture_output=True, timeout=300)
        if r.returncode != 0 or os.path.getsize(out.name) < 1000:
            print("export: ffmpeg", r.stderr.decode(errors="replace")[-300:], flush=True)
            os.unlink(out.name); return None
        return out.name
    finally:
        os.unlink(lst.name)


def events_json(cam=None, typ=None, t0=None, t1=None, before_id=None, limit=50):
    """Lista zdarzen (najnowsze pierwsze) z filtrami; kursor = before_id. Typy techniczne (hb, src) pomijane."""
    c = _dbm.connect(os.path.join(playback.REC_DIR, "events.db"))
    events._evdb()   # ensure target_type column exists on pre-existing events.db
    w, a = ["type NOT IN ('hb')"], []
    if cam: w.append("cam=?"); a.append(int(cam))
    if typ: w.append("type=?"); a.append(typ)
    if t0: w.append("end>=?"); a.append(float(t0))
    if t1: w.append("start<=?"); a.append(float(t1))
    if before_id: w.append("id<?"); a.append(int(before_id))
    rows = c.execute("SELECT id,cam,type,start,end,target_type FROM ev WHERE " + " AND ".join(w) + " ORDER BY id DESC LIMIT ?", a + [min(int(limit), 200)]).fetchall()
    types = [r[0] for r in c.execute("SELECT DISTINCT type FROM ev WHERE type!='hb' ORDER BY type")]
    return json.dumps({"events": [{"id": r[0], "cam": r[1], "type": r[2], "start": r[3], "end": r[4], "target_type": r[5] or ""} for r in rows], "types": types})
