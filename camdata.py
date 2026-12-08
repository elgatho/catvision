"""Usuwanie kamery razem z jej danymi: nagrania, zrzuty, zdarzenia, indeks, ustawienia."""
import os, shutil, sqlite3, threading, time
import cams, conf, storage, playback
import db as _dbm


def _rm(p):
    shutil.rmtree(p, ignore_errors=True)


def _sql(fname, stmts, cid):
    p = os.path.join(playback.REC_DIR, fname)
    if not os.path.exists(p): return
    try:
        c = _dbm.connect(p)
        for s in stmts:
            try: c.execute(s, (cid,))
            except sqlite3.Error: pass
        c.commit(); c.close()
    except sqlite3.Error as e:
        print("camdata", fname, e, flush=True)


def _files(cid, disks):
    for dk in disks: _rm(os.path.join(dk["path"], "cam%d" % cid))
    for sub in ("snapshots/cam%d", "snapshots/faces/cam%d"): _rm(os.path.join(playback.REC_DIR, sub % cid))


def _meta(cid):
    _sql("index.db", ["DELETE FROM rec WHERE cam=?"], cid)
    _sql("events.db", ["DELETE FROM ev WHERE cam=?", "DELETE FROM src WHERE cam=?", "DELETE FROM faces WHERE cam=?"], cid)
    with cams.db() as d:
        for t in ("cam_auth", "cam_sens", "cam_grid", "cam_stall", "cam_caps"):
            try: d.execute("DELETE FROM %s WHERE cam=?" % t, (cid,))
            except sqlite3.Error: pass
        try: d.execute("DELETE FROM rec_restart WHERE cam=?", (cid,))
        except sqlite3.Error: pass
    cfg = storage._read(); cfg.get("cams", {}).pop(str(cid), None); storage._write(cfg)
    for fn in ("tracks.json", "snapshot.json"):
        p = os.path.join(playback.REC_DIR, fn)
        d = conf.load(p)
        if isinstance(d, dict):
            ids = {str(cid)} | {str(cid * 100 + i) for i in range(1, 10)}
            k = [x for x in d if str(x) in ids]
            if k:
                for x in k: d.pop(x, None)
                conf.save(p, d)
    cx = conf.load("channel_xml.json")
    k = [x for x in cx if str(x).startswith("%d/" % cid)]
    if k:
        for x in k: cx.pop(x, None)
        conf.save("channel_xml.json", cx)
    im = conf.load("image_settings.json")
    if im.pop(str(cid), None) is not None: conf.save("image_settings.json", im)


def purge(cid):
    """Usuwa kamere od razu, a dane w tle (recorder musi zdazyc zatrzymac ffmpeg)."""
    cid = int(cid)
    try:
        import events; events.mqtt_purge_cam(cid)
    except Exception as ex:
        print("purge mqtt", ex, flush=True)
    disks = storage.disks()
    n = cams.del_cam(cid)
    def bg():
        for _ in range(3):
            time.sleep(8)
            try: _files(cid, disks); _meta(cid)
            except Exception as ex: print("camdata purge", cid, ex, flush=True)
        print("camera %d: dane usuniete" % cid, flush=True)
    threading.Thread(target=bg, daemon=True).start()
    return n
