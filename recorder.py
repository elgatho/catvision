"""Ciagle nagrywanie z kamer (RTSP -> segmenty MKV, bez transkodowania) + indeks w SQLite.
Uzycie: FFMPEG=... python3 -I recorder.py [--dir recordings] [--seg 300] [--keep-days 7]"""
import glob, os, sys, time, signal, subprocess, sqlite3, argparse, threading
os.environ.setdefault('TZ', os.environ.get('DEVICE_TZ', 'Europe/Warsaw')); time.tzset()   # czas urzadzenia, nie hosta
from datetime import datetime
from urllib.parse import quote
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import db as _dbm
import cams, storage, camsrc

FFMPEG = os.environ.get("FFMPEG", "ffmpeg")


def idx_db(root):
    c = _dbm.connect(os.path.join(root, "index.db"))
    c.execute("""CREATE TABLE IF NOT EXISTS rec(path TEXT PRIMARY KEY, cam INTEGER, stream INTEGER,
                 start REAL, end REAL, size INTEGER, closed INTEGER)""")
    return c


def rtsp_url(c, stream):
    import cams
    return cams.rtsp_url(c, c["id"] * 100 + stream)


def start_ff(c, disk_path, seg, stream=1, audio=False):
    """Record camera video to MKV segments. Audio included only when enabled."""
    d = os.path.join(disk_path, f"cam{c['id']}"); os.makedirs(d, exist_ok=True)
    audio_map = ["-map", "0:a?"] if audio else []
    cmd = [FFMPEG, "-loglevel", "error", *camsrc.input_args(c, c["id"] * 100 + stream), "-map", "0:v", *audio_map, "-c", "copy",
           "-f", "segment", "-segment_time", str(seg), "-segment_atclocktime", "1", "-reset_timestamps", "1",
           "-strftime", "1", os.path.join(d, f"s{stream}_%Y%m%d_%H%M%S.mkv")]
    return subprocess.Popen(cmd)


def record_audio_enabled(cid, root, stream):
    return bool(storage.cam_cfg(cid).get("audio", False) and
                storage.schedule_audio(cid, root=root, sub=stream))


_CLOSED = None   # sciezki juz zamknietych (closed=1) segmentow - nie sa ponownie stat-owane/zapisywane


def index_pass(root, now=None):
    """Dodaje nowe pliki do indeksu; plik jest 'closed' gdy jest nowszy segment tej kamery lub nie zmienial sie >30 s.
    Zamkniete pliki sa pamietane w _CLOSED i pomijane (bez stat/SQL) - koszt przebiegu ~ liczba otwartych segmentow, nie wszystkich plikow."""
    global _CLOSED
    db = idx_db(root); now = now or time.time()
    if _CLOSED is None: _CLOSED = {r[0] for r in db.execute("SELECT path FROM rec WHERE closed=1")}
    for dk in storage.disks():                       # kazdy dysk: <dysk>/cam<id>/s<n>_*.mkv
        try: cds = sorted(os.listdir(dk["path"]))
        except OSError: continue
        for cd in cds:
            if not (cd.startswith("cam") and cd[3:].isdigit()): continue
            cam = int(cd[3:]); d = os.path.join(dk["path"], cd)
            try: fs = [f for f in os.listdir(d) if f.endswith(".mkv")]
            except OSError: continue
            newest = {}                              # strumien ("s1") -> najnowszy segment (do niego ffmpeg jeszcze pisze)
            for f in fs:
                if f[:2] not in newest or f > newest[f[:2]]: newest[f[:2]] = f
            for f in fs:
                p = os.path.join(d, f)
                if p in _CLOSED: continue
                try:
                    st = os.stat(p); stream = int(f[1]); start = datetime.strptime(f[3:18], "%Y%m%d_%H%M%S").timestamp()
                except (ValueError, OSError): continue
                closed = int(newest[f[:2]] != f or now - st.st_mtime > 30)
                db.execute("INSERT OR IGNORE INTO rec VALUES(?,?,?,?,?,?,?)", (p, cam, stream, start, st.st_mtime, st.st_size, closed))
                db.execute("UPDATE rec SET end=?, size=?, closed=? WHERE path=?", (st.st_mtime, st.st_size, closed, p))
                if closed: _CLOSED.add(p)
    db.commit(); return db


