"""Hikvision SADP (Search Active Devices Protocol) discovery and device commands.

Pure Python standard library implementation (UDP multicast 239.255.255.250:37020)
with broadcast fallback, fail-closed command acknowledgement parsing, network
parameter validation, and secret redaction for logs.
"""
import ipaddress
import re
import select
import socket
import struct
import subprocess
import sys
import time
import uuid
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

MULTICAST_ADDR = "239.255.255.250"
PORT = 37020
MAX_PACKET_SIZE = 65535
DEFAULT_TIMEOUT = 5.0
MAX_TIMEOUT = 30.0

_SENSITIVE_XML_RE = re.compile(
    r"<(Password|Code|SecurityCode)>[^<]*</(Password|Code|SecurityCode)>",
    re.IGNORECASE,
)

# Command templates derived from SADP protocol tooling. All dynamic values are
# XML-escaped in build_command_xml().
COMMANDS = {
    "inquiry": {
        "name": "inquiry",
        "description": "Discover active/inactive devices",
        "needs_mac": False,
        "needs_password": False,
        "template": '<?xml version="1.0" encoding="utf-8"?><Probe><Uuid>{uuid}</Uuid><Types>inquiry</Types></Probe>',
    },
    "inquiry_v32": {
        "name": "inquiry_v32",
        "description": "Discover devices (v32 format)",
        "needs_mac": False,
        "needs_password": False,
        "template": '<?xml version="1.0" encoding="utf-8"?><Probe><Uuid>{uuid}</Uuid><Types>inquiry_v32</Types></Probe>',
    },
    "exchangecode": {
        "name": "exchangecode",
        "description": "Get exchange code for password reset",
        "needs_mac": True,
        "needs_password": False,
        "template": '<?xml version="1.0" encoding="utf-8"?><Probe><Uuid>{uuid}</Uuid><MAC>{mac}</MAC><Types>exchangecode</Types><Code></Code></Probe>',
    },
    "getencryptstring": {
        "name": "getencryptstring",
        "description": "Get device encryption string",
        "needs_mac": True,
        "needs_password": False,
        "template": '<?xml version="1.0" encoding="utf-8"?><Probe><Uuid>{uuid}</Uuid><MAC>{mac}</MAC><Types>getencryptstring</Types></Probe>',
    },
    "getencryptstring_v31": {
        "name": "getencryptstring_v31",
        "description": "Get device encryption string (v31 format)",
        "needs_mac": True,
        "needs_password": False,
        "template": '<?xml version="1.0" encoding="utf-8"?><Probe><Uuid>{uuid}</Uuid><MAC>{mac}</MAC><Types>getencryptstring_v31</Types></Probe>',
    },
    "getbindlist": {
        "name": "getbindlist",
        "description": "Get device cloud binding list",
        "needs_mac": True,
        "needs_password": False,
        "template": '<?xml version="1.0" encoding="utf-8"?><Probe><Uuid>{uuid}</Uuid><MAC>{mac}</MAC><Types>getBindList</Types></Probe>',
    },
    "getqrcodes": {
        "name": "getqrcodes",
        "description": "Get QR codes for device",
        "needs_mac": True,
        "needs_password": False,
        "template": '<?xml version="1.0" encoding="utf-8"?><Probe><Uuid>{uuid}</Uuid><MAC>{mac}</MAC><Types>GetQRcodes</Types></Probe>',
    },
    "activate": {
        "name": "activate",
        "description": "Activate an inactive device with a new password",
        "needs_mac": True,
        "needs_password": True,
        "template": '<?xml version="1.0" encoding="utf-8"?><Probe><Uuid>{uuid}</Uuid><MAC>{mac}</MAC><Types>activate</Types><Password>{password}</Password></Probe>',
    },
    "update": {
        "name": "update",
        "description": "Update device network parameters",
        "needs_mac": True,
        "needs_password": True,
        "template": (
            '<?xml version="1.0" encoding="utf-8"?><Probe><Uuid>{uuid}</Uuid>'
            '<Types>update</Types><PWErrorParse>true</PWErrorParse>'
            '<MAC>{mac}</MAC><Password>{password}</Password>'
            '<IPv4Address>{ip}</IPv4Address><CommandPort>{port}</CommandPort>'
            '<IPv4SubnetMask>{mask}</IPv4SubnetMask><IPv4Gateway>{gateway}</IPv4Gateway>'
            '<DHCP>{dhcp}</DHCP></Probe>'
        ),
    },
    "reboot": {
        "name": "reboot",
        "description": "Reboot the device",
        "needs_mac": True,
        "needs_password": True,
        "template": '<?xml version="1.0" encoding="utf-8"?><Probe><Uuid>{uuid}</Uuid><MAC>{mac}</MAC><Types>reboot</Types><Password>{password}</Password></Probe>',
    },
    "restore": {
        "name": "restore",
        "description": "Restore device to factory defaults",
        "needs_mac": True,
        "needs_password": True,
        "template": '<?xml version="1.0" encoding="utf-8"?><Probe><Uuid>{uuid}</Uuid><MAC>{mac}</MAC><Types>restore</Types><Password>{password}</Password></Probe>',
    },
    "setmailbox": {
        "name": "setmailbox",
        "description": "Set recovery email address",
        "needs_mac": True,
        "needs_password": True,
        "template": '<?xml version="1.0" encoding="utf-8"?><Probe><Uuid>{uuid}</Uuid><MAC>{mac}</MAC><Types>SetMailBox</Types><MailBox>{email}</MailBox><Password>{password}</Password></Probe>',
    },
    "ezvizunbind": {
        "name": "ezvizunbind",
        "description": "Unbind device from cloud service",
        "needs_mac": True,
        "needs_password": True,
        "template": '<?xml version="1.0" encoding="utf-8"?><Probe><Uuid>{uuid}</Uuid><MAC>{mac}</MAC><Types>ezvizUnbind</Types><Password>{password}</Password></Probe>',
    },
    "resetpassword": {
        "name": "resetpassword",
        "description": "Reset password using security code",
        "needs_mac": True,
        "needs_password": True,
        "template": '<?xml version="1.0" encoding="utf-8"?><Probe><Uuid>{uuid}</Uuid><MAC>{mac}</MAC><Types>resetPassword</Types><Code>{code}</Code><Password>{password}</Password></Probe>',
    },
    "securitycode": {
        "name": "securitycode",
        "description": "Submit security code for password reset",
        "needs_mac": True,
        "needs_password": True,
        "template": '<?xml version="1.0" encoding="utf-8"?><Probe><Uuid>{uuid}</Uuid><MAC>{mac}</MAC><Types>securityCode</Types><SecurityCode>{code}</SecurityCode><Password>{password}</Password></Probe>',
    },
}

