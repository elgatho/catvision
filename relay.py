"""Relay strumieni kamer: jedna sesja RTSP do kamery na kanal/strumien, rozdawana wielu klientom jako MPEG-TS po HTTP.
GET /s/<N>  (N = kanal*100 + strumien, np. 201). Wideo copy, audio -> AAC 16 kHz mono. Start na zadanie, stop 10 s po odlaczeniu ostatniego klienta.
Uzycie: python3 -I relay.py [port=9100]"""
import os, queue, subprocess, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cams

FFMPEG = os.environ.get("FFMPEG", "ffmpeg")
IDLE = 10
HUBS = {}
LOCK = threading.Lock()


class Hub:
    def __init__(self, n):
        self.n, self.clients, self.proc, self.dead, self.idle_since = n, set(), None, False, time.time()
        self.ok = False
        self.last_data = time.time()
        self.lock = threading.Lock()
        self.gop, self.psi, self.pmt_pid, self.vpid = [], {}, None, None

    def track(self, chunk):
        """Utrzymuje bufor od ostatniej klatki kluczowej (+PAT/PMT), zeby nowy klient od razu mial parametry strumienia."""
        for i in range(0, len(chunk), 188):
            pk = chunk[i:i + 188]
            if pk[0] != 0x47:
                continue
            pid = ((pk[1] & 0x1F) << 8) | pk[2]
            if pid == 0 and pk[1] & 0x40:
                self.psi[0] = pk
                try:
                    o = 5 + pk[4]
                    self.pmt_pid = ((pk[o + 10] & 0x1F) << 8) | pk[o + 11]
                except IndexError:
                    pass
            elif pid == self.pmt_pid and pk[1] & 0x40:
                self.psi[pid] = pk
            rai = bool(pk[3] & 0x20 and pk[4] > 0 and pk[5] & 0x40)
            if rai and (self.vpid in (None, pid)) and pk[1] & 0x40:
                self.vpid = pid
                self.gop = list(self.psi.values())
            self.gop.append(pk)

    def start(self):
        ch = self.n // 100
        c = cams.get_cam(ch)
        if not c or not c.get("ip") or not c.get("user") or not c.get("enabled", 1):
            return False
        if cams.auth_blocked(ch):
            return False
        url = cams.rtsp_url(c, self.n)
        cmd = [FFMPEG, "-loglevel", "error", "-rtsp_transport", "tcp", "-timeout", "10000000", "-i", url,
               "-map", "0:v:0", "-c:v", "copy", "-bsf:v", "dump_extra=freq=keyframe",
               "-map", "0:a:0?", "-c:a", "aac", "-b:a", "48k", "-ar", "16000", "-ac", "1",
               "-f", "mpegts", "-mpegts_flags", "+resend_headers", "pipe:1"]
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        threading.Thread(target=self.errs, args=(ch,), daemon=True).start()
        threading.Thread(target=self.pump, daemon=True).start()
        return True

    def errs(self, ch):
        for line in iter(self.proc.stderr.readline, b""):
            t = line.decode(errors="replace").strip()
            if "401" in t or "Unauthorized" in t:
                cams.auth_fail(ch, "RTSP 401")
                self.stop()
                break
            if t:
                print("relay ffmpeg", self.n, t[:200], flush=True)

    def pump(self):
        fd, buf = self.proc.stdout.fileno(), b""
        try:
            while True:
                d = os.read(fd, 65536)
                if not d:
                    break
                buf += d
                k = len(buf) // 188 * 188
                if not k:
                    continue
                chunk, buf = buf[:k], buf[k:]
                self.last_data = time.time()
                if not self.ok:
                    self.ok = True
                    cams.auth_ok(self.n // 100)
                with self.lock:
                    self.track(chunk)
                    for q in list(self.clients):
                        try:
                            q.put_nowait(chunk)
                        except queue.Full:
                            self.clients.discard(q)
        finally:
            self.dead = True
            with self.lock:
                for q in list(self.clients):
                    try: q.put_nowait(None)
                    except queue.Full: pass
                self.clients.clear()
            with LOCK:
                if HUBS.get(self.n) is self:
                    del HUBS[self.n]

    def stop(self):
        try: self.proc.kill()
        except Exception: pass


def get_hub(n):
    with LOCK:
        h = HUBS.get(n)
        if h and not h.dead:
            return h
        h = Hub(n)
        if not h.start():
            return None
        HUBS[n] = h
        return h


def reaper():
    while True:
        time.sleep(2)
        with LOCK:
            hubs = list(HUBS.values())
        for h in hubs:
            if not h.dead and time.time() - h.last_data > 15:
                print("relay: brak danych >15 s, restart hub", h.n, flush=True)
                h.stop()
                continue
            with h.lock:
                if h.clients:
                    h.idle_since = time.time()
                elif time.time() - h.idle_since > IDLE:
                    h.stop()


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *a): pass

    def do_GET(self):
        p = self.path.strip("/").split("/")
        if p[0] == "health":
            self.send_response(200); self.end_headers(); self.wfile.write(b"ok"); return
        if len(p) != 2 or p[0] != "s" or not p[1].isdigit():
            self.send_error(404); return
        h = get_hub(int(p[1]))
        if not h:
            self.send_error(404); return
        q = queue.Queue(maxsize=600)
        with h.lock:
            if h.gop:
                q.put(b"".join(h.gop))
            h.clients.add(q)
        self.send_response(200); self.send_header("Content-Type", "video/mp2t"); self.end_headers()
        try:
            while True:
                try:
                    d = q.get(timeout=20)
                except queue.Empty:
                    break
                if d is None:
                    break
                self.wfile.write(d)
        except OSError:
            pass
        finally:
            with h.lock:
                h.clients.discard(q)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 9100
    threading.Thread(target=reaper, daemon=True).start()
    ThreadingHTTPServer.daemon_threads = True
    ThreadingHTTPServer(("0.0.0.0", port), H).serve_forever()
