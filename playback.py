"""ISAPI ContentMgmt: dailyDistribution + search nad indeksem nagran (recorder.py)."""
import os, re, sqlite3, time
import db as _dbm
os.environ.setdefault('TZ', os.environ.get('DEVICE_TZ', 'Europe/Warsaw')); time.tzset()   # czas urzadzenia, nie hosta
from datetime import datetime, timedelta, timezone
from xml.sax.saxutils import escape

REC_DIR = os.environ.get("REC_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "recordings"))
NS = 'xmlns="http://www.hikvision.com/ver20/XMLSchema" version="2.0"'


def _rows(cam, t0, t1):
    p = os.path.join(REC_DIR, "index.db")
    if not os.path.exists(p): return []
    c = _dbm.connect(p)
    rows = c.execute("SELECT path,start,end,size,stream FROM rec WHERE cam=? AND end>=? AND start<=? ORDER BY start",
                     (cam, t0, t1)).fetchall()
    main = [(r[1], r[2]) for r in rows if r[4] == 1]
    # main (s1) ma pierwszenstwo; sub (s2) tylko tam, gdzie nie ma nagrania main (nagrywanie dwustrumieniowe)
    out = [r[:4] for r in rows if r[4] == 1 or not any(a < r[2] and r[1] < b for a, b in main)]
    return out


def parse_ts(s):
    """'2026-11-18T10:00:00Z' (czas urzadzenia = lokalny, 'Z' tylko formalne) -> epoch lokalny."""
    s = s.strip().replace(" ", "T").rstrip("Z")
    if "-" not in s:   # 20261118T100000
        return datetime.strptime(s[:15], "%Y%m%dT%H%M%S").timestamp()
    return datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S").timestamp()


def fmt(ts):
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%dT%H:%M:%SZ")


def tg(x, t, d=""):
    m = re.search(rf"<{t}>(.*?)</{t}>", x, re.S)
    return m.group(1).strip() if m else d


def daily(track_id, body):
    import cams; cam = cams.cid_of(int(track_id) // 100) or 0
    y, mo = int(tg(body, "year")), int(tg(body, "monthOfYear"))
    t0 = datetime(y, mo, 1).timestamp()
    t1 = (datetime(y + (mo == 12), mo % 12 + 1, 1)).timestamp()
    days = {datetime.fromtimestamp(max(s, t0) + 1).day for _, s, e, _ in _rows(cam, t0, t1)}  # dni z nagraniem
    days |= {datetime.fromtimestamp(e).day for _, s, e, _ in _rows(cam, t0, t1) if t0 <= e < t1}
    n = (datetime(y + (mo == 12), mo % 12 + 1, 1) - datetime(y, mo, 1)).days
    out = "".join(f"<day><id>{d}</id><dayOfMonth>{d}</dayOfMonth><record>{'true' if d in days else 'false'}</record>"
                  f"<recordType>time</recordType></day>" for d in range(1, n + 1))
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<trackDailyDistribution {NS}><dayList>{out}</dayList></trackDailyDistribution>'


def _events(cam, t0, t1):
    f = os.path.join(REC_DIR, "events.db")
    if not os.path.exists(f): return []
    return _dbm.connect(f).execute(
        "SELECT type,start,end FROM ev WHERE cam=? AND end>=? AND start<=? ORDER BY start", (cam, t0, t1)).fetchall()


def _item(tid, s, e, typ, name, size, host):
    uri = (f"rtsp://{host}/Streaming/tracks/{tid}?starttime={fmt(s).replace('-','').replace(':','')}"
           f"&amp;endtime={fmt(e).replace('-','').replace(':','')}&amp;name={name}&amp;size={size}")
    return (f"<searchMatchItem><sourceID>{{00000000-0000-0000-0000-000000000000}}</sourceID><trackID>{tid}</trackID>"
            f"<timeSpan><startTime>{fmt(s)}</startTime><endTime>{fmt(e)}</endTime></timeSpan>"
            "<mediaSegmentDescriptor><contentType>video</contentType><codecType>H.264-BP</codecType>"
            f"<playbackURI>{uri}</playbackURI></mediaSegmentDescriptor>"
            f"<metadataMatches><metadataDescriptor>recordType.meta.std-cgi.com/{typ}</metadataDescriptor></metadataMatches></searchMatchItem>")


def search(body, host="127.0.0.1"):
    import cams; tid = int(tg(body, "trackID", "101")); cam, st = (cams.cid_of(tid // 100) or 0), tid % 100
    t0, t1 = parse_ts(tg(body, "startTime")), parse_ts(tg(body, "endTime"))
    pos, mx = int(tg(body, "searchResultPostion", "0")), int(tg(body, "maxResults", "100"))
    rows = _rows(cam, t0, t1)
    entries = [(s, e, "timing", os.path.basename(pth), size) for pth, s, e, size in rows]
    for typ, s, e in _events(cam, t0, t1):
        seg = next((r for r in rows if r[1] <= s <= r[2] + 1), rows[0] if rows else None)
        if seg: entries.append((s, max(e, s + 1), typ, os.path.basename(seg[0]), seg[3]))
    entries.sort(key=lambda x: x[0])
    page, more = entries[pos:pos + mx], len(entries) > pos + mx
    items = "".join(_item(tid, s, e, typ, name, size, host) for s, e, typ, name, size in page)
    status = "MORE" if more else "OK"
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<CMSearchResult {NS}><searchID>{escape(tg(body,"searchID"))}</searchID>'
            f"<responseStatus>true</responseStatus><responseStatusStrg>{status}</responseStatusStrg>"
            f"<numOfMatches>{len(page)}</numOfMatches><matchList>{items}</matchList></CMSearchResult>")