def retention(root, days=None):
    """Retencja per nagranie: nadpisanie kamery (storage.cam_cfg.keep_days) albo keep_days dysku, na ktorym lezy plik. 0 = bez limitu."""
    db = idx_db(root); now = time.time(); ds = storage.disks()
    dkd = {storage._pfx(d): storage.disk_cfg(d["name"])["keep_days"] for d in ds}
    for p, cam, end, sm in db.execute("SELECT path,cam,end,stream FROM rec WHERE closed=1").fetchall():
        kd = storage.cam_cfg(cam)["keep_days"] or next((v for k, v in dkd.items() if p.startswith(k)), days or 0)
        if kd and sm == 2: kd = max(kd, SUB_KEEP_DAYS)       # sub-stream moze lezec dluzej niz main
        if not kd or end >= now - kd * 86400: continue
        try: os.remove(p)
        except FileNotFoundError: pass
        db.execute("DELETE FROM rec WHERE path=?", (p,))
    db.commit()


_CHK = {}   # sciezka -> czas ostatniego sprawdzenia ruchu (zachowane segmenty)


def prune_no_motion(root, delay=120, pad=5):
    """Tryb 'tylko ruch': kasuje zamkniete segmenty (starsze niz delay s), w ktorych nie bylo zdarzenia ruchu."""
    db = idx_db(root); now = time.time()
    try:
        ev = _dbm.connect(os.path.join(root, "events.db"))
        ev.execute("CREATE TABLE IF NOT EXISTS ev(id INTEGER PRIMARY KEY, cam INTEGER, type TEXT, start REAL, end REAL)")
        ev.execute("CREATE INDEX IF NOT EXISTS ev_cam_end ON ev(cam, end)")   # bez indeksu kazde COUNT = pelny skan ev (3.28)
    except sqlite3.Error:
        return
    for p, cam, st, en, sm in db.execute("SELECT path,cam,start,end,stream FROM rec WHERE closed=1 AND end<?", (now - delay,)).fetchall():
        c = _CHK.get(p)
        if c and c - en > 600 and now - c < 3600: continue   # zachowany segment sprawdzany ponownie najwyzej raz na godzine
        m1, pre, post = storage.schedule_mode(cam, st, root, sm); m2 = storage.schedule_mode(cam, en, root, sm)[0]
        if "CMR" in (m1, m2) or (m1 is None and m2 is None):
            continue                                  # ciagle wg harmonogramu (lub poza nim) - nie ruszamy
        n = ev.execute("SELECT COUNT(*) FROM ev WHERE cam=? AND end>=? AND start<=?",
                       (cam, st - max(pad, pre), en + max(pad, post))).fetchone()[0]
        if n == 0:
            try: os.remove(p)
            except FileNotFoundError: pass
            db.execute("DELETE FROM rec WHERE path=?", (p,)); print("recorder: usuniety bez ruchu", os.path.basename(p), flush=True); _CHK.pop(p, None)
        else: _CHK[p] = now
    db.commit()


def prune_continuous(root, pad=10):
    """Retencja nagrywania ciaglego per kamera (storage.cam_cfg.cont_hours, 0 = wylaczone): po tym czasie zostaja tylko
    zamkniete segmenty nakladajace sie na zdarzenia (reszta jest kasowana). Dalej obowiazuje keep_days (retention())."""
    db = idx_db(root); now = time.time(); ev = None
    for cam in {r[0] for r in db.execute("SELECT DISTINCT cam FROM rec")}:
        ch = storage.cam_cfg(cam)["cont_hours"]
        if not ch: continue
        old = db.execute("SELECT path,start,end FROM rec WHERE cam=? AND closed=1 AND end<?", (cam, now - ch * 3600)).fetchall()
        if not old: continue
        if ev is None:
            try:
                ev = _dbm.connect(os.path.join(root, "events.db"))
                ev.execute("CREATE TABLE IF NOT EXISTS ev(id INTEGER PRIMARY KEY, cam INTEGER, type TEXT, start REAL, end REAL)")
                ev.execute("CREATE INDEX IF NOT EXISTS ev_cam_end ON ev(cam, end)")
            except sqlite3.Error:
                return
        for p, st, en in old:
            n = ev.execute("SELECT COUNT(*) FROM ev WHERE cam=? AND COALESCE(end,?)>=? AND start<=?", (cam, now, st - pad, en + pad)).fetchone()[0]
            if n: continue
            try: os.remove(p)
            except FileNotFoundError: pass
            db.execute("DELETE FROM rec WHERE path=?", (p,))
        db.commit()


