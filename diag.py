"""Diagnostyka dla zgloszen bledow: dane o kamerach do logu, rejestr klientow ISAPI (np. HA), pakiet ZIP.

- start(): watek, ktory raz na dobe (i po zmianie kamery) zapisuje do logu jedna linie "camera info" na kamere
  (model, firmware, kodeki, rozdzielczosc, dzwiek) oraz do /data/cam_info.json (pelniejsze dane do pakietu debug).
- note_request(): lekki rejestr zadan ISAPI (kto, jakim User-Agentem, jakie sciezki, jakie kody) - pokazuje np. co
  wola hikvision_next i co dostaje 501.
- export_zip(debug): logs.txt zawsze; przy debug=True dodatkowo config.txt (konfiguracja, kamery, ustawienia, klienci).
Wszystko przechodzi przez poc_api.redact (hasla, tokeny, cookies); adresy IP zostaja."""
import os, re, io, json, time, zipfile, threading, subprocess, collections
import conf, cams, camdump

INFO_FILE = "cam_info.json"
_REQ = collections.deque(maxlen=400)          # (ts, ip, ua, metoda, sciezka, kod)
_CLIENTS = {}                                 # (ip, ua) -> [liczba, pierwszy_ts, ostatni_ts]
_PATHS = collections.defaultdict(lambda: collections.Counter())   # sciezka(znormalizowana) -> Counter(kod)
_lock = threading.Lock()
_PROBING = set()


# ---------- rejestr zadan ----------
def _norm(path):
    p = path.split("?")[0]
    return re.sub(r"\d{3,}", "N", re.sub(r"/channels/\d+", "/channels/N", p))


def note_request(ip, ua, method, path, code):
    """Wywolywane z log_message serwera HTTP. Zapisuje tylko /ISAPI i /SDK (to rozmawiaja HA i aplikacje)."""
    if not (path.startswith("/ISAPI") or path.startswith("/SDK")):
        return
    ua = (ua or "-")[:120]
    now = time.time()
    with _lock:
        _REQ.append((now, ip, ua, method, path[:200], code))
        c = _CLIENTS.setdefault((ip, ua), [0, now, now])
        c[0] += 1; c[2] = now
        _PATHS[_norm(path)][str(code)] += 1


def _clients_text():
    with _lock:
        cl = sorted(_CLIENTS.items(), key=lambda kv: -kv[1][2])
        pt = sorted(_PATHS.items(), key=lambda kv: -sum(kv[1].values()))
        rq = list(_REQ)[-150:]
    f = lambda t: time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t))
    out = ["== Klienci ISAPI/SDK (od startu) ==", "ip | User-Agent | zadan | pierwszy | ostatni"]
    out += ["%s | %s | %d | %s | %s" % (ip, ua, c[0], f(c[1]), f(c[2])) for (ip, ua), c in cl] or ["(brak)"]
    out += ["", "== Sciezki ISAPI/SDK i kody odpowiedzi (liczby w nawiasach) =="]
    out += ["%s  %s" % (p, " ".join("%s(%d)" % (k, v) for k, v in sorted(c.items()))) for p, c in pt] or ["(brak)"]
    out += ["", "== Ostatnie zadania (do 150) =="]
    out += ["%s %s %s %s %s [%s]" % (f(t), ip, m, p, c, ua) for t, ip, ua, m, p, c in rq] or ["(brak)"]
    return "\n".join(out)


# ---------- dane o kamerach ----------
def _first(x, tag):
    m = re.search(r"<%s>\s*([^<]*?)\s*</%s>" % (tag, tag), x or "")
    return m.group(1) if m else ""


def _streams_from_xml(xml):
    """Z /ISAPI/Streaming/channels: lista {id, codec, w, h, fps, bitrate, audio, audio_codec}."""
    out = []
    for blk in re.findall(r"<StreamingChannel\b.*?</StreamingChannel>", xml or "", re.S):
        fr = _first(blk, "maxFrameRate")
        out.append({"id": _first(blk, "id"), "codec": _first(blk, "videoCodecType"),
                    "w": _first(blk, "videoResolutionWidth"), "h": _first(blk, "videoResolutionHeight"),
                    "fps": (int(fr) / 100 if fr.isdigit() else fr), "bitrate": _first(blk, "constantBitRate") or _first(blk, "vbrUpperCap"),
                    "bitrate_type": _first(blk, "videoQualityControlType"), "audio": _first(blk, "enabled") if "<Audio>" in blk else "",
                    "audio_codec": _first(blk, "audioCompressionType")})
    return out


