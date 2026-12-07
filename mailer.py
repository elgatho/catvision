"""Powiadomienia e-mail (panel: Network > Advanced settings > Email): konfiguracja SMTP + wysylka maila ze zdjeciem przy zdarzeniu.
Konfiguracja w /data/mailing.json. Zdarzenia: watek czyta nowe wiersze tabeli ev w events.db (ruch FFmpeg i zdarzenia z kamer)."""
import os, re, json, time, smtplib, ssl, sqlite3, threading
import db as _dbm
import conf
from email.message import EmailMessage
from xml.sax.saxutils import escape

CFG = os.path.join(os.environ.get("NVR_DATA", "/data"), "mailing.json")
MIN_GAP = int(os.environ.get("MAIL_MIN_GAP", "60"))   # min. sekund miedzy mailami dla pary kamera+typ zdarzenia
NS = 'xmlns="http://www.hikvision.com/ver20/XMLSchema" version="2.0"'
DEF = {"name": "NVR", "addr": "", "host": "", "port": 25, "ssl": False, "auth": False, "user": "", "password": "",
       "snap": True, "interval": 2, "to": []}
_lock = threading.Lock()
LAST = {"ts": 0, "ok": None, "msg": ""}


def load():
    return {**DEF, **conf.load(CFG)}


def save(d):
    with _lock:
        conf.save(CFG, d)


def _t(x, tag, default=""):
    m = re.search(rf"<{tag}>(.*?)</{tag}>", x, re.S)
    return m.group(1).strip().replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&") if m else default


def parse(x, cur=None):
    """XML <mailingList>/<mailingTestDescription> -> dict; brak <password> zachowuje zapisane."""
    d = dict(cur or load())
    snd = x.split("<receiverList>")[0]
    d["name"] = _t(snd, "name", d["name"]) if "<sender>" in snd or "<sendName>" in snd else d["name"]
    if "<sendName>" in x:
        d["name"] = _t(x, "sendName"); d["addr"] = _t(x, "sendEmailAddress")
    else:
        d["addr"] = _t(snd, "emailAddress", d["addr"])
    for tag in ("hostName", "ipAddress", "ipv6Address"):
        if f"<{tag}>" in snd:
            d["host"] = _t(snd, tag); break
    if _t(snd, "portNo"): d["port"] = int(_t(snd, "portNo"))
    if _t(snd, "enableSSL"): d["ssl"] = _t(snd, "enableSSL") == "true"
    if _t(snd, "enableAuthorization"): d["auth"] = _t(snd, "enableAuthorization") == "true"
    if "<accountName>" in snd: d["user"] = _t(snd, "accountName")
    if "<password>" in snd: d["password"] = _t(snd, "password")
    if "<receiverList>" in x:
        rl = x.split("<receiverList>")[1].split("</receiverList>")[0]
        d["to"] = [{"name": _t(r, "name"), "addr": _t(r, "emailAddress")} for r in re.findall(r"<receiver>(.*?)</receiver>", rl, re.S)]
    if "<snapshot>" in x:
        d["snap"] = _t(x.split("<snapshot>")[1], "enabled") == "true"
        d["interval"] = int(_t(x.split("<snapshot>")[1], "interval", "2") or 2)
    return d


def to_xml(d=None):
    d = d or load()
    rc = "".join(f"<receiver><id>{i + 1}</id><name>{escape(r['name'])}</name><emailAddress>{escape(r['addr'])}</emailAddress></receiver>"
                 for i, r in enumerate(d["to"]))
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<mailingList {NS}><mailing><id>1</id><sender><name>{escape(d["name"])}</name>'
            f'<emailAddress>{escape(d["addr"])}</emailAddress><smtp><enableAuthorization>{str(d["auth"]).lower()}</enableAuthorization>'
            f'<enableSSL>{str(d["ssl"]).lower()}</enableSSL><addressingFormatType>hostname</addressingFormatType>'
            f'<hostName>{escape(d["host"])}</hostName><portNo>{d["port"]}</portNo><accountName>{escape(d["user"])}</accountName></smtp></sender>'
            f'<receiverList>{rc}</receiverList><attachment><snapshot><enabled>{str(d["snap"]).lower()}</enabled>'
            f'<interval>{d["interval"]}</interval></snapshot></attachment></mailing></mailingList>')


