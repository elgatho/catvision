"""Storage Manager: dyski = podkatalogi DISKS_DIR (/disks/<nazwa>, kazdy to osobny wolumen Dockera) + opcjonalnie stary REC_DIR ("data").
META (REC_DIR): index.db, events.db, tracks, snapshots - wspolne. Nagrania (cam<id>/*.mkv) leza na dyskach.
Ustawienia w <REC_DIR>/../storage.json: gora = domyslne, "disks":{nazwa:{...}}, "ids":{nazwa:int}, "cams":{cid:{"disk","keep_days","cont_hours"}}."""
import os, re, json, glob, shutil, sqlite3, threading, time, uuid
import db as _dbm
import conf
from xml.sax.saxutils import escape

REC_DIR = os.environ.get("REC_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "recordings"))   # META: bazy i konfiguracja (/data)
LEGACY_DIR = os.environ.get("LEGACY_REC_DIR", os.path.join(REC_DIR, "recordings"))   # dawne miejsce nagran, dysk "data" tylko gdy brak /disks lub sa tam stare nagrania
DISKS_DIR = os.environ.get("DISKS_DIR", "/disks")
NS = 'xmlns="http://www.hikvision.com/ver20/XMLSchema" version="2.0"'
HDR = '<?xml version="1.0" encoding="UTF-8"?>\n'
DEFAULTS = {"property": "RW", "loop": True, "keep_days": 7.0, "quota_gb": 0.0, "min_free_gb": 1.0}
_FMT = {"on": False, "pct": 0, "name": "", "lock": threading.Lock()}
_CFG_LOCK = threading.Lock()


def _cfg_path(root=None):
    return os.path.join(os.path.abspath(root or REC_DIR), "storage.json")


def _read():
    try:
        return json.load(open(_cfg_path()))
    except (OSError, ValueError):
        return {}


def _write(c):
    with _CFG_LOCK:
        tmp = _cfg_path() + ".tmp%d" % os.getpid()
        json.dump(c, open(tmp, "w"))
        os.replace(tmp, _cfg_path())


def _clean(upd):
    o = {}
    for k, v in (upd or {}).items():
        if k not in DEFAULTS or v is None:
            continue
        try:
            if k == "property":
                if v not in ("RW", "RO", "Redund"):
                    continue
            elif k == "loop":
                v = bool(v)
            else:
                v = max(0.0, float(v))
        except (TypeError, ValueError):
            continue
        o[k] = v
    return o


def load(root=None):
    """Domyslne ustawienia (gorny poziom storage.json) - dla zgodnosci."""
    c = dict(DEFAULTS)
    c.update(_clean(_read()))
    return c


def save(upd, root=None):
    """Stary interfejs: ustawia domyslne i ustawienia WSZYSTKICH dyskow."""
    cfg = _read()
    u = _clean(upd)
    cfg.update(u)
    for d in cfg.get("disks", {}).values():
        d.update(u)
    _write(cfg)
    return load()


# ---------- strażnik dysku: znacznik + próba zapisu (z limitem czasu), stan w nvr.db ----------
MARKER = ".nvr_disk_id"
_PROBING = {}   # nazwa -> watek proby w toku (zawieszony NFS nie mnozy watkow)


def _health_db():
    c = _dbm.connect(os.environ.get("NVR_DB", os.path.join(os.path.dirname(os.path.abspath(__file__)), "nvr.db")))
    c.execute("CREATE TABLE IF NOT EXISTS disk_health(name TEXT PRIMARY KEY, state TEXT, reason TEXT, ts REAL)")
    return c


def health_set(name, state, reason=""):
    with _health_db() as c:
        c.execute("INSERT OR REPLACE INTO disk_health(name,state,reason,ts) VALUES(?,?,?,?)", (name, state, reason, time.time()))


def disk_state(name):
    """(state, reason): 'ok' | 'error'. Brak wpisu (jeszcze nie sprawdzony) = ok."""
    try:
        with _health_db() as c:
            r = c.execute("SELECT state,reason FROM disk_health WHERE name=?", (name,)).fetchone()
        return (r[0], r[1]) if r else ("ok", "")
    except Exception:
        return ("ok", "")


def disk_ok(name):
    return disk_state(name)[0] == "ok"


def _probe(d, res):
    """Wątek: znacznik + zapis/odczyt/usuniecie pliku probnego. Wynik w res = (state, reason)."""
    name, p = d["name"], d["path"]
    try:
        mf = os.path.join(p, MARKER)
        cfg = _read()
        known = cfg.get("markers", {}).get(name)
        if name != "data":                              # "data" (REC_DIR) to dysk systemowy, bez znacznika
            if os.path.isfile(mf):
                try:
                    cur = json.load(open(mf)).get("uuid")
                except (OSError, ValueError):
                    cur = None
                if known and cur != known:
                    res.append(("error", "disk id mismatch (different disk mounted) - use Adopt disk")); return
                if not known:
                    cfg.setdefault("markers", {})[name] = cur; _write(cfg)
            elif known:
                res.append(("error", "disk missing / not mounted (marker file absent) - use Adopt disk if replaced on purpose")); return
            else:
                _adopt(d)
        tf = os.path.join(p, ".wtest")
        with open(tf, "w") as f:
            f.write("x")
        if open(tf).read() != "x":
            res.append(("error", "read-back mismatch")); return
        os.remove(tf)
        res.append(("ok", ""))
    except Exception as e:
        res.append(("error", f"I/O error: {e}"[:200]))


def _adopt(d):
    u = str(uuid.uuid4())
    with open(os.path.join(d["path"], MARKER), "w") as f:
        json.dump({"uuid": u, "name": d["name"], "created": time.strftime("%Y-%m-%dT%H:%M:%S")}, f)
    cfg = _read(); cfg.setdefault("markers", {})[d["name"]] = u; _write(cfg)


def adopt(key):
    """Swiadome zatwierdzenie dysku (nowy/pusty/wymieniony): tworzy znacznik, czysci blad."""
    d = disk_by(key)
    if not d or d["name"] == "data":
        return False
    _adopt(d); health_set(d["name"], "ok", ""); return True


def check_disk(d, timeout=5.0):
    """Sprawdza dysk z limitem czasu; zapisuje i zwraca (state, reason)."""
    t = _PROBING.get(d["name"])
    if t and t.is_alive():
        r = ("error", "I/O timeout (previous probe still hanging)")
    else:
        res = []
        t = threading.Thread(target=_probe, args=(d, res), daemon=True); _PROBING[d["name"]] = t; t.start()
        t.join(timeout)
        r = res[0] if res else ("error", f"I/O timeout >{int(timeout)} s (NFS hung?)")
    health_set(d["name"], *r)
    return r


# ---------- dyski ----------
def disks():
    """[{id,name,path}] - /disks/<nazwa> oraz "data" (REC_DIR) gdy brak /disks albo trzyma stare nagrania."""
    out = []
    try:
        for n in sorted(os.listdir(DISKS_DIR)):
            p = os.path.join(DISKS_DIR, n)
            if os.path.isdir(p) and not n.startswith("."):
                out.append((n, p))
    except OSError:
        pass
    if not out or glob.glob(os.path.join(LEGACY_DIR, "cam*", "*.mkv")):
        os.makedirs(LEGACY_DIR, exist_ok=True)
        out.insert(0, ("data", LEGACY_DIR))
    cfg = _read()
    ids = cfg.setdefault("ids", {})
    ch = False
    for n, _ in out:
        if n not in ids:
            ids[n] = max(ids.values(), default=0) + 1
            ch = True
    if ch:
        _write(cfg)
    return sorted(({"id": ids[n], "name": n, "path": p} for n, p in out), key=lambda d: d["id"])


def disk_by(key):
    """key: id (int/str cyfry) lub nazwa."""
    for d in disks():
        if str(d["id"]) == str(key) or d["name"] == key:
            return d
    return None


def disk_cfg(name):
    c = load()
    c.update(_clean(_read().get("disks", {}).get(name, {})))
    return c


def disk_save(name, upd):
    cfg = _read()
    cfg.setdefault("disks", {}).setdefault(name, {}).update(_clean(upd))
    _write(cfg)
    return disk_cfg(name)


def cam_cfg(cid):
    c = _read().get("cams", {}).get(str(cid), {})
    try:
        kd = float(c.get("keep_days") or 0)
    except (TypeError, ValueError):
        kd = 0.0
    try:
        ch = float(c.get("cont_hours") or 0)
    except (TypeError, ValueError):
        ch = 0.0
    return {"disk": c.get("disk") or "auto", "keep_days": max(0.0, kd), "cont_hours": max(0.0, ch), "audio": bool(c.get("audio", False))}


def cam_save(cid, disk=None, keep_days=None, cont_hours=None, audio=None):
    cfg = _read()
    c = cfg.setdefault("cams", {}).setdefault(str(cid), {})
    if disk is not None:
        c["disk"] = disk or "auto"
    if keep_days == "clear":
        c.pop("keep_days", None)
    elif keep_days is not None:
        try:
            c["keep_days"] = max(0.0, float(keep_days))
        except (TypeError, ValueError):
            pass
    if cont_hours == "clear":
        c.pop("cont_hours", None)
    elif cont_hours is not None:
        try:
            c["cont_hours"] = max(0.0, float(cont_hours))
        except (TypeError, ValueError):
            pass
    if audio is not None:
        c["audio"] = bool(audio)
    _write(cfg)
    return cam_cfg(cid)


def pick_disk(cid):
    """Dysk, na ktory pisze kamera: przypisany albo pierwszy zapisywalny, niepelny (auto). None = brak."""
    ds = disks()
    want = cam_cfg(cid)["disk"]
    if want != "auto":
        for d in ds:
            if d["name"] == want:
                return d
    ds = [d for d in ds if disk_ok(d["name"])]          # dysk w stanie error: brak nowych segmentow (fallback na zdrowy albo pauza)
    rw = [d for d in ds if disk_cfg(d["name"])["property"] != "RO"]
    for d in rw:
        if not is_full(d):
            return d
    return rw[0] if rw else (ds[0] if ds else None)


def _index(root=None):
    p = os.path.join(root or REC_DIR, "index.db")
    if not os.path.exists(p):
        return None
    return _dbm.connect(p)


def _pfx(d):
    return d["path"].rstrip("/") + "/"


def usage(d):
    """(total_B, free_B, used_by_recordings_B) dysku d."""
    os.makedirs(d["path"], exist_ok=True)
    du = shutil.disk_usage(d["path"])
    used = 0
    db = _index()
    if db:
        try:
            p = _pfx(d)
            used = db.execute("SELECT COALESCE(SUM(size),0) FROM rec WHERE substr(path,1,?)=?", (len(p), p)).fetchone()[0]
        except sqlite3.Error:
            pass
        db.close()
    return du.total, du.free, used


def _limits(d, c):
    total, free, used = usage(d)
    if c["quota_gb"] > 0:
        q = int(c["quota_gb"] * 1024 ** 3)
        return min(total, q), max(0, min(free, q - used)), used
    return total, free, used


def is_full(d, c=None):
    c = c or disk_cfg(d["name"])
    total, free, used = usage(d)
    if free < c["min_free_gb"] * 1024 ** 3:
        return True
    return c["quota_gb"] > 0 and used >= c["quota_gb"] * 1024 ** 3


def disk_status(d=None):
    return "formating" if _FMT["on"] and (d is None or _FMT["name"] == d["name"]) else "ok"


def hdd_xml(d, inner_only=False):
    c = disk_cfg(d["name"])
    total, free, _ = _limits(d, c)
    x = (f"<hdd><id>{d['id']}</id><hddName>{escape(d['name'])}</hddName><hddPath>{escape(d['path'])}</hddPath><hddType>SATA</hddType>"
         f"<status>{disk_status(d)}</status><capacity>{total // 1048576}</capacity>"
         f"<freeSpace>{free // 1048576}</freeSpace><property>{c['property']}</property></hdd>")
    return x if inner_only else HDR + f"<hdd {NS}" + x[4:]


def storage_xml(root=None):
    return (HDR + f"<storage {NS}><workMode>group</workMode><hddList>" + "".join(hdd_xml(d, True) for d in disks())
            + "</hddList><nasList/></storage>")


def extra_info_xml():
    return HDR + f"<storageExtraInfo {NS}><diskMode>singleDisk</diskMode></storageExtraInfo>"


def capabilities_xml():
    return HDR + f"<storageCap {NS}/>"


def extension_xml(root=None):
    ds = disks()
    c = disk_cfg(ds[0]["name"]) if ds else load()
    return (HDR + f"<storageExtension {NS}><LoopEnable>{'true' if c['loop'] else 'false'}</LoopEnable>"
            f"<keepDays>{c['keep_days']:g}</keepDays><quotaGB>{c['quota_gb']:g}</quotaGB>"
            f"<minFreeGB>{c['min_free_gb']:g}</minFreeGB></storageExtension>")


def extension_put(body, root=None):
    g = lambda t: (re.search(rf"<{t}>(.*?)</{t}>", body, re.S) or [None, None])[1]
    upd = {}
    lp = g("LoopEnable")
    if lp is not None:
        upd["loop"] = lp.strip().lower() == "true"
    for tag, key in (("keepDays", "keep_days"), ("quotaGB", "quota_gb"), ("minFreeGB", "min_free_gb")):
        v = g(tag)
        if v not in (None, ""):
            try: upd[key] = float(v)
            except ValueError: pass
    return save(upd)


def hdd_put(body, d):
    m = re.search(r"<property>(RW|RO|Redund)</property>", body)
    if m:
        disk_save(d["name"], {"property": m.group(1)})


def format_status_xml():
    return (HDR + f"<formatStatus {NS}><formating>{'true' if _FMT['on'] else 'false'}</formating>"
            f"<percent>{_FMT['pct']}</percent></formatStatus>")


def format_start(d):
    """Kasuje nagrania danego dysku (pliki + indeks) w tle. False gdy RO lub juz trwa."""
    with _FMT["lock"]:
        if _FMT["on"] or disk_cfg(d["name"])["property"] == "RO":
            return False
        _FMT["on"], _FMT["pct"], _FMT["name"] = True, 0, d["name"]
    threading.Thread(target=_format_worker, args=(d, len(disks()) == 1), daemon=True).start()
    return True


def _format_worker(d, single):
    try:
        root = d["path"]
        files = []
        for cd in sorted(os.listdir(root)):
            p = os.path.join(root, cd)
            if cd.startswith("cam") and os.path.isdir(p):
                files += [os.path.join(p, f) for f in os.listdir(p) if f.endswith(".mkv")]
        n, now = max(len(files), 1), time.time()
        db = _index()
        for i, p in enumerate(files):
            try:
                if now - os.stat(p).st_mtime < 30:      # aktywny segment (zapisywany teraz) - zostaje
                    continue
                os.remove(p)
                if db:
                    db.execute("DELETE FROM rec WHERE path=?", (p,))
            except OSError:
                pass
            _FMT["pct"] = int((i + 1) * 100 / n)
        if db:
            db.commit()
            db.close()
        if single:
            try:
                ev = _dbm.connect(os.path.join(REC_DIR, "events.db"))
                ev.execute("DELETE FROM ev WHERE end<?", (now,))
                ev.commit()
                ev.close()
            except sqlite3.Error:
                pass
    finally:
        _FMT["pct"], _FMT["on"] = 100, False


def enforce(d, delete_oldest=True):
    """Dla recordera: gdy brak miejsca na dysku d i loop -> kasuje najstarsze zamkniete segmenty tego dysku.
    Zwraca True gdy nagrywanie na d powinno byc wstrzymane (pelny dysk bez nadpisywania, RO, format)."""
    c = disk_cfg(d["name"])
    if c["property"] == "RO" or (_FMT["on"] and _FMT["name"] == d["name"]):
        return True
    if not is_full(d, c):
        return False
    if not c["loop"] or not delete_oldest:
        return True
    db = _index()
    if not db:
        return False
    try:
        p = _pfx(d)
        rows = db.execute("SELECT path FROM rec WHERE closed=1 AND substr(path,1,?)=? ORDER BY start", (len(p), p)).fetchall()
        for (f,) in rows:
            try:
                os.remove(f)
            except FileNotFoundError:
                pass
            db.execute("DELETE FROM rec WHERE path=?", (f,))
            db.commit()
            if not is_full(d, c):
                break
    finally:
        db.close()
    return is_full(d, c)


def status_json(root=None):
    out = []
    for d in disks():
        c = disk_cfg(d["name"])
        total, free, used = usage(d)
        out.append({"id": d["id"], "name": d["name"], "path": d["path"], "total": total, "free": free, "recordings": used,
                    "full": is_full(d, c), "state": disk_state(d["name"])[0], "reason": disk_state(d["name"])[1], "formatting": _FMT["on"] and _FMT["name"] == d["name"], "settings": c})
    cs = {}
    db = _index()
    if db:
        try: cs = {str(r[0]): r[1] for r in db.execute("SELECT cam, COALESCE(SUM(size),0) FROM rec GROUP BY cam")}
        except sqlite3.Error: pass
        db.close()
    return json.dumps({"disks": out, "cam_sizes": cs, "cams": {k: cam_cfg(k) for k in _read().get("cams", {})}, "defaults": load(),
                       "format": {"on": _FMT["on"], "pct": _FMT["pct"], "name": _FMT["name"]}})


def api_put(body):
    """PUT /poc/storage: {"disk":"<nazwa>","settings":{...}} | {"cam":<id>,"disk":"<nazwa>|auto","keep_days":x,"audio":bool} | plaski (stare) -> wszystkie."""
    if "cam" in body:
        cam_save(body["cam"], body.get("disk"), "clear" if "keep_days" in body and body["keep_days"] is None else body.get("keep_days"),
                 "clear" if "cont_hours" in body and body["cont_hours"] is None else body.get("cont_hours"),
                 body.get("audio"))
    elif "disk" in body and isinstance(body.get("settings"), dict):
        d = disk_by(body["disk"])
        if d:
            disk_save(d["name"], body["settings"])
    else:
        save(body)
    return status_json()


NOT_SUPPORTED = (HDR + f'<ResponseStatus {NS}><requestURL></requestURL><statusCode>4</statusCode>'
                 '<statusString>Invalid Operation</statusString><subStatusCode>notSupport</subStatusCode></ResponseStatus>')

RE_ST = re.compile(r"^/ISAPI/ContentMgmt/Storage(?:/(.*))?$")
_OK = HDR + f"<ResponseStatus {NS}><statusCode>1</statusCode><statusString>OK</statusString></ResponseStatus>"


def handle(method, path, body=""):
    """Zwraca (code, text[, ctype]) lub None gdy to nie storage."""
    m = RE_ST.match(path)
    if not m:
        return None
    sub = m.group(1) or ""
    if method == "GET":
        if sub == "":
            return 200, storage_xml()
        if sub == "ExtraInfo":
            return 200, extra_info_xml()
        if sub in ("capabilities", "hdd/capabilities"):
            return 200, capabilities_xml()
        if sub == "extension":
            return 200, extension_xml()
        if sub == "extension/capabilities":
            return 200, HDR + f"<storageExtensionCap {NS}/>"
        if sub in ("nas", "nas/search"):
            return 200, HDR + f"<nasList {NS}/>"
        if sub == "dataReconstruction/progress":
            return 200, '{"ProgressLists":[]}', "application/json"
        mm = re.match(r"^hdd/(\d+)(?:/(formatStatus|syncStatus))?$", sub)
        if mm:
            d = disk_by(mm.group(1))
            if not d:
                return 404, NOT_SUPPORTED
            if mm.group(2) == "formatStatus":
                return 200, format_status_xml()
            if mm.group(2) == "syncStatus":
                return 200, '{"SyncStatus":{"synching":false,"percent":0}}', "application/json"
            return 200, hdd_xml(d)
        return 403, NOT_SUPPORTED        # SMART / BadSectors / cloud / USB / backup itd.
    if method in ("PUT", "POST"):
        mm = re.match(r"^hdd/(\d+)(?:/(format))?$", sub)
        if sub == "extension":
            extension_put(body)
            return 200, _OK
        d = disk_by(mm.group(1)) if mm else None
        if d:
            if mm.group(2) == "format":
                return (200, _OK) if format_start(d) else (403, NOT_SUPPORTED)
            hdd_put(body, d)
            return 200, _OK
        return 403, NOT_SUPPORTED
    return None


# ---------- Record schedule (ContentMgmt/record/tracks) ----------
RE_TR = re.compile(r"^/ISAPI/ContentMgmt/record/tracks(?:/(\d+)(/capabilities)?)?$")
_TR_LOCK = threading.Lock()
_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _tr_path(root=None):
    return os.path.join(os.path.abspath(root or REC_DIR), "tracks.json")


def _tr_load(root=None):
    try:
        return json.load(open(_tr_path(root)))
    except (OSError, ValueError):
        return {}


def _tr_default(tid):
    ch = tid[:-2] or "1"; sub = tid[-2:]
    hint = "regular" if sub == "01" else "sub"
    mode = "AllEvent" if sub != "03" else "TIMING"
    en = "true" if sub == "01" else "false"
    acts = "".join(
        f"<ScheduleAction><id>{i + 1}</id><ScheduleActionStartTime><DayOfWeek>{d}</DayOfWeek><TimeOfDay>00:00:00</TimeOfDay></ScheduleActionStartTime>"
        f"<ScheduleActionEndTime><DayOfWeek>{d}</DayOfWeek><TimeOfDay>24:00:00</TimeOfDay></ScheduleActionEndTime>"
        "<ScheduleDSTEnable>false</ScheduleDSTEnable><Description>nothing</Description>"
        f"<Actions><Record>true</Record><Log>false</Log><SaveImg>false</SaveImg><ActionRecordingMode>{mode}</ActionRecordingMode></Actions></ScheduleAction>"
        for i, d in enumerate(_DAYS))
    return (f"<Track {NS}><id>{tid}</id><Channel>{tid}</Channel><Enable>{en}</Enable><Description>CH{ch}</Description>"
            f"<TrackGUID>{{00000000-0000-0000-0000-000000000000}}</TrackGUID><Duration>P7DT0H</Duration><DefaultRecordingMode>{mode}</DefaultRecordingMode>"
            f"<LoopEnable>true</LoopEnable><SrcDescriptor><SrcGUID>{{00000000-0000-0000-0000-000000000000}}</SrcGUID>"
            f"<SrcChannel>{ch}</SrcChannel><StreamHint>{hint}</StreamHint><SrcDriver>-</SrcDriver><SrcType>-</SrcType><SrcUrl>rtsp://localhost/ISAPI/Streaming/channels/{ch}{sub}</SrcUrl>"
            "<SrcUrlMethods>-</SrcUrlMethods><SrcLogin>-</SrcLogin></SrcDescriptor>"
            "<TrackSchedule><ScheduleBlockList><ScheduleBlock><ScheduleBlockGUID>{00000000-0000-0000-0000-000000000000}</ScheduleBlockGUID>"
            f"<ScheduleBlockType>www.std-cgi.com/racm/schedule/ver10</ScheduleBlockType>{acts}</ScheduleBlock></ScheduleBlockList></TrackSchedule>"
            "<CustomExtensionList><CustomExtension><CustomExtensionName>www.hikvision.com/ver20/XMLSchema</CustomExtensionName>"
            "<enableSchedule>true</enableSchedule><SaveAudio>true</SaveAudio><RedundancyRecord>false</RedundancyRecord>"
            "<PreRecordTimeSeconds>5</PreRecordTimeSeconds><PostRecordTimeSeconds>5</PostRecordTimeSeconds></CustomExtension></CustomExtensionList></Track>")


def _tr_valid(tid):
    return re.fullmatch(r"[1-9]\d?0[123]", tid) is not None  # <kanal>01 glowny, 02 pomocniczy, 03 capture


def _tr_caps(tid=""):
    if tid.endswith("03"):
        return (HDR + f'<trackCap {NS}><DefaultRecordingMode opt="TIMING,MOTION,ALARM,EDR,ALARMANDMOTION,AllEvent"/><delayTime opt="0,5,10,30,60"/><SrcUrl opt="01,02,07"/></trackCap>')
    return (HDR + f'<trackCap {NS}><DefaultRecordingMode opt="CMR,MOTION,ALARM,EDR,ALARMANDMOTION,AllEvent"/>'
            '<Duration min="1" max="365"/><PostRecordTimeSeconds opt="5,10,30,60,120,300,600"/><PreRecordTimeSeconds opt="0,5,10,15,20,25,30"/>'
            '<SrcUrl opt="01,02,07"/><RedundancyRecord opt="true,false"/><SaveAudio opt="true,false"/></trackCap>')


def tracks_handle(method, path, body="", root=None):
    m = RE_TR.match(path)
    if not m:
        return None
    tid, caps = m.group(1), m.group(2)
    ok = HDR + f"<ResponseStatus {NS}><statusCode>1</statusCode><statusString>OK</statusString></ResponseStatus>"
    if tid is None:                           # kolekcja
        if method == "GET":
            d = _tr_load(root)
            return 200, HDR + f"<TrackList {NS}>" + "".join(d.values()) + "</TrackList>"
        if method in ("PUT", "POST"):
            tracks = re.findall(r"<Track\b.*?</Track>", body, re.S)
            if not tracks:
                return 400, NOT_SUPPORTED
            with _TR_LOCK:
                d = _tr_load(root)
                for t in tracks:
                    i = re.search(r"<id>(\d+)</id>", t)
                    if i and _tr_valid(i.group(1)):
                        d[i.group(1)] = re.sub(r"^<Track\b[^>]*>", f"<Track {NS}>", t, count=1)
                tmp = _tr_path(root) + ".tmp"
                json.dump(d, open(tmp, "w"))
                os.replace(tmp, _tr_path(root))
            return 200, ok
        return None
    if not _tr_valid(tid):
        return 404, NOT_SUPPORTED
    if caps:
        return (200, _tr_caps(tid)) if method == "GET" else None
    if method == "GET":
        return 200, HDR + (_tr_load(root).get(tid) or _tr_default(tid))
    if method == "PUT":
        return tracks_handle("PUT", "/ISAPI/ContentMgmt/record/tracks", body, root)
    return None


_SCH_CACHE = {"mt": None, "d": {}}


def _schedule_track(cid, root=None, sub=1):
    tid = f"{cid}0{sub}"
    try:
        mt = os.stat(_tr_path(root)).st_mtime
    except OSError:
        mt = 0
    if _SCH_CACHE["mt"] != mt:
        _SCH_CACHE["mt"], _SCH_CACHE["d"] = mt, _tr_load(root)
    return _SCH_CACHE["d"].get(tid) or _tr_default(tid)


def schedule_audio(cid, root=None, sub=1):
    """Whether the selected recording track requests audio in its schedule."""
    x = _schedule_track(cid, root, sub)
    value = re.search(r"<SaveAudio>(.*?)</SaveAudio>", x, re.S)
    return (value.group(1).strip().lower() if value else "true") == "true"


def _tsec(t):
    try:
        h, m, sec = (int(x) for x in t.split(":"))
        return h * 3600 + m * 60 + sec
    except ValueError:
        return 0


_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december")
_SEQ = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "last": -1, "1": 1, "2": 2, "3": 3, "4": 4, "5": 5}
_HOL = {"mt": None, "d": []}