def _ffprobe(c, n):
    """Parametry strumienia RTSP widziane przez NVR (to, co faktycznie dostaje ffmpeg)."""
    try:
        import rtsp
        pre, _ = rtsp._src_args(n)
        p = subprocess.run(["ffprobe", "-v", "error", *pre, "-show_entries",
                            "stream=codec_type,codec_name,profile,width,height,r_frame_rate,sample_rate,channels,bit_rate",
                            "-of", "json"], capture_output=True, timeout=30)
        js = json.loads(p.stdout.decode() or "{}")
        res = {"video": None, "audio": None}
        for s in js.get("streams", []):
            k = s.get("codec_type")
            if k in res and not res[k]:
                res[k] = {kk: s.get(kk) for kk in ("codec_name", "profile", "width", "height", "r_frame_rate", "sample_rate", "channels", "bit_rate") if s.get(kk) is not None}
        if not res["video"] and not res["audio"]:
            res["error"] = (p.stderr.decode(errors="replace")[:300]) or "brak strumieni"
        return res
    except Exception as e:
        return {"error": repr(e)}


def probe_cam(cid):
    """Zbiera dane jednej kamery (ISAPI + ffprobe), zapisuje do cam_info.json, loguje jedna linie."""
    import camproxy
    c = cams.get_cam(int(cid))
    if not c or not c.get("ip"):
        return None
    info = {"ts": time.time(), "ip": c.get("ip"), "proto": c.get("proto") or "ISAPI", "sig": _sig(c), "isapi": {}, "streams": [], "rtsp": {}}
    for key, path in (("deviceInfo", "/ISAPI/System/deviceInfo"), ("streaming", "/ISAPI/Streaming/channels"),
                      ("audio", "/ISAPI/System/Audio/channels"), ("time", "/ISAPI/System/time"),
                      ("ptz", "/ISAPI/PTZCtrl/channels/1/capabilities"),
                      ("storage", "/ISAPI/ContentMgmt/Storage/hdd")):
        r = camproxy.cam_isapi(cid, "GET", path)
        if r:
            info["isapi"][key] = {"code": r[0], "xml": (r[1] or "")[:12000]}
    di = (info["isapi"].get("deviceInfo") or {}).get("xml", "")
    info["model"], info["firmware"], info["serial"] = _first(di, "model"), _first(di, "firmwareVersion"), _first(di, "serialNumber")
    info["streams"] = _streams_from_xml((info["isapi"].get("streaming") or {}).get("xml", ""))
    for nm, n in (("main", int(cid) * 100 + 1), ("sub", int(cid) * 100 + 2)):
        info["rtsp"][nm] = _ffprobe(c, n)
    all_ = conf.load(INFO_FILE)
    all_[str(cid)] = info
    conf.save(INFO_FILE, all_)
    print(_line(cid, c, info), flush=True)
    return info


def _sig(c):
    return "%s|%s|%s|%s|%s" % (c.get("ip"), c.get("port"), c.get("user"), c.get("rtsp_main"), c.get("rtsp_sub"))


def _fmt_v(v):
    if not v:
        return "-"
    return "%s%s %sx%s@%s" % (v.get("codec_name", "?"), "/" + v["profile"] if v.get("profile") else "", v.get("width", "?"), v.get("height", "?"), v.get("r_frame_rate", "?"))


def _line(cid, c, info):
    r = info.get("rtsp") or {}
    a = (r.get("main") or {}).get("audio") or (r.get("sub") or {}).get("audio")
    err = (r.get("main") or {}).get("error")
    return "[api] camera info cam %s name=%r ip=%s proto=%s model=%s fw=%s serial=%s main=%s sub=%s audio=%s isapi=%s%s" % (
        cid, c.get("name"), c.get("ip"), info.get("proto"), info.get("model") or "?", info.get("firmware") or "?", info.get("serial") or "?",
        _fmt_v((r.get("main") or {}).get("video")), _fmt_v((r.get("sub") or {}).get("video")),
        ("%s %sHz" % (a.get("codec_name"), a.get("sample_rate"))) if a else "none",
        ",".join(k for k in (info.get("isapi") or {})) or "none", (" rtsp_error=%s" % err.replace("\n", " ")[:120]) if err else "")


def refresh(cid, force=False):
    """Odswieza dane kamery, jesli starsze niz doba lub zmieniona konfiguracja kamery."""
    if cid in _PROBING:
        return
    c = cams.get_cam(int(cid))
    if not c or not c.get("ip") or not c.get("enabled", 1):
        return
    old = conf.load(INFO_FILE).get(str(cid)) or {}
    if not force and old and time.time() - old.get("ts", 0) < 86400 and old.get("sig") == _sig(c):
        return
    _PROBING.add(cid)
    try:
        probe_cam(cid)
    except Exception as e:
        print("[api] camera info cam", cid, "blad", repr(e), flush=True)
    finally:
        _PROBING.discard(cid)


def _loop():
    time.sleep(25)       # po starcie recorder/alertStream dostaja pierwszenstwo
    while True:
        try:
            for c in cams.list_cams():
                refresh(c["id"])
        except Exception as e:
            print("[api] camera info loop", repr(e), flush=True)
        time.sleep(120)


def start():
    threading.Thread(target=_loop, daemon=True).start()


# ---------- pakiet ZIP ----------
_SKIP = re.compile(r"(?i)(auth|token|vapid|push|session|cert|\.key|secret|users?\.json|cred)")
_ENV_SKIP = re.compile(r"(?i)(pass|token|secret|key|cred|auth)")


