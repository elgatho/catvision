"""Wejscie ffmpeg dla kanalu kamery: przez relay (RELAY=http://relay:9100, jedna sesja do kamery) albo bezposrednio RTSP."""
import os
from urllib.parse import quote

RELAY = os.environ.get("RELAY", "").rstrip("/")
PROBE = os.environ.get("FFMPEG_PROBE", "500000")  # 3 MB dawalo ~4 s opoznienia startu podgladu


def input_args(c, n):
    """c = wiersz kamery, n = kanal*100+strumien -> lista argumentow ffmpeg do '-i'."""
    if RELAY:
        return ["-f", "mpegts", "-probesize", PROBE, "-analyzeduration", PROBE, "-i", f"{RELAY}/s/{n}"]
    import cams
    url = cams.rtsp_url(c, n)
    return ["-rtsp_transport", "tcp", "-i", url]