def _mon(v):
    v = (v or "").strip().lower()
    if v.isdigit(): return int(v)
    return _MONTHS.index(v) + 1 if v in _MONTHS else (_MONTHS.index(v[:3] + v[3:]) + 1 if False else next((i + 1 for i, m in enumerate(_MONTHS) if m.startswith(v[:3])), 0))


def _nth_weekday(year, month, seq, dow):
    """data n-tego dnia tygodnia miesiaca (seq -1 = ostatni); dow: nazwa (Monday..) lub 0-6."""
    import datetime, calendar
    d = (dow or "").strip().lower()
    wd = int(d) if d.isdigit() else next((i for i, n in enumerate(_DAYS) if n.lower().startswith(d[:3])), 0)
    days = [x for x in range(1, calendar.monthrange(year, month)[1] + 1) if datetime.date(year, month, x).weekday() == wd]
    if not days: return datetime.date(year, month, 1)
    return datetime.date(year, month, days[-1] if seq == -1 else days[min(seq, len(days)) - 1])


def holidays_load():
    """Lista swiat z /data/holidays.json (XML z panelu: GET/PUT /ISAPI/System/Holidays)."""
    xml = conf.load("holidays.json").get("xml") or ""
    out = []
    for h in re.findall(r"<holiday>.*?</holiday>", xml, re.S):
        g = lambda t, b=h: (re.search(rf"<{t}>(.*?)</{t}>", b, re.S) or [None, ""])[1].strip()
        out.append({"enabled": g("enabled") == "true", "mode": g("holidayMode"), "x": h})
    return out


