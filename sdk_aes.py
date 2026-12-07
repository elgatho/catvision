"""Minimalny AES-128 ECB (szyfrowanie), czysty Python - bez zaleznosci."""
def _xt(a): return ((a << 1) ^ 0x11b) & 0xff if a & 0x80 else a << 1
def _mk():
    sb = [0] * 256; p = q = 1
    while True:
        p = p ^ ((p << 1) & 0xff) ^ (0x1b if p & 0x80 else 0)
        q ^= q << 1; q ^= q << 2; q ^= q << 4; q &= 0xff
        if q & 0x80: q ^= 0x09
        x = q ^ ((q << 1 | q >> 7) & 0xff) ^ ((q << 2 | q >> 6) & 0xff) ^ ((q << 3 | q >> 5) & 0xff) ^ ((q << 4 | q >> 4) & 0xff)
        sb[p] = (x ^ 0x63) & 0xff
        if p == 1: break
    sb[0] = 0x63
    return sb
SB = _mk()
def _expand(key):
    w = [list(key[i:i + 4]) for i in range(0, 16, 4)]; rc = 1
    for i in range(4, 44):
        t = list(w[i - 1])
        if i % 4 == 0:
            t = t[1:] + t[:1]; t = [SB[b] for b in t]; t[0] ^= rc; rc = _xt(rc)
        w.append([a ^ b for a, b in zip(w[i - 4], t)])
    return [sum(w[4 * r:4 * r + 4], []) for r in range(11)]
def encrypt_block(rk, b):
    s = [x ^ k for x, k in zip(b, rk[0])]
    for r in range(1, 11):
        s = [SB[x] for x in s]
        s = [s[(i + 4 * (i % 4)) % 16] for i in range(16)]   # ShiftRows
        if r < 10:
            o = []
            for c in range(4):
                a = s[4 * c:4 * c + 4]
                t = a[0] ^ a[1] ^ a[2] ^ a[3]
                o += [a[i] ^ t ^ _xt(a[i] ^ a[(i + 1) % 4]) for i in range(4)]
            s = o
        s = [x ^ k for x, k in zip(s, rk[r])]
    return bytes(s)
def ecb_encrypt(key, data):
    rk = _expand(key); assert len(data) % 16 == 0
    return b"".join(encrypt_block(rk, data[i:i + 16]) for i in range(0, len(data), 16))
