"""MPEG-TS (z relay) -> pakiety RTP (H.265 RFC7798 + AAC RFC3640) w czystym Pythonie, bez UDP i bez ffmpeg (UDP gubil duze klatki)."""
import struct, time, urllib.request

MTU = 1400


class Pkt:
    def __init__(self, pt, ssrc):
        self.pt, self.ssrc, self.seq = pt, ssrc, 0x1000

    def make(self, ts, marker, payload):
        h = struct.pack(">BBHII", 0x80, (0x80 if marker else 0) | self.pt, self.seq & 0xFFFF, ts & 0xFFFFFFFF, self.ssrc)
        self.seq += 1
        return h + payload


def split_nals(b):
    out, pos, n = [], [], len(b)
    i = 0
    while i + 3 <= n:
        if b[i:i + 3] == b"\x00\x00\x01":
            pos.append((i, 3)); i += 3
        elif i + 4 <= n and b[i:i + 4] == b"\x00\x00\x00\x01":
            pos.append((i, 4)); i += 4
        else:
            i += 1
    for j, (a, start) in enumerate(pos):
        e = pos[j + 1][0] if j + 1 < len(pos) else n
        x = b[a + start:e].rstrip(b"\x00")
        if x:
            out.append(x)
    return out


def packetize_nal(P, nal, ts, last, codec="h265"):
    if len(nal) <= MTU:
        return [P.make(ts, last, nal)]
    if codec == "h264":
        t = nal[0] & 0x1F
        hdr = bytes([nal[0] & 0xE0 | 28])
        body, out, pos = nal[1:], [], 0
        while pos < len(body):
            ch = body[pos:pos + MTU - 2]
            fu = t | (0x80 if pos == 0 else 0) | (0x40 if pos + len(ch) >= len(body) else 0)
            out.append(P.make(ts, last and pos + len(ch) >= len(body), hdr + bytes([fu]) + ch))
            pos += len(ch)
        return out
    t = (nal[0] >> 1) & 0x3F
    hdr = bytes([(nal[0] & 0x81) | (49 << 1), nal[1]])
    body, out, pos = nal[2:], [], 0
    while pos < len(body):
        ch = body[pos:pos + MTU - 3]
        fu = t | (0x80 if pos == 0 else 0) | (0x40 if pos + len(ch) >= len(body) else 0)
        out.append(P.make(ts, last and pos + len(ch) >= len(body), hdr + bytes([fu]) + ch))
        pos += len(ch)
    return out


def pes_pts(p):
    if len(p) < 14 or p[:3] != b"\x00\x00\x01" or not (p[7] & 0x80): return None, b""
    b = p[9:14]
    pts = ((b[0] >> 1) & 7) << 30 | b[1] << 22 | (b[2] >> 1) << 15 | b[3] << 7 | (b[4] >> 1)
    return pts, p[9 + p[8]:]