def is_holiday(lt=None):
    import datetime
    lt = lt or time.localtime()
    today = datetime.date(lt.tm_year, lt.tm_mon, lt.tm_mday)
    for h in holidays_load():
        if not h["enabled"]: continue
        x = h["x"]
        g = lambda t, b=x: (re.search(rf"<{t}>(.*?)</{t}>", b, re.S) or [None, ""])[1].strip()
        try:
            if h["mode"] == "date":
                a, b = datetime.date.fromisoformat(g("startDate")[:10]), datetime.date.fromisoformat(g("endDate")[:10])
                if a <= today <= b: return True
            elif h["mode"] == "month":
                sm, em = re.search(r"<startMonth>(.*?)</startMonth>", x, re.S).group(1), re.search(r"<endMonth>(.*?)</endMonth>", x, re.S).group(1)
                a = (_mon(g("monthOfYear", sm)), int(g("dayOfMonth", sm))); b = (_mon(g("monthOfYear", em)), int(g("dayOfMonth", em)))
                if a <= (today.month, today.day) <= b: return True
            elif h["mode"] == "week":
                sw, ew = re.search(r"<startWeek>(.*?)</startWeek>", x, re.S).group(1), re.search(r"<endWeek>(.*?)</endWeek>", x, re.S).group(1)
                a = _nth_weekday(today.year, _mon(g("monthOfYear", sw)), _SEQ.get(g("sequence", sw).lower(), 1), g("dayOfWeek", sw))
                b = _nth_weekday(today.year, _mon(g("monthOfYear", ew)), _SEQ.get(g("sequence", ew).lower(), 1), g("dayOfWeek", ew))
                if a <= today <= b: return True
        except Exception:
            continue
    return False