_CAP = {}
SUB_KEEP_DAYS = float(os.environ.get("SUB_KEEP_DAYS", "0"))
SEG_EVENT = int(os.environ.get("SEG_EVENT", "20"))


def snap_retention(root, kd):
    top = os.path.join(root, "snapshots"); lim = time.time() - kd * 86400
    for dp, _, fs in os.walk(top):
        for f in fs:
            p = os.path.join(dp, f)
            try:
                if os.stat(p).st_mtime < lim: os.remove(p)
            except OSError: pass


def _grab(c, path, w, h, q):
    """Zdjecie przez ISAPI (bez dodatkowej sesji RTSP - kamery limituja polaczenia)."""
    import urllib.request as ur
    os.makedirs(os.path.dirname(path), exist_ok=True)
    url = f"http://{c['ip']}:80/ISAPI/Streaming/channels/101/picture"
    if int(w or 0) and int(h or 0): url += f"?videoResolutionWidth={int(w)}&videoResolutionHeight={int(h)}"
    pm = ur.HTTPPasswordMgrWithDefaultRealm(); pm.add_password(None, url, c["user"], c["password"])
    op = ur.build_opener(ur.HTTPDigestAuthHandler(pm), ur.HTTPBasicAuthHandler(pm))
    try:
        d = op.open(url, timeout=15).read()
        if d[:2] == b"\xff\xd8":
            open(path, "wb").write(d)
    except Exception as e:
        print("recorder: capture error cam", c["id"], e, flush=True)


