"""All-in-one: jeden kontener = caly NVR. Nadzorca uruchamia procesy (relay, ISAPI/API, WS, SDK, rejestrator, detekcja ruchu)
i restartuje te, ktore padna. Konfiguracja env: REC_SEG (300), KEEP_DAYS (7), MOTION_ONLY (1)."""
import os, sys, time, signal, subprocess, threading
os.environ.setdefault("RELAY", "http://127.0.0.1:9100")
os.environ.setdefault("ISAPI_URL", "http://127.0.0.1:" + os.environ.get("HTTP_PORT", "8080"))
REC = os.environ.get("REC_DIR", "/data")
PY = [sys.executable, "-I"]


def migrate_meta():
    """Jednorazowo: bazy/konfiguracja z dawnego /data/recordings -> /data (nagrania nie sa ruszane)."""
    old = os.path.join(REC, "recordings")
    for f in ("index.db", "events.db", "image_settings.json", "channel_xml.json", "exception_triggers.json"):
        for suf in ("", "-wal", "-shm", "-journal"):
            a, b = os.path.join(old, f + suf), os.path.join(REC, f + suf)
            if os.path.isfile(a) and not os.path.exists(b):
                try:
                    os.replace(a, b); print("[aio] migracja", a, "->", b, flush=True)
                except OSError as e:
                    print("[aio] migracja nieudana", a, e, flush=True)


migrate_meta()
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import db as _db
for _n in ("nvr.db", "events.db", "index.db"):   # naprawa naglowka / przywrocenie z kopii przed startem uslug
    _db.guard(os.path.join(REC, _n), log=lambda m: print(m, flush=True))
threading.Thread(target=_db.backup_loop, args=(("nvr.db",),), daemon=True).start()   # kopia nvr.db co 6 h, dobowa, 7 dni
SERVICES = [
    ("relay", PY + ["/app/relay.py", "9100"]),
    ("api", PY + ["/app/isapi_server.py"]),
    ("ws", PY + ["/app/ws_stream.py", "7681"]),
    ("sdk", PY + ["/app/sdk_server.py"]),
    ("recorder", PY + ["/app/recorder.py", "--dir", REC, "--seg", os.environ.get("REC_SEG", "300"),
                       "--keep-days", os.environ.get("KEEP_DAYS", "7")] + (["--motion-only"] if os.environ.get("MOTION_ONLY", "1") != "0" else [])),
    ("motion", PY + ["/app/motion.py", "--dir", REC]),
]
procs, started, stop = {}, {}, False


def term(*_):
    global stop
    stop = True


signal.signal(signal.SIGTERM, term); signal.signal(signal.SIGINT, term)


LOG = os.environ.get("NVR_LOG", "/data/logs/nvr.log")
LOG_MAX = 5_000_000
os.makedirs(os.path.dirname(LOG), exist_ok=True)
_lf, _ll = open(LOG, "ab"), threading.Lock()


def _log(line):
    global _lf
    with _ll:
        _lf.write(line.encode("utf-8", "replace")); _lf.flush()
        if _lf.tell() > LOG_MAX:   # rotacja: jedna kopia .1
            _lf.close(); os.replace(LOG, LOG + ".1"); _lf = open(LOG, "ab")


def pump(name, p):
    for line in iter(p.stdout.readline, b""):
        t = f"[{name}] " + line.decode("utf-8", "replace")
        sys.stdout.write(t); sys.stdout.flush(); _log(t if t.endswith("\n") else t + "\n")


def launch(name, cmd):
    started[name] = time.time()
    procs[name] = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    threading.Thread(target=pump, args=(name, procs[name]), daemon=True).start()
    print(f"[aio] start {name} pid {procs[name].pid}", flush=True); _log(f"[aio] start {name} pid {procs[name].pid}\n")


for n, c in SERVICES:
    launch(n, c)
    time.sleep(1 if n == "relay" else 0.2)
while not stop:
    time.sleep(1)
    for n, c in SERVICES:
        rc = procs[n].poll()
        if rc is not None and not stop:
            wait = 1 if time.time() - started[n] > 30 else 5   # ochrona przed petla restartow
            print(f"[aio] {n} zakonczony kodem {rc}, restart za {wait}s", flush=True)
            time.sleep(wait); launch(n, c)
for p in procs.values():
    if p.poll() is None: p.terminate()
end = time.time() + 10
for p in procs.values():
    try: p.wait(max(0.1, end - time.time()))
    except subprocess.TimeoutExpired: p.kill()