def cap_xml():
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<MailingCap {NS}><snapshot><enabled opt="true,false"/>'
            '<interval opt="2,3,4,5"/></snapshot></MailingCap>')


def send(d, rcpts, subject, body, jpg=None):
    """Wysyla maila. Zwraca 'ok' albo opis bledu zgodny z komunikatami panelu (errorDescription)."""
    if not d["host"] or not d["addr"] or not rcpts:
        return "unknown error"
    m = EmailMessage()
    m["From"] = f'{d["name"]} <{d["addr"]}>' if d["name"] else d["addr"]
    m["To"] = ", ".join(rcpts); m["Subject"] = subject; m.set_content(body)
    if jpg:
        m.add_attachment(jpg, maintype="image", subtype="jpeg", filename="snapshot.jpg")
    try:
        ctx = ssl.create_default_context()
        if d["ssl"] and int(d["port"]) == 465:
            s = smtplib.SMTP_SSL(d["host"], int(d["port"]), timeout=15, context=ctx)
        else:
            s = smtplib.SMTP(d["host"], int(d["port"]), timeout=15)
            s.ehlo()
            if d["ssl"] or s.has_extn("starttls"):
                s.starttls(context=ctx); s.ehlo()
        with s:
            if d["auth"] and d["user"]:
                s.login(d["user"], d["password"])
            s.send_message(m)
        return "ok"
    except smtplib.SMTPAuthenticationError:
        return "user or password error"
    except (OSError, smtplib.SMTPConnectError):
        return "connect server fail"
    except Exception as e:
        print("mailer", type(e).__name__, e, flush=True)
        return "unknown error"


def test(x):
    d = parse(x)
    r = send(d, [t["addr"] for t in d["to"] if t["addr"]], f"[{d['name']}] Test e-mail",
             "To jest wiadomosc testowa z rejestratora NVR. Konfiguracja poczty dziala.")
    print("mailer test ->", r, flush=True)
    return r


def event_loop(snapshot, cam_name):
    """Watek: nowe zdarzenia z events.db -> mail (limit MIN_GAP s na kamera+typ)."""
    db = os.path.join(os.environ.get("REC_DIR", "/data"), "events.db")
    last = None; seen = {}
    while True:
        time.sleep(5)
        try:
            c = _dbm.connect(db)
            if last is None:
                last = c.execute("SELECT COALESCE(MAX(id),0) FROM ev").fetchone()[0]
            rows = c.execute("SELECT id,cam,type,start FROM ev WHERE id>? ORDER BY id", (last,)).fetchall()
            c.close()
            if not rows:
                continue
            last = rows[-1][0]
            d = load()
            rc = [t["addr"] for t in d["to"] if t["addr"]]
            if not d["host"] or not rc:
                continue
            for _, cam, typ, st in rows:
                if time.time() - seen.get((cam, typ), 0) < MIN_GAP:
                    continue
                if int(cam) == 0 and typ in ("diskfull", "diskerror"):   # System > Event settings > Exception: bez e-maila tylko gdy ustawiono jawnie
                    try:
                        import conf
                        x = conf.load("exception_triggers.json").get(typ)
                        if x and "<notificationMethod>email<" not in x:
                            continue
                    except Exception: pass
                seen[(cam, typ)] = time.time()
                jpg = None
                if typ in ("facedetection", "facesnap", "facecapture"):
                    try:                                                  # zrzut twarzy zamiast calej klatki
                        fr = c2 = _dbm.connect(db)
                        r0 = c2.execute("SELECT path FROM faces WHERE cam=? AND ts>=? ORDER BY ts DESC LIMIT 1", (cam, st - 2)).fetchone()
                        if r0: jpg = open(r0[0], "rb").read()
                    except Exception: jpg = None
                if d["snap"] and not jpg:
                    try: jpg = snapshot(int(cam) * 100 + 1)
                    except Exception: jpg = None
                nm = cam_name(int(cam))
                when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st))
                r = send(d, rc, f"[{d['name']}] {nm}: {typ}", f"Zdarzenie: {typ}\nKamera: {nm} (kanal {cam})\nCzas: {when}", jpg)
                LAST.update(ts=time.time(), ok=(r == "ok"), msg=r)
                print(f"mailer event cam {cam} {typ} -> {r}", flush=True)
        except Exception as e:
            print("mailer loop", type(e).__name__, e, flush=True)