def capture_pass(root):
    """Capture z panelu: zdjecia JPEG wg harmonogramu toru <kanal>03 (timing co captureInterval, event po ruchu)."""
    snaps = os.path.join(root, "snapshots"); now = time.time()
    for c in cams.list_cams():
        if not (c["enabled"] and c["ip"] and c["user"]): continue
        if not storage.schedule_mode(c["id"], root=root, sub=3)[0]: continue
        cfg = storage.snap_cfg(c["id"], root)
        t = cfg["timingCapture"]
        if t["enabled"] == "true" and now - _CAP.get((c["id"], "t"), 0) >= int(t["captureInterval"]) / 1000:
            _CAP[(c["id"], "t")] = now
            threading.Thread(target=_grab, args=(c, os.path.join(snaps, f"cam{c['id']}", time.strftime("%Y%m%d_%H%M%S", time.localtime(now)) + "_T.jpg"),
                                                 t["pictureWidth"], t["pictureHeight"], t["quality"]), daemon=True).start()
        e = cfg["eventCapture"]
        if e["enabled"] == "true":
            try:
                ev = _dbm.connect(os.path.join(root, "events.db"))
                n = ev.execute("SELECT COUNT(*) FROM ev WHERE cam=? AND (end IS NULL OR end>?)",
                               (c["id"], now - 5)).fetchone()[0]
            except sqlite3.Error:
                n = 0
            if n and now - _CAP.get((c["id"], "e"), 0) >= int(e["captureInterval"]) / 1000:
                _CAP[(c["id"], "e")] = now
                threading.Thread(target=_grab, args=(c, os.path.join(snaps, f"cam{c['id']}", time.strftime("%Y%m%d_%H%M%S", time.localtime(now)) + "_E.jpg"),
                                                     e["pictureWidth"], e["pictureHeight"], e["quality"]), daemon=True).start()


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--dir", default="recordings"); ap.add_argument("--seg", type=int, default=300)
    ap.add_argument("--keep-days", type=float, default=7); ap.add_argument("--motion-only", action="store_true"); a = ap.parse_args()
    root = os.path.abspath(a.dir); os.makedirs(root, exist_ok=True)
    procs, segs, auds, stop = {}, {}, {}, threading.Event()   # auds: (cam,stream) -> czy start z dzwiekiem (zmiana ustawienia = restart)
    signal.signal(signal.SIGTERM, lambda *_: stop.set()); signal.signal(signal.SIGINT, lambda *_: stop.set())
    urls = {}   # (cam,stream) -> adres RTSP z jakim wystartowal ffmpeg (edycja kamery = restart)
    prog = {}   # (cam,stream) -> (rozmiar, czas ostatniego przyrostu)
    last_mo = 0.0; last_idx = 0.0; last_ret = 0; last_enf = 0; last_cap = 0; paused = set(); where = {}
    while not stop.is_set():
        if time.time() - last_enf > 20:
            last_enf = time.time(); np_ = set()
            for dk in storage.disks():
                if not storage.disk_ok(dk["name"]): np_.add(dk["name"]); continue   # strażnik dysku: error -> pauza
                try:
                    if storage.enforce(dk): np_.add(dk["name"])
                except Exception as e:
                    print("recorder: storage.enforce error", dk["name"], e, flush=True)
                    if dk["name"] in paused: np_.add(dk["name"])
            for n in np_ ^ paused: print("recorder: dysk", n, "WSTRZYMANY (RO/pelny/format)" if n in np_ else "wznowiony", flush=True)
            paused = np_
        want = {}; segof = {}; audios = {}            # (cam, stream) -> (cam, dysk); segof: dlugosc segmentu; audios: nagrywanie dzwieku
        for c in cams.list_cams():
            if not (c["enabled"] and c["ip"] and c["user"]) or cams.auth_blocked(c["id"]): continue
            dk = storage.pick_disk(c["id"])
            if not dk or dk["name"] in paused: continue
            for sm in (1, 2):
                md = storage.schedule_mode(c["id"], root=root, sub=sm)[0]
                if md:
                    want[(c["id"], sm)] = (c, dk)
                    segof[(c["id"], sm)] = SEG_EVENT if md != "CMR" else a.seg   # tryb zdarzeniowy: krotkie segmenty (dokladniejsze pre/post)
                    audios[(c["id"], sm)] = record_audio_enabled(c["id"], root, sm)
        for cid, p in list(procs.items()):
            if cid not in want or p.poll() is not None or where.get(cid) != want[cid][1]["path"] or segs.get(cid) != segof.get(cid) or audios.get(cid) != auds.get(cid) or urls.get(cid) != rtsp_url(want[cid][0], cid[1]):   # zmiana dysku/audio = restart ffmpeg
                if p.poll() is None: p.terminate()
                del procs[cid]; print("recorder: stop/restart cam", cid, flush=True)
        now = time.time()
        for cid, p in list(procs.items()):               # watchdog: ffmpeg zyje, ale segment nie rosnie
            if cid not in want: prog.pop(cid, None); continue
            try:
                fs = glob.glob(os.path.join(where[cid], f"cam{cid[0]}", f"s{cid[1]}_*.mkv"))
                sz = os.stat(max(fs)).st_size if fs else -1
            except OSError: sz = -1
            o = prog.get(cid)
            grew = bool(o and o[0] != sz and sz > 0 and o[0] >= 0)   # przyrost wzgledem poprzedniego odczytu
            if not o or o[0] != sz: prog[cid] = (sz, now); o = prog[cid]
            if now - o[1] > 60 and p.poll() is None:
                print("recorder: cam", cid, "brak przyrostu segmentu >60 s - restart ffmpeg", flush=True)
                p.kill(); prog.pop(cid, None)
                try: cams.restart_log(cid[0])
                except Exception as e: print("recorder: restart_log", e, flush=True)
                if cid[1] == 1:
                    try: cams.stall_set(cid[0], True)
                    except Exception as e: print("recorder: stall_set", e, flush=True)
            elif cid[1] == 1 and grew and p.poll() is None:
                try: cams.stall_set(cid[0], False)
                except Exception: pass
        for cid, (c, dk) in want.items():
            if cid not in procs:
                procs[cid] = start_ff(c, dk["path"], segof[cid], cid[1], audios.get(cid, False)); where[cid] = dk["path"]; segs[cid] = segof[cid]; auds[cid] = audios.get(cid, False); urls[cid] = rtsp_url(c, cid[1])
                print("recorder: start cam", cid, "->", dk["name"], "audio" if audios.get(cid) else "bez dzwieku", flush=True)
        if len(paused) < len(storage.disks()) and time.time() - last_cap > 1:
            last_cap = time.time(); capture_pass(root)
        if time.time() - last_idx > 15: last_idx = time.time(); index_pass(root)
        if time.time() - last_ret > 3600:
            last_ret = time.time(); retention(root, storage.load()["keep_days"]); kd = storage.load()["keep_days"]; kd and snap_retention(root, kd)
        if time.time() - last_mo > 60: prune_no_motion(root); prune_continuous(root); last_mo = time.time()
        stop.wait(5)
    for p in procs.values(): p.terminate()
    for p in procs.values():
        try: p.wait(10)
        except subprocess.TimeoutExpired: p.kill()
    index_pass(root)


if __name__ == "__main__":
    main()