_COMMAND_ORDER = (
    "inquiry", "inquiry_v32", "exchangecode", "getencryptstring",
    "getencryptstring_v31", "getqrcodes", "getbindlist",
    "resetpassword", "securitycode",
    "activate", "update", "reboot", "restore", "setmailbox", "ezvizunbind",
)

_MSG_MAP = {
    "command_confirmed": "Command confirmed by device",
    "command_password_error": "Wrong device password",
    "command_rejected": "Command rejected by device",
    "command_no_response": "No response from device",
    "command_unconfirmed": "Unconfirmed or invalid device response",
    "command_failed": "Command failed",
}


def normalize_mac(value):
    """Return lowercase 12-hex MAC string without separators, or empty string if invalid."""
    if not value:
        return ""
    compact = str(value).strip().replace(":", "").replace("-", "").lower()
    return compact if re.fullmatch(r"[0-9a-f]{12}", compact) else ""


def format_mac(value, sep=":"):
    """Format a MAC address as uppercase AA:BB:CC:DD:EE:FF (or custom separator)."""
    norm = normalize_mac(value)
    if not norm:
        return ""
    return sep.join(norm[i:i + 2] for i in range(0, 12, 2)).upper()


def redact_xml(xml_text):
    """Replace contents of sensitive XML tags (Password, Code, SecurityCode) with '***'."""
    def _sub(m):
        s = m.group(0)
        return s[:s.index(">") + 1] + "***" + s[s.rindex("<"):]
    return _SENSITIVE_XML_RE.sub(_sub, str(xml_text or ""))


def list_commands():
    """Return metadata for all supported SADP commands."""
    out = []
    for name in _COMMAND_ORDER:
        c = COMMANDS[name]
        out.append({
            "name": c["name"],
            "description": c["description"],
            "needs_mac": c["needs_mac"],
            "needs_password": c["needs_password"],
        })
    return out


def build_probe(probe_type="inquiry", probe_uuid=None):
    """Build an encoded SADP discovery XML probe."""
    uid = probe_uuid or str(uuid.uuid4())
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<Probe><Uuid>%s</Uuid><Types>%s</Types></Probe>'
        % (escape(str(uid)), escape(str(probe_type)))
    ).encode("utf-8")


