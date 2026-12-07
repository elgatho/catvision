#!/usr/bin/env python3
"""Generuje brand/img/* : sprite'y panelu z czerwonymi akcentami przekolorowane na morski (CATvision). Uzycie: recolor.py <webs/doc/ui/images>"""
import sys, os, colorsys
from PIL import Image
SRC = sys.argv[1]; OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "brand", "img")
SKIP = {"error.png", "face_fail.png", "vca-icons.png"}
n = 0
for dp, _, fs in os.walk(SRC):
    for f in fs:
        if not f.endswith(".png") or f in SKIP:
            continue
        p = os.path.join(dp, f); im = Image.open(p).convert("RGBA"); px = im.load(); ch = 0
        for y in range(im.height):
            for x in range(im.width):
                r, g, b, a = px[x, y]
                if a < 10:
                    continue
                h, l, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
                if s > 0.4 and (h < 0.04 or h > 0.94) and 0.15 < l < 0.75:
                    r2, g2, b2 = colorsys.hls_to_rgb(0.5, l * 0.85, s)
                    px[x, y] = (int(r2 * 255), int(g2 * 255), int(b2 * 255), a); ch += 1
        if ch > 20:
            rel = os.path.relpath(p, SRC); o = os.path.join(OUT, rel); os.makedirs(os.path.dirname(o), exist_ok=True)
            im.save(o); n += 1; print(rel, ch)
print(n, "plikow")