def _redact(t):
    import poc_api
    return poc_api.redact(t)


def _rec_files():
    import storage
    mounts = [l.split() for l in open("/proc/mounts", errors="replace")]
    out = []
    for d in storage.disks():
        root = os.path.realpath(d["path"])
        m = max((x for x in mounts if root == x[1] or root.startswith(x[1].rstrip("/") + "/")), key=lambda x: len(x[1]), default=None)
        out.append("%s %s mount: %s" % (d["name"], d["path"], "%s %s %s" % (m[1], m[2], m[3]) if m else "?"))
        for cd in sorted(os.listdir(root)):
            p = os.path.join(root, cd)
            if not (cd.startswith("cam") and os.path.isdir(p)):
                continue
            n, size, ts = 0, 0, []
            for e in os.scandir(p):
                if e.name.endswith(".mkv"):
                    st = e.stat()
                    n += 1; size += st.st_size; ts.append(st.st_mtime)
            f = lambda t: time.strftime("%Y-%m-%d %H:%M", time.localtime(t))
            out.append("  %s: %d files, %.1f GB%s" % (cd, n, size / 1e9, (", %s .. %s" % (f(min(ts)), f(max(ts)))) if ts else ""))
    return "\n".join(out) or "(no disks)"


def config_text():
    import poc_api, isapi_common
    o = ["CATvision configuration (debug)", "exported: " + time.strftime("%Y-%m-%d %H:%M:%S %z"),
         "passwords, tokens and cookies are masked; IP addresses are NOT - review before posting publicly", "=" * 60]
    def sec(title, body):
        o.extend(["", "== %s ==" % title, body if isinstance(body, str) else json.dumps(body, indent=1, ensure_ascii=False, default=str)])
    try: sec("About", json.loads(poc_api.about_json()))
    except Exception as e: sec("About", "blad: %r" % e)
    cl = []
    try:
        for c in cams.list_cams():
            cl.append({k: v for k, v in c.items() if k != "password"} | {"credentials_set": bool(c.get("password"))})
    except Exception as e:
        cl = "blad: %r" % e
    sec("Cameras (configured)", cl)
    info = conf.load(INFO_FILE)
    sec("Camera info (ISAPI deviceInfo / streaming / ffprobe)", info or "(jeszcze nie zebrano - odczekaj ok. minute po starcie)")
    try: sec("Status", json.loads(poc_api.status_json()))
    except Exception as e: sec("Status", "blad: %r" % e)
    try: sec("Resources", json.loads(poc_api.resources_json()))
    except Exception as e: sec("Resources", "blad: %r" % e)
    try:
        import storage
        sec("Storage", json.loads(storage.status_json()))
    except Exception as e: sec("Storage", "blad: %r" % e)
    try: sec("Recording files per disk and camera", _rec_files())
    except Exception as e: sec("Recording files per disk and camera", "blad: %r" % e)
    try:
        sec("Home Assistant push (httpHosts)", dict(isapi_common.HTTP_HOST))
    except Exception: pass
    o.extend(["", _clients_text()])
    # pliki konfiguracyjne /data/*.json (bez poswiadczen/certyfikatow)
    files = {}
    try:
        for fn in sorted(os.listdir(conf.DATA)):
            p = os.path.join(conf.DATA, fn)
            if fn.endswith(".json") and fn != INFO_FILE and not _SKIP.search(fn) and os.path.isfile(p) and os.path.getsize(p) <= 65536:
                try: files[fn] = json.load(open(p, encoding="utf-8"))
                except Exception: files[fn] = "(nieczytelny JSON)"
    except OSError:
        pass
    sec("Settings files in /data (credential-like files skipped)", files or "(brak)")
    sec("Environment (names containing pass/token/secret/key/auth skipped)",
        {k: v for k, v in sorted(os.environ.items()) if not _ENV_SKIP.search(k)})
    try:
        ml = open(os.environ.get("MISS_LOG", "/data/misses.log"), errors="replace").read().splitlines()[-300:]
        cnt = collections.Counter(ml)
        sec("Unimplemented ISAPI requests (misses.log, last 300)", "\n".join("%4d  %s" % (n, l) for l, n in cnt.most_common()) or "(brak)")
    except OSError:
        pass
    return _redact("\n".join(o) + "\n")


def alerts_text():
    import events
    out = []
    for (cid, et, st, tgt), (ts, raw) in sorted(list(events.ALERT_SAMPLES.items())):
        out += ["===== cam %s | %s | %s %s | %s" % (cid, et, st, tgt, time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))), raw.strip(), ""]
    return "\n".join(out) or "(no alerts received from cameras since start)\n"


def export_zip(debug=False):
    import poc_api
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("logs.txt", poc_api.logs_export())
        if debug:
            z.writestr("config.txt", config_text())
            try:
                for name, text in camdump.collect().items():
                    z.writestr(name, _redact(text))
                z.writestr("alerts.txt", _redact(alerts_text()))
            except Exception as e:
                z.writestr("cameras/error.txt", repr(e))
    return buf.getvalue()
