import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import sdk_live
import tsrtp


def test_passthrough_is_opt_in_and_read_at_call_time():
    import tempfile, conf, serversettings
    os.environ.pop("SDK_H264_PASSTHROUGH", None)
    old = conf.load, conf.save
    store = {}
    conf.load = lambda n, d=None: store.get(n, d)
    conf.save = lambda n, o: store.__setitem__(n, o)
    try:
        assert sdk_live.passthrough_enabled() is False
        assert sdk_live.native_h264({"id": 1}) is False      # bez sondy ffprobe, gdy wylaczone
        serversettings.set_config({"sdk_h264_passthrough": True})
        assert sdk_live.passthrough_enabled() is True       # zmiana z panelu bez restartu
        sdk_live.source_codec = lambda cam, sub=True: (_ for _ in ()).throw(RuntimeError("probe"))
        assert sdk_live.native_h264({"id": 1}) is False      # blad sondy -> transkodowanie
    finally:
        conf.load, conf.save = old


def test_split_nals_three_and_four_byte_start_codes():
    b = b"\x00\x00\x00\x01\x40\x01AA" + b"\x00\x00\x01\x42\x01BB" + b"\x00\x00\x00\x01\x26\x01CC"
    assert tsrtp.split_nals(b) == [b"\x40\x01AA", b"\x42\x01BB", b"\x26\x01CC"]


def test_h264_rtp_fragmentation_has_fu_a_indicator():
    p = tsrtp.Pkt(96, 0x11223344)
    nal = bytes([0x65]) + (b"x" * (tsrtp.MTU * 2))
    packets = tsrtp.packetize_nal(p, nal, 1234, True, "h264")
    assert len(packets) > 1
    assert (packets[0][12] & 0x1F) == 28
    assert packets[0][13] & 0x80
    assert packets[-1][13] & 0x40


def test_sdk_h264_packer_emits_fu_a():
    pk = sdk_live.Packer("h264")
    nal = bytes([0x65]) + (b"x" * (sdk_live.MAXPKT * 2))
    packets = pk.nal(nal, 1234, True)
    assert len(packets) > 1
    assert (packets[0][16] & 0x1F) == 28
    assert packets[0][17] & 0x80


def test_sdk_video_codec_field_preserves_capture_endianness():
    assert sdk_live.sdk_video_codec_field("h265") == bytes.fromhex("0500")
    assert sdk_live.sdk_video_codec_field("h264") == bytes.fromhex("0100")


if __name__ == "__main__":
    tests = [(name, value) for name, value in globals().items()
             if name.startswith("test_") and callable(value)]
    for name, test in tests:
        test()
    print("Passed %d SDK H.264 tests" % len(tests))
