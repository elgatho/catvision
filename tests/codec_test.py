import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tsrtp
import sdk_live
import ws_stream


def test_split_nals_supports_3_and_4_byte_start_codes():
    b = b"\x00\x00\x01\x67sps\x00\x00\x00\x01\x68pps\x00\x00\x01\x65idr"
    nals = tsrtp.split_nals(b)
    assert nals == [b"\x67sps", b"\x68pps", b"\x65idr"], nals


def test_h264_rtp_fragmentation_has_fu_a_indicator():
    p = tsrtp.Pkt(96, 0x11223344)
    nal = bytes([0x65]) + (b"x" * (tsrtp.MTU * 2))
    packets = tsrtp.packetize_nal(p, nal, 1234, True, "h264")
    assert len(packets) > 1
    payload = packets[0][12:]
    assert (payload[0] & 0x1F) == 28
    assert payload[1] & 0x80
    payload = packets[-1][12:]
    assert payload[1] & 0x40


def test_sdk_h264_packer_emits_fu_a():
    pk = sdk_live.Packer("h264")
    nal = bytes([0x65]) + (b"x" * (sdk_live.MAXPKT * 2))
    packets = pk.nal(nal, 1234, True)
    assert len(packets) > 1
    payload = packets[0][4 + 12:]
    assert (payload[0] & 0x1F) == 28
    assert payload[1] & 0x80


def test_h264_codec_string_comes_from_sps():
    probe = '{"streams":[{"codec_name":"h264","extradata":"\\n00000000: 0000 0001 674d 0029 9a67  ....gM.).\\n"}]}'
    assert ws_stream._codec_from_probe(probe) == "avc1.4D0029"


def test_h264_codec_string_accepts_avcc_extradata():
    probe = '{"streams":[{"codec_name":"h264","extradata":"\\n00000000: 014d 0029 ffe1  ....\\n"}]}'
    assert ws_stream._codec_from_probe(probe) == "avc1.4D0029"


def test_hevc_codec_string_comes_from_sps():
    probe = '{"streams":[{"codec_name":"hevc","extradata":"\\n00000000: 00000001 42010101 60000000 00000000 000099  ....\\n"}]}'
    assert ws_stream._codec_from_probe(probe) == "hvc1.1.6.L153"


def test_sdk_video_codec_field_preserves_capture_endianness():
    assert sdk_live.sdk_video_codec_field("h265") == bytes.fromhex("0500")
    assert sdk_live.sdk_video_codec_field("h264") == bytes.fromhex("0100")


if __name__ == "__main__":
    tests = [(name, value) for name, value in globals().items()
             if name.startswith("test_") and callable(value)]
    for name, test in tests:
        test()
    print("Passed %d codec tests" % len(tests))