def schedule_mode(cid, ts=None, root=None, sub=1):
    """Tryb nagrywania kamery wg harmonogramu panelu w chwili ts (czas lokalny).
    Zwraca (mode|None, pre_s, post_s). mode: 'CMR' ciagle, 'MOTION' (i inne zdarzeniowe) wg zdarzen, None = nie nagrywaj."""
    x = _schedule_track(cid, root, sub)
    g = lambda t, d="": (re.search(rf"<{t}>(.*?)</{t}>", x, re.S) or [None, d])[1]
    pre, post = int(g("PreRecordTimeSeconds", "5") or 5), int(g("PostRecordTimeSeconds", "5") or 5)
    if g("Enable", "true") == "false" or g("enableSchedule", "true") == "false":
        return None, pre, post
    lt = time.localtime(ts or time.time())
    day, now = _DAYS[lt.tm_wday], lt.tm_hour * 3600 + lt.tm_min * 60 + lt.tm_sec
    best = None
    hs = re.search(r"<HolidaySchedule>(.*?)</HolidaySchedule>", x, re.S)
    if hs and "<ScheduleAction>" in hs.group(1) and is_holiday(lt):   # dzien swiateczny: blok Holiday zamiast dnia tygodnia
        for a in re.findall(r"<ScheduleAction>.*?</ScheduleAction>", hs.group(1), re.S):
            st = re.search(r"<ScheduleActionStartTime>.*?<TimeOfDay>([\d:]+)", a, re.S)
            en = re.search(r"<ScheduleActionEndTime>.*?<TimeOfDay>([\d:]+)", a, re.S)
            if st and en and (_tsec(st.group(1)) <= now < _tsec(en.group(1)) or (en.group(1).startswith("24") and now >= _tsec(st.group(1)))):
                md = (re.search(r"<ActionRecordingMode>(\w+)</ActionRecordingMode>", a) or [None, "CMR"])[1]
                if md == "CMR" or best is None:
                    best = md
        if best is None:
            return None, pre, post
        return ("CMR" if best in ("CMR", "TIMING") else "MOTION"), pre, post
    for a in re.findall(r"<ScheduleAction>.*?</ScheduleAction>", x, re.S):
        st = re.search(r"<ScheduleActionStartTime><DayOfWeek>(\w+)</DayOfWeek><TimeOfDay>([\d:]+)", a)
        en = re.search(r"<ScheduleActionEndTime><DayOfWeek>(\w+)</DayOfWeek><TimeOfDay>([\d:]+)", a)
        if not st or not en or st.group(1) != day:
            continue
        if _tsec(st.group(2)) <= now < _tsec(en.group(2)) or (en.group(2).startswith("24") and now >= _tsec(st.group(2))):
            md = (re.search(r"<ActionRecordingMode>(\w+)</ActionRecordingMode>", a) or [None, "CMR"])[1]
            if md == "CMR" or best is None:
                best = md
    if best is None:
        return None, pre, post
    return ("CMR" if best in ("CMR", "TIMING") else "MOTION"), pre, post


