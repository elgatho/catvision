"""Ustawienia serwera zmieniane w panelu (System > Services > Settings), zapis w /data/server.json.
Zmienne srodowiskowe zostaja tylko jako wartosc domyslna (zgodnosc wsteczna)."""
import os, conf

KEYS = ("browser_native_passthrough", "sdk_h264_passthrough")


def _default():
    return {"browser_native_passthrough": os.environ.get("BROWSER_NATIVE_PASSTHROUGH", "0") == "1",
            "sdk_h264_passthrough": os.environ.get("SDK_H264_PASSTHROUGH", "0") == "1"}


def get_config():
    d = _default()
    d.update({k: v for k, v in (conf.load("server.json", {}) or {}).items() if k in KEYS})
    return d


def set_config(j):
    d = get_config()
    for k in KEYS:
        if k in j: d[k] = bool(j[k])
    conf.save("server.json", d)
    return d


def browser_native_passthrough():
    return bool(get_config()["browser_native_passthrough"])


def sdk_h264_passthrough():
    """EKSPERYMENTALNE: kamera H.264 w SDK/Hik-Connect natywnie (bez transkodowania do H.265)."""
    return bool(get_config()["sdk_h264_passthrough"])