def validate_network_settings(ip, mask, gateway="", port=8000, dhcp=False):
    """Validate SADP IPv4 network settings. Returns error message string or None."""
    try:
        p = int(str(port).strip())
        if not str(port).strip().isascii() or not str(port).strip().isdecimal() or not 1 <= p <= 65535:
            return "invalid port (must be 1-65535)"
    except (ValueError, TypeError):
        return "invalid port (must be 1-65535)"
    if dhcp:
        return None
    ip_s = str(ip or "").strip()
    mask_s = str(mask or "").strip()
    gw_s = str(gateway or "").strip()
    try:
        addr = ipaddress.IPv4Address(ip_s)
        if addr.is_unspecified or addr.is_loopback or addr.is_multicast:
            return "invalid IPv4 address"
    except ipaddress.AddressValueError:
        return "invalid IPv4 address"
    try:
        ipaddress.IPv4Address(mask_s)
        net = ipaddress.IPv4Network(f"{ip_s}/{mask_s}", strict=False)
        if str(net.netmask) != mask_s:
            return "invalid subnet mask"
    except (ipaddress.AddressValueError, ipaddress.NetmaskValueError):
        return "invalid subnet mask"
    if addr == ipaddress.IPv4Address("255.255.255.255") or (
        net.prefixlen < 31 and addr in (net.network_address, net.broadcast_address)
    ):
        return "invalid IPv4 address for subnet"
    if gw_s and gw_s != "0.0.0.0":
        try:
            router = ipaddress.IPv4Address(gw_s)
            if (
                router not in net
                or router == addr
                or router.is_loopback
                or router.is_multicast
                or router.is_unspecified
                or (net.prefixlen < 31 and router in (net.network_address, net.broadcast_address))
            ):
                return "invalid gateway address"
        except ipaddress.AddressValueError:
            return "invalid gateway address"
    return None


def build_command_xml(cmd_name, opts=None):
    """Build XML payload for a named SADP command. Raises ValueError on invalid input."""
    opts = dict(opts or {})
    cmd = COMMANDS.get(cmd_name)
    if not cmd:
        raise ValueError("unknown SADP command: %s" % cmd_name)
    uid = escape(str(opts.get("uuid") or uuid.uuid4()))
    mac_raw = opts.get("mac") or opts.get("target_mac") or ""
    mac_fmt = format_mac(mac_raw, sep="-") if mac_raw else ""
    if cmd["needs_mac"] and not mac_fmt:
        raise ValueError("valid MAC address required for %s" % cmd_name)
    pw = str(opts.get("password") or "")
    if cmd["needs_password"] and not pw:
        raise ValueError("password required for %s" % cmd_name)
    code = str(opts.get("code") or "")
    if cmd_name in ("resetpassword", "securitycode") and not code:
        raise ValueError("security code required for %s" % cmd_name)
    email = str(opts.get("email") or "").strip()
    if cmd_name == "setmailbox" and not email:
        raise ValueError("email address required for %s" % cmd_name)

    if cmd_name == "update":
        dhcp = bool(opts.get("dhcp"))
        new_ip = str(opts.get("new_ip") or opts.get("ip") or opts.get("target_ip") or "").strip()
        new_mask = str(opts.get("new_mask") or opts.get("mask") or "255.255.255.0").strip()
        new_gw = str(opts.get("new_gateway") or opts.get("gateway") or "").strip()
        new_port = opts.get("new_port") if opts.get("new_port") not in (None, "") else (opts.get("port") or 8000)
        err = validate_network_settings(new_ip, new_mask, new_gw, new_port, dhcp=dhcp)
        if err:
            raise ValueError(err)
        return cmd["template"].format(
            uuid=uid,
            mac=escape(mac_fmt),
            password=escape(pw),
            ip=escape(new_ip),
            port=int(str(new_port).strip()),
            mask=escape(new_mask),
            gateway=escape(new_gw),
            dhcp="true" if dhcp else "false",
        )

    return cmd["template"].format(
        uuid=uid,
        mac=escape(mac_fmt),
        password=escape(pw),
        code=escape(code),
        email=escape(email),
    )


def _extract_xml_fragment(raw):
    """Extract XML bytes starting from <?xml or <ProbeMatch, stripping binary prefix/NULs."""
    if isinstance(raw, str):
        data = raw.encode("utf-8", errors="replace")
    else:
        data = bytes(raw or b"")
    for marker in (b"<?xml", b"<ProbeMatch"):
        idx = data.find(marker)
        if idx != -1:
            frag = data[idx:].rstrip(b"\x00 \r\n")
            end = frag.rfind(b">")
            if end != -1:
                return frag[:end + 1]
            return frag
    return None