# ---------- Snapshot / Capture (ISAPI/Snapshot/channels) ----------
RE_SNAP = re.compile(r"^/ISAPI/Snapshot/channels(?:/(\d+)(/capabilities)?)?$")
_SN_DEF = {"pictureCodecType": "JPEG", "pictureWidth": "0", "pictureHeight": "0", "quality": "80", "captureInterval": "5000"}


def snap_path(root=None):
    return os.path.join(os.path.abspath(root or REC_DIR), "snapshot.json")


def snap_load(root=None):
    try:
        return json.load(open(snap_path(root)))
    except (OSError, ValueError):
        return {}


def snap_cfg(cid, root=None):
    d = snap_load(root).get(str(cid), {})
    return {k: {**_SN_DEF, "enabled": "false" if k == "timingCapture" else "true", **d.get(k, {})} for k in ("timingCapture", "eventCapture")}


def _snap_xml(cid, root):
    c = snap_cfg(cid, root)
    def blk(k):
        v = c[k]
        return (f"<{k}><enabled>{v['enabled']}</enabled><supportSchedule>true</supportSchedule><compress>"
                + "".join(f"<{f}>{v[f]}</{f}>" for f in _SN_DEF) + f"</compress></{k}>")
    return f"<SnapshotChannel><id>{cid}</id><videoInputChannelID>{cid}</videoInputChannelID>{blk('timingCapture')}{blk('eventCapture')}</SnapshotChannel>"


