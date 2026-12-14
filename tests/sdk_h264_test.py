import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import sdk_live
import tsrtp


def test_h264_passthrough_is_opt_in():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    code = "import sdk_live; print(int(sdk_live.H264_PASSTHROUGH))"
    for configured, expected in ((None, "0"), ("1", "1")):
        env = os.environ.copy()
        if configured is None:
            env.pop("SDK_H264_PASSTHROUGH", None)
        else:
            env["SDK_H264_PASSTHROUGH"] = configured
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        assert result.stdout.strip() == expected, result.stdout


def test_sdk_uses_transcode_by_default_and_native_when_opted_in():
    assert sdk_live.output_codec("h264", passthrough=False) == "h265"
    assert sdk_live.output_codec("h264", passthrough=True) == "h264"
    assert sdk_live.output_codec("h265", passthrough=False) == "h265"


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