def _decode_xml(xml_bytes):
    try:
        text = xml_bytes.decode("utf-8")
    except UnicodeDecodeError:
        text = xml_bytes.decode("latin-1")
    return ET.fromstring(text)


def _int_or_default(val, default=0):
    try:
        return int(str(val).strip())
    except (ValueError, TypeError):
        return default


def parse_response(data, addr=("", 0), adapter_ip=""):
    """Parse a SADP ProbeMatch UDP payload into a device dict, or None if invalid."""
    xml_bytes = _extract_xml_fragment(data)
    if xml_bytes is None:
        return None
    try:
        root = _decode_xml(xml_bytes)
    except ET.ParseError:
        return None
    if root.tag.rsplit("}", 1)[-1].lower() != "probematch":
        return None

    fields = {}
    for child in root:
        key = child.tag.rsplit("}", 1)[-1].lower()
        if child.text and child.text.strip():
            fields[key] = child.text.strip()
        elif key not in fields:
            fields[key] = ""

    mac_raw = fields.get("mac", "")
    mac_key = normalize_mac(mac_raw)
    if not mac_key:
        return None

    activated_raw = fields.get("activated", "true").lower()
    if activated_raw in ("true", "active", "1"):
        activated = True
        state = "Active"
    elif activated_raw in ("false", "inactive", "0"):
        activated = False
        state = "Inactive"
    else:
        activated = activated_raw != "false"
        state = activated_raw.capitalize()

    name = (
        fields.get("devicename")
        or fields.get("devicedescription")
        or fields.get("hostname")
        or fields.get("customizedinfo")
        or fields.get("devname")
        or ""
    )

    return {
        "ip": fields.get("ipv4address") or (addr[0] if addr else ""),
        "mac": format_mac(mac_key, sep=":"),
        "mac_key": mac_key,
        "name": name,
        "device_type": fields.get("devicetype", ""),
        "device_description": fields.get("devicedescription", ""),
        "serial": fields.get("devicesn") or fields.get("serialnumber", ""),
        "software_version": fields.get("softwareversion", ""),
        "dsp_version": fields.get("dspversion", ""),
        "boot_time": fields.get("boottime", ""),
        "activated": activated,
        "state": state,
        "command_port": _int_or_default(fields.get("commandport") or fields.get("port"), 8000),
        "http_port": _int_or_default(fields.get("httpport"), 80),
        "subnet": fields.get("ipv4subnetmask", "255.255.255.0"),
        "gateway": fields.get("ipv4gateway", ""),
        "dhcp": fields.get("dhcp", "false").lower() in ("true", "1", "yes"),
        "ipv6_address": fields.get("ipv6address", ""),
        "ipv6_gateway": fields.get("ipv6gateway", ""),
        "ipv6_mask_len": _int_or_default(fields.get("ipv6masklen"), 0),
        "password_reset_mode": fields.get("passwordresetmodesecond", ""),
        "support_hc_platform": fields.get("supporthcplatform", ""),
        "hc_platform_enable": fields.get("hcplatformenable", ""),
        "support_reset": fields.get("support", ""),
        "encoder": fields.get("encoder", ""),
        "oem_info": fields.get("oeminfo", ""),
        "analog_channels": _int_or_default(fields.get("analogchannelnum"), 0),
        "digital_channels": _int_or_default(fields.get("digitalchannelnum"), 0),
        "sdk_tls_port": _int_or_default(fields.get("sdkovertlsport"), 0),
        "sdk_server_status": fields.get("sdkserverstatus", ""),
        "source_ip": addr[0] if addr else "",
        "adapter_ip": adapter_ip or "",
    }