def _snap_caps():
    one = ('<pictureCodecType opt="JPEG"/><pictureWidth opt="0,1920,1280,704"/><pictureHeight opt="0,1080,720,576"/>'
           '<quality opt="40,60,80"/><captureInterval opt="1000,2000,3000,5000,10000,30000,60000,300000"/>')
    return HDR + f"<SnapshotChannelCap {NS}><timingCapture>{one}</timingCapture><eventCapture>{one}</eventCapture></SnapshotChannelCap>"


def snap_handle(method, path, body="", root=None):
    m = RE_SNAP.match(path)
    if not m:
        return None
    cid, caps = m.group(1), m.group(2)
    ok = HDR + f"<ResponseStatus {NS}><statusCode>1</statusCode><statusString>OK</statusString></ResponseStatus>"
    if caps:
        return (200, _snap_caps()) if method == "GET" else None
    if method == "GET":
        if cid:
            return 200, HDR + _snap_xml(cid, root).replace("<SnapshotChannel>", f"<SnapshotChannel {NS}>", 1)
        ids = sorted({1, 2} | {int(k) for k in snap_load(root)})
        return 200, HDR + f"<SnapshotChannelList {NS}>" + "".join(_snap_xml(i, root) for i in ids) + "</SnapshotChannelList>"
    if method in ("PUT", "POST"):
        chans = re.findall(r"<SnapshotChannel>.*?</SnapshotChannel>", body, re.S) or ([body] if cid else [])
        with _TR_LOCK:
            d = snap_load(root)
            for ch in chans:
                i = cid or (re.search(r"<id>(\d+)</id>", ch) or [None, None])[1]
                if not i:
                    continue
                e = d.setdefault(str(i), {})
                for k in ("timingCapture", "eventCapture"):
                    b = re.search(rf"<{k}>(.*?)</{k}>", ch, re.S)
                    if not b:
                        continue
                    v = e.setdefault(k, {})
                    en = re.search(r"<enabled>(\w+)</enabled>", b[1])
                    if en: v["enabled"] = en[1]
                    for f in _SN_DEF:
                        x = re.search(rf"<{f}>([^<]*)</{f}>", b[1])
                        if x: v[f] = x[1]
            tmp = snap_path(root) + ".tmp"
            json.dump(d, open(tmp, "w")); os.replace(tmp, snap_path(root))
        return 200, ok
    return None
