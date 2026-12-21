"""Unit tests for sadp.py (no network access, RFC 5737 addresses only)."""
import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import sadp


SAMPLE_PROBE_MATCH = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<ProbeMatch>'
    '<Uuid>11111111-2222-3333-4444-555555555555</Uuid>'
    '<Types>inquiry</Types>'
    '<DeviceType>131073</DeviceType>'
    '<DeviceDescription>DS-2CD2143G2-I</DeviceDescription>'
    '<DeviceSN>DS-2CD2143G2-I20250101AAWR000000001</DeviceSN>'
    '<CommandPort>8000</CommandPort>'
    '<HttpPort>80</HttpPort>'
    '<MAC>aa-bb-cc-dd-ee-01</MAC>'
    '<IPv4Address>192.0.2.50</IPv4Address>'
    '<IPv4SubnetMask>255.255.255.0</IPv4SubnetMask>'
    '<IPv4Gateway>192.0.2.1</IPv4Gateway>'
    '<DHCP>false</DHCP>'
    '<SoftwareVersion>V5.7.15build 240101</SoftwareVersion>'
    '<DSPVersion>V7.3 build 231201</DSPVersion>'
    '<Activated>true</Activated>'
    '<AnalogChannelNum>0</AnalogChannelNum>'
    '<DigitalChannelNum>1</DigitalChannelNum>'
    '</ProbeMatch>'
).encode("utf-8")


class FakeSocket:
    def __init__(self, responses=None):
        self.responses = list(responses or [])
        self.sent = []
        self.sockopts = []
        self.closed = False

    def setsockopt(self, level, opt, val):
        self.sockopts.append((level, opt, val))

    def sendto(self, data, addr):
        self.sent.append((data, addr))
        return len(data)

    def recvfrom(self, _bufsize):
        if not self.responses:
            raise OSError("empty")
        return self.responses.pop(0)

    def close(self):
        self.closed = True