def parse_command_response(raw, operation="update", expected_mac=""):
    """Fail-closed parser for SADP command replies.

    Returns (ok: bool, code: str, message: str). Never returns raw XML to avoid
    leaking credentials or device reset tokens.
    """
    text = raw.decode("utf-8", errors="replace") if isinstance(raw, (bytes, bytearray)) else str(raw or "")
    if not text.strip():
        return False, "command_no_response", _MSG_MAP["command_no_response"]
    m_start = re.search(r"<(?:[\w.-]+:)?ProbeMatch\b", text)
    if not m_start:
        return False, "command_unconfirmed", _MSG_MAP["command_unconfirmed"]
    frag = text[m_start.start():].rstrip("\x00 \r\n")
    m_end = re.search(r"</(?:[\w.-]+:)?ProbeMatch\s*>", frag)
    if not m_end:
        return False, "command_unconfirmed", _MSG_MAP["command_unconfirmed"]
    try:
        root = ET.fromstring(frag[:m_end.end()])
    except ET.ParseError:
        return False, "command_unconfirmed", _MSG_MAP["command_unconfirmed"]
    fields = {
        el.tag.rsplit("}", 1)[-1].lower(): (el.text or "").strip().lower()
        for el in root
    }
    exp_norm = normalize_mac(expected_mac)
    if exp_norm and normalize_mac(fields.get("mac", "")) != exp_norm:
        return False, "command_unconfirmed", _MSG_MAP["command_unconfirmed"]
    op_lower = str(operation or "").lower()
    if fields.get("types", "") not in ("", op_lower):
        return False, "command_unconfirmed", _MSG_MAP["command_unconfirmed"]
    result = fields.get("result", "")
    if result in ("pwerror", "passworderror", "errorpassword") or fields.get("pwerror") in ("true", "1"):
        return False, "command_password_error", _MSG_MAP["command_password_error"]
    if result in ("0", "success"):
        return True, "command_confirmed", _MSG_MAP["command_confirmed"]
    code = "command_rejected" if result else "command_unconfirmed"
    return False, code, _MSG_MAP[code]


def get_interfaces():
    """Return list of active non-loopback IPv4 interface dicts: {ip, broadcast}."""
    ifaces = []
    seen = set()
    try:
        if sys.platform.startswith("linux"):
            res = subprocess.run(
                ["ip", "-4", "-o", "addr", "show", "scope", "global"],
                capture_output=True, text=True, timeout=5,
            )
            for line in res.stdout.splitlines():
                parts = line.split()
                ip_addr, brd = "", ""
                for i, p in enumerate(parts):
                    if p == "inet" and i + 1 < len(parts):
                        ip_addr = parts[i + 1].split("/")[0]
                    elif p == "brd" and i + 1 < len(parts):
                        brd = parts[i + 1]
                if ip_addr and ip_addr != "127.0.0.1" and ip_addr not in seen:
                    seen.add(ip_addr)
                    ifaces.append({"ip": ip_addr, "broadcast": brd})
        else:
            host = socket.gethostname()
            for info in socket.getaddrinfo(host, None, socket.AF_INET):
                ip_addr = info[4][0]
                if ip_addr != "127.0.0.1" and ip_addr not in seen:
                    seen.add(ip_addr)
                    ifaces.append({"ip": ip_addr, "broadcast": ""})
    except Exception:
        pass
    return ifaces or [{"ip": "0.0.0.0", "broadcast": ""}]


def _broadcast_targets(ifaces):
    targets = ["255.255.255.255"]
    for iface in ifaces:
        b = iface.get("broadcast") or ""
        if b and b not in targets:
            targets.append(b)
    return targets


def _open_sadp_socket(bind_port=PORT):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
    except (AttributeError, OSError):
        pass
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1024 * 1024)
    except OSError:
        pass
    try:
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 4)
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 1)
    except OSError:
        pass
    try:
        sock.bind(("", bind_port))
    except OSError:
        sock.bind(("", 0))
    return sock


def _join_multicast(sock, ifaces):
    for iface in ifaces:
        ip = iface.get("ip") or ""
        if not ip or ip == "0.0.0.0":
            continue
        try:
            mreq = struct.pack("4s4s", socket.inet_aton(MULTICAST_ADDR), socket.inet_aton(ip))
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
        except OSError:
            pass


def _send_multicast_and_broadcast(sock, payload, ifaces):
    for iface in ifaces:
        ip = iface.get("ip") or ""
        try:
            if ip and ip != "0.0.0.0":
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(ip))
            sock.sendto(payload, (MULTICAST_ADDR, PORT))
        except OSError:
            pass
    for brd in _broadcast_targets(ifaces):
        try:
            sock.sendto(payload, (brd, PORT))
        except OSError:
            pass


