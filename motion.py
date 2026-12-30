"""Detekcja ruchu po stronie serwera: FFmpeg (scene score z pod-strumienia 102) -> zdarzenia w recordings/events.db.
Uzycie: FFMPEG=... python3 -I motion.py [--dir recordings] [--thr 0.02] [--hold 5]"""
import os, sys, re, time, signal, sqlite3, argparse, subprocess
from urllib.parse import quote
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import db as _dbm
import cams, camsrc

FFMPEG = os.environ.get("FFMPEG", "ffmpeg")


def ev_db(root):
    c = _dbm.connect(os.path.join(root, "events.db"))
    c.execute("CREATE TABLE IF NOT EXISTS ev(id INTEGER PRIMARY KEY, cam INTEGER, type TEXT, start REAL, end REAL)")
    return c


def cam_events_fresh(root, cam, age=30):
    """True, gdy NVR odbiera zdarzenia z kamery (alertStream) - wtedy FFmpeg nie jest potrzebny."""
    try:
        db = _dbm.connect(os.path.join(root, "events.db"))
        r = db.execute("SELECT ts FROM src WHERE cam=?", (cam,)).fetchone(); db.close()
        return bool(r and time.time() - r[0] < age)
    except sqlite3.Error:
        return False


def mask_file(root, cid):
    """Maska PGM 22x18 z siatki panelu (biale = aktywne). Zwraca (sciezka, udzial aktywnych) lub (None, 1) gdy brak/cala klatka."""
    g = cams.grid_get(cid)
    if not g: return None, 1.0
    cells = cams.grid_cells(g)
    rows = len(cells)
    cols = len(cells[0]) if cells else 0
    n = sum(map(sum, cells))
    if n == rows * cols or n == 0: return None, 1.0       # cala klatka (lub pusta - nie wylaczamy detekcji calkem)
    d = os.path.join(root, "masks"); os.makedirs(d, exist_ok=True)
    p = os.path.join(d, "cam%d.pgm" % cid)
    open(p, "wb").write(b"P5\n%d %d\n255\n" % (cols, rows) + bytes(255 if v else 0 for row in cells for v in row))
    return p, n / (rows * cols)


def run_cam(c, root, thr, hold, stop):
    thr = cams.sens_thr(c["id"], thr); print("motion: cam", c["id"], "prog", round(thr, 4), flush=True)
    url = (f"rtsp://{quote(c['user'], safe='')}:{quote(c['password'], safe='')}@{c['ip']}:{c['port']}"
           f"/Streaming/Channels/102")
    mask, share = mask_file(root, c["id"])
    if mask:
        thr = thr * max(share, 0.05)    # score z maska spada proporcjonalnie do aktywnej powierzchni
        print("motion: cam", c["id"], "maska", round(share, 2), "prog", round(thr, 5), flush=True)
        cmd = [FFMPEG, "-loglevel", "error", *camsrc.input_args(c, c["id"] * 100 + 2), "-loop", "1", "-framerate", "4", "-i", mask, "-an",
               "-filter_complex", "[0:v]fps=4,scale=320:180,format=gray[v];[1:v]scale=320:180:flags=neighbor,format=gray[m];"
               "[v][m]blend=all_mode=multiply:shortest=1,select='gte(scene,0)',metadata=mode=print:file=-:key=lavfi.scene_score",
               "-f", "null", "-"]
    else:
        cmd = [FFMPEG, "-loglevel", "error", *camsrc.input_args(c, c["id"] * 100 + 2), "-an",
               "-vf", "fps=4,scale=320:-2,select='gte(scene,0)',metadata=mode=print:file=-:key=lavfi.scene_score",
               "-f", "null", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True); PROCS.append(p)
    db = ev_db(root); cur = None; last = 0.0; lv0 = (cams.sens_get(c["id"]), cams.grid_get(c["id"]))

    def watchdog():
        import threading
        while p.poll() is None:
            time.sleep(10)
            if (cams.sens_get(c["id"]), cams.grid_get(c["id"])) != lv0:
                print("motion: cam", c["id"], "zmiana czulosci/maski - restart", flush=True); p.terminate(); return
            if cam_events_fresh(root, c["id"]):
                print("motion: cam", c["id"], "ma zdarzenia z kamery - FFmpeg stop", flush=True); p.terminate(); return
    import threading; threading.Thread(target=watchdog, daemon=True).start()
    try:
        for line in p.stdout:
            m = re.search(r"scene_score=([\d.eE+-]+)", line)
            if not m: continue
            now = time.time(); s = float(m.group(1))
            if s >= thr:
                last = now
                if cur is None:
                    cur = db.execute("INSERT INTO ev(cam,type,start,end) VALUES(?,?,?,?)", (c["id"], "motion", now, now)).lastrowid
                else:
                    db.execute("UPDATE ev SET end=? WHERE id=?", (now, cur))
                db.commit()
            elif cur is not None and now - last > hold:
                db.execute("UPDATE ev SET end=? WHERE id=?", (last, cur)); db.commit(); cur = None
            if stop(): break
    finally:
        p.terminate()
        if cur is not None:
            db.execute("UPDATE ev SET end=? WHERE id=?", (last, cur)); db.commit()
    return p


PROCS = []


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--dir", default="recordings")
    ap.add_argument("--thr", type=float, default=0.02); ap.add_argument("--hold", type=float, default=5)
    a = ap.parse_args(); root = os.path.abspath(a.dir); os.makedirs(root, exist_ok=True)
    import threading
    ev = threading.Event(); signal.signal(signal.SIGTERM, lambda *_: ev.set()); signal.signal(signal.SIGINT, lambda *_: ev.set())
    ths = {}
    while not ev.is_set():
        for c in cams.list_cams():
            t = ths.get(c["id"])
            if c["enabled"] and c["ip"] and c["user"] and (t is None or not t.is_alive()) and not cam_events_fresh(root, c["id"]):
                ths[c["id"]] = threading.Thread(target=run_cam, args=(c, root, a.thr, a.hold, ev.is_set), daemon=True)
                ths[c["id"]].start(); print("motion: start cam", c["id"], flush=True)
        ev.wait(5)
    for p in PROCS:
        try: p.terminate()
        except Exception: pass
    time.sleep(1)


if __name__ == "__main__":
    main()