class TestSadp(unittest.TestCase):
    def test_mac_helpers(self):
        self.assertEqual(sadp.normalize_mac("AA:BB:CC:DD:EE:01"), "aabbccddee01")
        self.assertEqual(sadp.normalize_mac("aa-bb-cc-dd-ee-01"), "aabbccddee01")
        self.assertEqual(sadp.normalize_mac("invalid"), "")
        self.assertEqual(sadp.format_mac("aa-bb-cc-dd-ee-01"), "AA:BB:CC:DD:EE:01")
        self.assertEqual(sadp.format_mac("aa:bb:cc:dd:ee:01", sep="-"), "AA-BB-CC-DD-EE-01")
        self.assertEqual(sadp.format_mac("bad"), "")

    def test_redact_xml(self):
        xml = "<Probe><MAC>AA-BB-CC-DD-EE-01</MAC><Password>s3cr3t!</Password><Code>1234</Code><SecurityCode>xyz</SecurityCode></Probe>"
        out = sadp.redact_xml(xml)
        self.assertNotIn("s3cr3t!", out)
        self.assertNotIn("1234", out)
        self.assertNotIn("xyz", out)
        self.assertIn("<Password>***</Password>", out)
        self.assertIn("<Code>***</Code>", out)
        self.assertIn("<SecurityCode>***</SecurityCode>", out)
        self.assertIn("<MAC>AA-BB-CC-DD-EE-01</MAC>", out)

    def test_parse_response_standard_and_binary_header(self):
        dev = sadp.parse_response(SAMPLE_PROBE_MATCH, ("192.0.2.50", 37020))
        self.assertIsNotNone(dev)
        self.assertEqual(dev["ip"], "192.0.2.50")
        self.assertEqual(dev["mac"], "AA:BB:CC:DD:EE:01")
        self.assertEqual(dev["mac_key"], "aabbccddee01")
        self.assertEqual(dev["device_description"], "DS-2CD2143G2-I")
        self.assertEqual(dev["command_port"], 8000)
        self.assertEqual(dev["http_port"], 80)
        self.assertTrue(dev["activated"])
        self.assertEqual(dev["state"], "Active")
        self.assertFalse(dev["dhcp"])
        self.assertEqual(dev["digital_channels"], 1)

        with_hdr = b"\x00\x01\x02\x03" + SAMPLE_PROBE_MATCH + b"\x00\x00"
        dev2 = sadp.parse_response(with_hdr, ("192.0.2.50", 37020))
        self.assertEqual(dev2["mac"], "AA:BB:CC:DD:EE:01")

    def test_parse_response_rejects_invalid(self):
        self.assertIsNone(sadp.parse_response(b"not xml at all"))
        self.assertIsNone(sadp.parse_response(b"<Probe><Types>inquiry</Types></Probe>"))
        self.assertIsNone(sadp.parse_response(b"<ProbeMatch><IPv4Address>192.0.2.9</IPv4Address></ProbeMatch>"))

    def test_validate_network_settings(self):
        self.assertIsNone(sadp.validate_network_settings("192.0.2.10", "255.255.255.0", "192.0.2.1", 8000, dhcp=False))
        self.assertIsNone(sadp.validate_network_settings("", "", "", 8000, dhcp=True))
        self.assertIsNotNone(sadp.validate_network_settings("192.0.2.10", "255.255.255.0", "192.0.2.1", 0))
        self.assertIsNotNone(sadp.validate_network_settings("127.0.0.1", "255.0.0.0", "", 8000))
        self.assertIsNotNone(sadp.validate_network_settings("224.0.0.1", "255.255.255.0", "", 8000))
        self.assertIsNotNone(sadp.validate_network_settings("192.0.2.0", "255.255.255.0", "", 8000))
        self.assertIsNotNone(sadp.validate_network_settings("192.0.2.255", "255.255.255.0", "", 8000))
        self.assertIsNotNone(sadp.validate_network_settings("192.0.2.10", "255.0.255.0", "", 8000))
        self.assertIsNotNone(sadp.validate_network_settings("192.0.2.10", "255.255.255.0", "198.51.100.1", 8000))
        self.assertIsNotNone(sadp.validate_network_settings("192.0.2.10", "255.255.255.0", "192.0.2.10", 8000))

    def test_build_command_xml_and_escaping(self):
        xml = sadp.build_command_xml("activate", {"mac": "aa:bb:cc:dd:ee:01", "password": "p<a>ss&word"})
        self.assertIn("<MAC>AA-BB-CC-DD-EE-01</MAC>", xml)
        self.assertIn("<Password>p&lt;a&gt;ss&amp;word</Password>", xml)
        self.assertIn("<Types>activate</Types>", xml)

        upd = sadp.build_command_xml("update", {
            "mac": "aa:bb:cc:dd:ee:01",
            "password": "secret",
            "new_ip": "192.0.2.20",
            "new_mask": "255.255.255.0",
            "new_gateway": "192.0.2.1",
            "new_port": 8000,
            "dhcp": False,
        })
        self.assertIn("<IPv4Address>192.0.2.20</IPv4Address>", upd)
        self.assertIn("<DHCP>false</DHCP>", upd)

        with self.assertRaises(ValueError):
            sadp.build_command_xml("unknown_cmd", {})
        with self.assertRaises(ValueError):
            sadp.build_command_xml("activate", {"mac": "aa:bb:cc:dd:ee:01"})
        with self.assertRaises(ValueError):
            sadp.build_command_xml("update", {"mac": "aa:bb:cc:dd:ee:01", "password": "x", "new_ip": "bad-ip"})

    def test_parse_command_response_fail_closed(self):
        ok_xml = '<ProbeMatch><Types>update</Types><MAC>AA-BB-CC-DD-EE-01</MAC><Result>success</Result></ProbeMatch>'
        self.assertEqual(sadp.parse_command_response(ok_xml, "update", "aa:bb:cc:dd:ee:01")[:2], (True, "command_confirmed"))

        pw_xml = '<ProbeMatch><Types>update</Types><MAC>AA-BB-CC-DD-EE-01</MAC><Result>pwerror</Result></ProbeMatch>'
        self.assertEqual(sadp.parse_command_response(pw_xml, "update", "aa:bb:cc:dd:ee:01")[:2], (False, "command_password_error"))

        bad_mac = '<ProbeMatch><Types>update</Types><MAC>11-22-33-44-55-66</MAC><Result>0</Result></ProbeMatch>'
        self.assertEqual(sadp.parse_command_response(bad_mac, "update", "aa:bb:cc:dd:ee:01")[:2], (False, "command_unconfirmed"))

        rej_xml = '<ProbeMatch><Types>update</Types><MAC>AA-BB-CC-DD-EE-01</MAC><Result>5</Result></ProbeMatch>'
        self.assertEqual(sadp.parse_command_response(rej_xml, "update", "aa:bb:cc:dd:ee:01")[:2], (False, "command_rejected"))

        self.assertEqual(sadp.parse_command_response("", "update", "aa:bb:cc:dd:ee:01")[:2], (False, "command_no_response"))
        self.assertEqual(sadp.parse_command_response("OK password=leak", "update", "aa:bb:cc:dd:ee:01")[:2], (False, "command_unconfirmed"))

    def test_discover_mocked_dedup(self):
        sock = FakeSocket([
            (SAMPLE_PROBE_MATCH, ("192.0.2.50", 37020)),
            (SAMPLE_PROBE_MATCH, ("192.0.2.50", 37020)),
        ])
        calls = []

        def fake_select(r, w, x, t):
            calls.append(t)
            return (r, [], []) if sock.responses else ([], [], [])

        seen = []
        devs = sadp.discover(
            timeout=0.3,
            on_device=seen.append,
            interfaces_fn=lambda: [{"ip": "192.0.2.10", "broadcast": "192.0.2.255"}],
            socket_fn=lambda _p: sock,
            select_fn=fake_select,
        )
        self.assertTrue(sock.closed)
        self.assertEqual(len(devs), 1)
        self.assertEqual(len(seen), 1)
        self.assertEqual(devs[0]["mac"], "AA:BB:CC:DD:EE:01")
        # Both inquiry and inquiry_v32 sent via multicast and broadcast
        self.assertTrue(any(addr == (sadp.MULTICAST_ADDR, sadp.PORT) for _, addr in sock.sent))
        self.assertTrue(any(addr == ("255.255.255.255", sadp.PORT) for _, addr in sock.sent))
        self.assertTrue(any(addr == ("192.0.2.255", sadp.PORT) for _, addr in sock.sent))

    def test_discover_stop_event(self):
        ev = threading.Event()
        ev.set()
        self.assertEqual(sadp.discover(timeout=1.0, stop_event=ev), [])

    def test_send_command_mocked(self):
        wrong_dev = b'<ProbeMatch><Types>reboot</Types><MAC>00-11-22-33-44-55</MAC><Result>0</Result></ProbeMatch>'
        right_dev = b'<ProbeMatch><Types>reboot</Types><MAC>AA-BB-CC-DD-EE-01</MAC><Result>success</Result></ProbeMatch>'
        sock = FakeSocket([(wrong_dev, ("192.0.2.99", 37020)), (right_dev, ("192.0.2.50", 37020))])

        res = sadp.send_command(
            "reboot",
            {"mac": "aa:bb:cc:dd:ee:01", "password": "secret", "target_ip": "192.0.2.50"},
            timeout=0.5,
            interfaces_fn=lambda: [{"ip": "192.0.2.10", "broadcast": "192.0.2.255"}],
            socket_fn=lambda _p: sock,
            select_fn=lambda r, w, x, t: (r, [], []) if sock.responses else ([], [], []),
        )
        self.assertTrue(sock.closed)
        self.assertTrue(res["ok"])
        self.assertEqual(res["code"], "command_confirmed")
        self.assertEqual(res["mac"], "AA:BB:CC:DD:EE:01")
        self.assertNotIn("secret", str(res))


if __name__ == "__main__":
    unittest.main()