def discover(timeout=DEFAULT_TIMEOUT, stop_event=None, on_device=None,
             interfaces_fn=None, socket_fn=None, select_fn=None):
    """Discover Hikvision devices on local subnets using SADP multicast/broadcast.

    Returns a list of parsed device dicts deduplicated by normalized MAC.
    """
    if stop_event is not None and stop_event.is_set():
        return []
    timeout = max(0.2, min(MAX_TIMEOUT, float(timeout or DEFAULT_TIMEOUT)))
    ifaces = (interfaces_fn or get_interfaces)()
    sock = (socket_fn or _open_sadp_socket)(PORT)
    sel = select_fn or select.select
    devices = {}

    try:
        _join_multicast(sock, ifaces)

        def _send_probes():
            uid = str(uuid.uuid4())
            for ptype in ("inquiry", "inquiry_v32"):
                _send_multicast_and_broadcast(sock, build_probe(ptype, uid), ifaces)

        _send_probes()
        now = time.monotonic()
        end_time = now + timeout
        resend_at = now + 2.0
        resent = False

        while True:
            if stop_event is not None and stop_event.is_set():
                break
            remaining = end_time - time.monotonic()
            if remaining <= 0:
                break
            if not resent and timeout >= 3.0 and time.monotonic() >= resend_at:
                _send_probes()
                resent = True
            ready, _, _ = sel([sock], [], [], min(remaining, 0.1))
            if stop_event is not None and stop_event.is_set():
                break
            if not ready:
                continue
            try:
                data, addr = sock.recvfrom(MAX_PACKET_SIZE)
            except OSError:
                continue
            dev = parse_response(data, addr)
            if dev and dev["mac_key"] not in devices:
                devices[dev["mac_key"]] = dev
                if on_device is not None:
                    on_device(dev)
    finally:
        sock.close()

    return sorted(devices.values(), key=lambda d: (d.get("ip") or "", d.get("mac") or ""))


def _response_matches(raw, target_mac_norm, target_ip):
    text = raw.decode("utf-8", errors="replace") if isinstance(raw, (bytes, bytearray)) else str(raw or "")
    if target_mac_norm:
        compact = text.lower().replace(":", "").replace("-", "")
        if target_mac_norm in compact:
            return True
        return False
    if target_ip:
        return ("<IPv4Address>%s</IPv4Address>" % target_ip) in text
    return False


def send_command(cmd_name, opts=None, timeout=DEFAULT_TIMEOUT, unicast=False,
                 interfaces_fn=None, socket_fn=None, select_fn=None, debug=False):
    """Send a SADP command and return a fail-closed result dict.

    Returns: {ok, code, message, command, mac, ip}. Never returns raw XML.
    """
    opts = dict(opts or {})
    xml_cmd = build_command_xml(cmd_name, opts)
    payload = xml_cmd.encode("utf-8")
    target_mac = format_mac(opts.get("mac") or opts.get("target_mac") or "", sep=":")
    target_mac_norm = normalize_mac(target_mac)
    target_ip = str(opts.get("target_ip") or opts.get("ip") or "").strip()
    if target_ip == "0.0.0.0":
        target_ip = ""

    if not unicast and not target_mac_norm and not target_ip:
        raise ValueError("target MAC or IP required")
    if unicast and not target_ip:
        raise ValueError("target IP required for unicast mode")

    if debug:
        print("[sadp] cmd=%s mac=%s ip=%s xml=%s" % (cmd_name, target_mac, target_ip, redact_xml(xml_cmd)), flush=True)

    timeout = max(0.5, min(MAX_TIMEOUT, float(timeout or DEFAULT_TIMEOUT)))
    ifaces = (interfaces_fn or get_interfaces)()
    sock = (socket_fn or _open_sadp_socket)(PORT)
    sel = select_fn or select.select
    raw_reply = b""

    try:
        if unicast:
            sock.sendto(payload, (target_ip, PORT))
        else:
            _join_multicast(sock, ifaces)
            _send_multicast_and_broadcast(sock, payload, ifaces)

        end_time = time.monotonic() + timeout
        while True:
            remaining = end_time - time.monotonic()
            if remaining <= 0:
                break
            ready, _, _ = sel([sock], [], [], min(remaining, 0.1))
            if not ready:
                continue
            try:
                data, _addr = sock.recvfrom(MAX_PACKET_SIZE)
            except OSError:
                continue
            if unicast or _response_matches(data, target_mac_norm, target_ip):
                raw_reply = data
                break
    finally:
        sock.close()

    ok, code, msg = parse_command_response(raw_reply, operation=cmd_name, expected_mac=target_mac)
    return {
        "ok": ok,
        "code": code,
        "message": msg,
        "command": cmd_name,
        "mac": target_mac,
        "ip": target_ip,
    }
