"""Wlasny muxer MPEG-PS (wzorzec: strumien odtwarzania prawdziwego rejestratora): pack + PSM 'HK' + PES wideo H.265."""
import os, struct

_dir = os.path.dirname(os.path.abspath(__file__))
_ps = open(os.path.join(_dir, "sdk_pb_head.bin"), "rb").read()
PSM = bytes.fromhex(os.environ.get("SDK_PSM", "")) if os.environ.get("SDK_PSM") else None
if PSM is None:
    PSM = open(os.path.join(_dir, "sdk_psm.bin"), "rb").read()   # 000001bc ... (100 B z przechwyconego strumienia)
MUXRATE = 41944
PES_MAX = 63000


def pack_hdr(scr):
    v = (1 << 46) | (((scr >> 30) & 7) << 43) | (1 << 42) | (((scr >> 15) & 0x7fff) << 27) | (1 << 26) | ((scr & 0x7fff) << 11) | (1 << 10) | 1
    return b"\x00\x00\x01\xba" + v.to_bytes(6, "big") + ((MUXRATE << 2) | 3).to_bytes(3, "big") + b"\xfe" + b"\xff" * 6


def pts_bytes(p):
    return bytes([0x20 | (((p >> 30) & 7) << 1) | 1]) + ((((p >> 15) & 0x7fff) << 1) | 1).to_bytes(2, "big") + (((p & 0x7fff) << 1) | 1).to_bytes(2, "big")


def pes(data, pts=None):
    if pts is not None:
        hdr = b"\x8c\x80\x07" + pts_bytes(pts) + b"\xff\xfc"
    else:
        hdr = b"\x8c\x00\x04\xff\xff\xff\xfc"
    return b"\x00\x00\x01\xe0" + struct.pack(">H", len(hdr) + len(data)) + hdr + data


def frame(nals, pts, key):
    """Jedna ramka (lista NAL bez startkodow) -> pack PS."""
    out = pack_hdr(pts)
    if key: out += PSM
    data = b"".join(b"\x00\x00\x00\x01" + n for n in nals)
    first = True
    for i in range(0, len(data), PES_MAX):
        out += pes(data[i:i + PES_MAX], pts if first else None); first = False
    return out