def run(url, emit, want_audio=True, stop=lambda: False):
    """Czyta TS z url; emit(track, bytes) dla kazdego pakietu RTP (track 0 = wideo, 1 = audio). Start od AU z IDR."""
    V, A = Pkt(96, 0x11223344), Pkt(97, 0x55667788)
    resp = urllib.request.urlopen(url, timeout=30)
    pmt, vpid, apid, bufs, started = None, None, None, {}, False
    codec = None
    base = [None, 0]

    def pace(pts):
        # wysylaj w tempie PTS (a nie seriami z relaya); jesli jestesmy zbyt do przodu (>1s, np. powtorka GOP) - przesynchronizuj
        now = time.monotonic()
        if base[0] is None: base[0], base[1] = now, pts
        d = base[0] + ((pts - base[1]) & 0x1FFFFFFFF) / 90000 - now
        if d > 1.0 or d < -2.0: base[0], base[1] = now, pts
        elif d > 0: time.sleep(d)

    def video(es, pts):
        nonlocal started
        nals = split_nals(es)
        if not started:
            key = any((x[0] & 0x1F) == 5 for x in nals) if codec == "h264" else any(16 <= ((x[0] >> 1) & 0x3F) <= 21 for x in nals)
            if not key: return
            started = True
        nals = [x for x in nals if (x[0] >> 1) & 0x3F != 35] if codec == "h265" else nals
        pace(pts)
        for i, x in enumerate(nals):
            for p in packetize_nal(V, x, pts, i == len(nals) - 1, codec or "h265"):
                emit(0, p)

    def audio(es, pts):
        if not started or not want_audio: return
        pace(pts)
        i, ts = 0, (pts * 16000) // 90000
        while i + 7 <= len(es) and es[i] == 0xFF and (es[i + 1] & 0xF0) == 0xF0:
            ln = ((es[i + 3] & 3) << 11) | (es[i + 4] << 3) | (es[i + 5] >> 5)
            hl = 7 if es[i + 1] & 1 else 9
            if ln < hl or i + ln > len(es): break
            fr = es[i + hl:i + ln]
            emit(1, A.make(ts, True, struct.pack(">HH", 16, len(fr) << 3) + fr))
            ts += 1024; i += ln

    def flush(pid):
        d = bufs.pop(pid, None)
        if not d: return
        pts, es = pes_pts(bytes(d))
        if pts is None: return
        (video if pid == vpid else audio)(es, pts)

    carry = b""
    while not stop():
        d = resp.read(188 * 64)
        if not d: break
        carry += d
        k = len(carry) // 188 * 188
        buf, carry = carry[:k], carry[k:]
        for i in range(0, k, 188):
            pk = buf[i:i + 188]
            if pk[0] != 0x47: continue
            pid = ((pk[1] & 0x1F) << 8) | pk[2]
            pusi = pk[1] & 0x40
            o = 4 + (1 + pk[4] if pk[3] & 0x20 else 0)
            pl = pk[o:]
            if pid == 0 and pusi and pmt is None:
                q = pl[1 + pl[0]:]
                pmt = ((q[10] & 0x1F) << 8) | q[11]
            elif pid == pmt and pusi and vpid is None:
                q = pl[1 + pl[0]:]
                sl = ((q[1] & 0xF) << 8) | q[2]
                j, end = 12 + ((q[10] & 0xF) << 8 | q[11]), 3 + sl - 4
                while j + 5 <= end:
                    st, ep, il = q[j], ((q[j + 1] & 0x1F) << 8) | q[j + 2], ((q[j + 3] & 0xF) << 8) | q[j + 4]
                    if st == 0x24:
                        codec, vpid = "h265", ep
                    elif st == 0x1b:
                        codec, vpid = "h264", ep
                    elif st in (0x0F, 0x11): apid = ep
                    j += 5 + il
            elif pid in (vpid, apid) and pid is not None:
                if pusi: flush(pid)
                if pusi or pid in bufs: bufs.setdefault(pid, bytearray()).extend(pl)


class H264Source(Exception):
    """Zrodlo ma wideo H.264 (stream_type 0x1b); wskaźnik używany do przełączenia parsera RTP bez transkodowania."""


def video_aus(url, stop=lambda: False, opener=None, detect_h264=True):
    """Generator (pts, es) - jedna jednostka dostepu wideo (PES) z MPEG-TS pod url (relay) lub z opener() (obiekt z read/close)."""
    resp = opener() if opener else urllib.request.urlopen(url, timeout=30)
    pmt = vpid = None
    buf, carry = bytearray(), b""
    got = False
    try:
        while not stop():
            d = resp.read(188 * 64)
            if not d: break
            carry += d
            k = len(carry) // 188 * 188
            data, carry = carry[:k], carry[k:]
            for i in range(0, k, 188):
                pk = data[i:i + 188]
                if pk[0] != 0x47: continue
                pid = ((pk[1] & 0x1F) << 8) | pk[2]
                pusi = pk[1] & 0x40
                o = 4 + (1 + pk[4] if pk[3] & 0x20 else 0)
                pl = pk[o:]
                if pid == 0 and pusi and pmt is None:
                    q = pl[1 + pl[0]:]
                    pmt = ((q[10] & 0x1F) << 8) | q[11]
                elif pid == pmt and pusi and vpid is None:
                    q = pl[1 + pl[0]:]
                    sl = ((q[1] & 0xF) << 8) | q[2]
                    j, end = 12 + ((q[10] & 0xF) << 8 | q[11]), 3 + sl - 4
                    while j + 5 <= end:
                        st, ep, il = q[j], ((q[j + 1] & 0x1F) << 8) | q[j + 2], ((q[j + 3] & 0xF) << 8) | q[j + 4]
                        if st == 0x24: vpid = ep
                        elif st == 0x1b and vpid is None:
                            if detect_h264: raise H264Source()
                            vpid = ep
                        j += 5 + il
                elif pid == vpid and vpid is not None:
                    if pusi:
                        if buf:
                            pts, es = pes_pts(bytes(buf))
                            if pts is not None: yield pts, es
                        buf = bytearray()
                        got = True
                    if got: buf.extend(pl)
    finally:
        try: resp.close()
        except Exception: pass
