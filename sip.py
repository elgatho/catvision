"""Lokalny serwer SIP (UDP 5060) dla linii VoIP domofonu: REGISTER -> 200, INVITE -> 180 Ringing + dzwonek (jak z callStatus),
CANCEL/akcja (furtka/kurier/odbierz)/timeout -> odrzucenie. Dzieki temu domofon dzwoni bez Hik-Connect i bez internetu.
Domofon: System > Network > Device Access > VoIP1 (serwer = adres NVR, port 5060) + Call Priority: VoIP + Number Settings: SIP No."""
import os, re, socket, threading, time
PORT = int(os.environ.get("SIP_PORT", "5060"))
RING_S = int(os.environ.get("SIP_RING_S", "60"))
_CALLS = {}     # call-id -> dict(addr, msg, t, done)
_LK = threading.Lock()
_SOCK = None


def _hdr(m, n):
    r = re.search(r"^(?:%s):\s*(.*)$" % n, m, re.M | re.I)
    return r.group(1).strip() if r else ""


def _reply(m, code, text, extra=()):
    h = ["SIP/2.0 %d %s" % (code, text)]
    for n in ("Via", "From", "Call-ID", "CSeq"):
        for x in re.findall(r"^%s:\s*(.*)$" % n, m, re.M | re.I):
            h.append("%s: %s" % (n, x.strip()))
    to = _hdr(m, "To")
    if ";tag=" not in to:
        to += ";tag=cv%d" % (int(time.time()) % 100000)
    h += ["To: " + to, "Server: CatVision"] + list(extra) + ["Content-Length: 0", "", ""]
    return "\r\n".join(h).encode()


def _send(b, addr):
    try:
        _SOCK.sendto(b, addr)
    except OSError as e:
        print("sip send", e, flush=True)


def _cid():
    import intercom
    l = intercom.list_intercoms()
    return l[0] if l else None


def _ring_start():
    import intercom, mqttha
    cid = _cid()
    if cid is None or intercom._LAST.get(cid) == "ring":
        return
    intercom._LAST[cid] = "ring"
    mqttha.publish(f"{mqttha.PREFIX}/{cid}/call", "OFF")
    intercom._ring(cid, "active")


def _ring_stop():
    import intercom
    cid = _cid()
    if cid is not None and intercom._LAST.get(cid) == "ring":
        intercom._LAST[cid] = "idle"
        intercom._ring(cid, "inactive")


def reject_all(code=603, text="Decline"):
    """Konczy wszystkie trwajace wywolania (po akcji uzytkownika / timeout)."""
    with _LK:
        cs = [c for c in _CALLS.values() if not c["done"]]
        for c in cs:
            c["done"] = True
    for c in cs:
        _send(_reply(c["msg"], code, text), c["addr"])
    if cs:
        print("sip reject", len(cs), code, flush=True)


def _expire(cid):
    with _LK:
        c = _CALLS.get(cid)
        alive = c and not c["done"]
    if alive:
        reject_all(486, "Busy Here")
        _ring_stop()


def _handle(d, addr):
    m = d.decode("latin1")
    meth = m.split(" ", 1)[0]
    if meth == "REGISTER":
        ct = _hdr(m, "Contact").split(">")[0]
        _send(_reply(m, 200, "OK", ["Contact: " + ct + ">;expires=600" if ct else "Expires: 600"]), addr)
    elif meth == "INVITE":
        cid = _hdr(m, "Call-ID")
        with _LK:
            c = _CALLS.get(cid)
            if c:
                return    # retransmisja
            _CALLS[cid] = {"addr": addr, "msg": m, "t": time.time(), "done": False}
            for k in [k for k, v in _CALLS.items() if time.time() - v["t"] > 300]:
                _CALLS.pop(k, None)
        print("sip INVITE", addr[0], _hdr(m, "From"), flush=True)
        _send(_reply(m, 100, "Trying"), addr)
        _send(_reply(m, 180, "Ringing"), addr)
        _ring_start()
        threading.Timer(RING_S, _expire, args=(cid,)).start()
    elif meth == "CANCEL":
        cid = _hdr(m, "Call-ID")
        _send(_reply(m, 200, "OK"), addr)
        with _LK:
            c = _CALLS.get(cid)
            was = c and not c["done"]
            if c:
                c["done"] = True
        if was:
            _send(_reply(c["msg"], 487, "Request Terminated"), c["addr"])
            _ring_stop()
    elif meth == "BYE" or meth == "OPTIONS":
        _send(_reply(m, 200, "OK"), addr)


def _loop():
    global _SOCK
    while True:
        try:
            _SOCK = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            _SOCK.bind(("0.0.0.0", PORT))
            print("sip nasluch UDP", PORT, flush=True)
            while True:
                d, a = _SOCK.recvfrom(65535)
                if len(d) < 16:
                    continue    # keep-alive
                try:
                    _handle(d, a)
                except Exception as e:
                    print("sip handle", e, flush=True)
        except Exception as e:
            print("sip", e, flush=True)
            time.sleep(10)


def start():
    threading.Thread(target=_loop, daemon=True).start()
