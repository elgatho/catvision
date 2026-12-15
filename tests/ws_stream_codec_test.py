import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from codecstr import codec_from_probe as _codec_from_probe


class CodecFromProbeTest(unittest.TestCase):
    def test_h264_avcc_extradata(self):
        data = {"streams": [{
            "codec_name": "h264",
            "extradata": "00000000: 0142 c01f",
        }]}
        self.assertEqual(_codec_from_probe(json.dumps(data)), "avc1.42C01F")

    def test_hevc_configuration_record(self):
        extradata = bytes([1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 120])
        data = {"streams": [{
            "codec_name": "hevc",
            "extradata": "00000000: " + extradata.hex(),
        }]}
        self.assertEqual(_codec_from_probe(json.dumps(data)), "hvc1.1.0.L120")

    def test_missing_video_stream_data_raises(self):
        with self.assertRaises(RuntimeError):
            _codec_from_probe(json.dumps({"streams": []}))

    def test_unsupported_codec_raises(self):
        data = {"streams": [{"codec_name": "mjpeg", "extradata": ""}]}
        with self.assertRaises(RuntimeError):
            _codec_from_probe(json.dumps(data))


if __name__ == "__main__":
    unittest.main()
