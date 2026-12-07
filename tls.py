"""TLS: self-signed cert w /data/tls/{cert,key}.pem (10 lat, generowany przy 1. starcie; podmiana = wgranie wlasnych plikow + restart)."""
import os, ssl, subprocess, socket
import conf

DIR = os.path.join(os.environ.get("REC_DIR", "/data"), "tls")


def _ips():
    out = {"127.0.0.1"}
    try:
        out.add(socket.gethostbyname(socket.gethostname()))
    except OSError:
        pass
    for x in os.environ.get("TLS_SAN", "").split(","):
        if x.strip():
            out.add(x.strip())
    return sorted(out)


def context():
    cert, key = os.path.join(DIR, "cert.pem"), os.path.join(DIR, "key.pem")
    os.makedirs(DIR, exist_ok=True)
    import fcntl
    lk = open(os.path.join(DIR, ".lock"), "w"); fcntl.flock(lk, fcntl.LOCK_EX)   # api i ws startuja rownolegle
    if not (os.path.isfile(cert) and os.path.isfile(key)):
        san = ",".join(("IP:" if x[0].isdigit() else "DNS:") + x for x in _ips() + ["localhost"])
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "3650", "-subj", "/CN=NVR-PoC",
                        "-addext", "subjectAltName=" + san, "-keyout", key, "-out", cert], check=True, capture_output=True)
        os.chmod(key, 0o600)
    lk.close()
    c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    c.load_cert_chain(cert, key)
    return c


def wrap(ctx, sock):
    return ctx.wrap_socket(sock, server_side=True, do_handshake_on_connect=False)


def info():
    """Dane aktualnego certyfikatu + ustawienia przekierowania."""
    cert = os.path.join(DIR, "cert.pem")
    out = {"subject": "", "issuer": "", "not_after": "", "san": "", "selfsigned": True}
    try:
        t = subprocess.run(["openssl", "x509", "-in", cert, "-noout", "-subject", "-issuer", "-enddate", "-ext", "subjectAltName"],
                           capture_output=True, text=True, timeout=10).stdout.splitlines()
        for l in t:
            if l.startswith("subject="): out["subject"] = l[8:].strip()
            elif l.startswith("issuer="): out["issuer"] = l[7:].strip()
            elif l.startswith("notAfter="): out["not_after"] = l[9:].strip()
            elif "IP Address" in l or "DNS:" in l: out["san"] = l.strip()
        out["selfsigned"] = out["subject"] == out["issuer"]
    except Exception:
        pass
    cfg = conf.load("tls.json", {}) or {}
    out["redirect"] = bool(cfg.get("redirect"))
    out["port"] = int(cfg.get("port") or os.environ.get("HTTPS_PORT") or 8444)
    return out


def install(cert_pem, key_pem):
    """Waliduje pare cert+klucz i zapisuje (ValueError przy bledzie). Wymaga restartu."""
    import tempfile
    if "BEGIN CERTIFICATE" not in cert_pem or "PRIVATE KEY" not in key_pem:
        raise ValueError("PEM certificate and private key required")
    with tempfile.TemporaryDirectory() as d:
        c, k = os.path.join(d, "c.pem"), os.path.join(d, "k.pem")
        open(c, "w").write(cert_pem); open(k, "w").write(key_pem)
        try:
            ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(c, k)
        except ssl.SSLError as e:
            raise ValueError("Certificate and key do not match or are invalid: %s" % e.reason)
    os.makedirs(DIR, exist_ok=True)
    for n, v in (("cert.pem", cert_pem), ("key.pem", key_pem)):
        pth = os.path.join(DIR, n)
        open(pth, "w").write(v)
    os.chmod(os.path.join(DIR, "key.pem"), 0o600)
