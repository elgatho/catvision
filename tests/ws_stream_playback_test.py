import json
import os
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import playback
import ws_stream


class StreamPlaybackTest(unittest.TestCase):
    def run_playback(self, codec, speed=1.0, transcode=False, probe_returncode=0,
                     probe_error=None, aud=False, audio_present=True):
        extra = (bytes([1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 120]).hex()
                 if codec == "hevc" else "0142c01f")
        probe_data = {"streams": [{
            "codec_name": codec,
            "extradata": "00000000: " + extra,
        }]}
        video_probe = Mock(returncode=probe_returncode, stdout=json.dumps(probe_data), stderr="probe error")
        audio_data = {"streams": [{"index": 1}]} if audio_present else {"streams": []}
        audio_probe = Mock(returncode=0, stdout=json.dumps(audio_data), stderr="")
        def run_probe(command, **kwargs):
            if "-select_streams" in command and command[command.index("-select_streams") + 1] == "a:0":
                return audio_probe
            return video_probe
        process = Mock()
        process.stdout.read1.return_value = b""
        with patch.object(playback, "parse_ts", return_value=100), \
             patch.object(playback, "_rows", return_value=[("/recording/segment.mkv", 100, 110, 1)]), \
             patch.object(ws_stream.subprocess, "run", side_effect=run_probe) as ffprobe, \
             patch.object(ws_stream.subprocess, "Popen", return_value=process) as popen, \
             patch.object(ws_stream, "ws_send") as send, \
             patch.object(ws_stream.threading, "Thread"):
            if probe_error:
                ffprobe.side_effect = probe_error
            ws_stream.stream_playback(object(), 201, "start", speed, transcode, aud)
        return popen.call_args.args[0], send.call_args_list[0].args[1].decode(), ffprobe.call_count

    def test_native_h264_and_hevc_playback_copy_video(self):
        for codec, expected in (("h264", "avc1.42C01F"), ("hevc", "hvc1.1.0.L120")):
            with self.subTest(codec=codec):
                command, codec_header, probe_calls = self.run_playback(codec)
                self.assertEqual(codec_header, expected)
                self.assertEqual(command[command.index("-c:v") + 1], "copy")
                self.assertIn("hvc1" if codec == "hevc" else "avc1", command)
                self.assertNotIn("-vf", command)
                self.assertEqual(probe_calls, 1)

    def test_faster_playback_keeps_h264_transcode(self):
        command, codec_header, probe_calls = self.run_playback("hevc", speed=2.0)
        self.assertEqual(codec_header, "avc1.42C028")
        self.assertEqual(command[command.index("-c:v") + 1], "libx264")
        self.assertIn("-vf", command)
        self.assertEqual(probe_calls, 0)

    def test_transcode_request_keeps_h264_output(self):
        command, codec_header, probe_calls = self.run_playback("h264", transcode=True)
        self.assertEqual(codec_header, "avc1.42C028")
        self.assertEqual(command[command.index("-c:v") + 1], "libx264")
        self.assertEqual(probe_calls, 0)

    def test_failed_probe_falls_back_to_transcoding(self):
        command, codec_header, _ = self.run_playback("hevc", probe_returncode=1)
        self.assertEqual(codec_header, "avc1.42C028")
        self.assertEqual(command[command.index("-c:v") + 1], "libx264")

    def test_probe_timeout_falls_back_to_transcoding(self):
        error = subprocess.TimeoutExpired("ffprobe", 25)
        command, codec_header, _ = self.run_playback("h264", probe_error=error)
        self.assertEqual(codec_header, "avc1.42C028")
        self.assertEqual(command[command.index("-c:v") + 1], "libx264")

    def test_playback_query_passes_transcode_flag(self):
        for query, transcode in (("", False), ("&transcode=1", True)):
            with self.subTest(transcode=transcode):
                sock = object()
                with patch.object(ws_stream, "stream_playback") as stream:
                    ws_stream.stream_fmp4(
                        sock,
                        "/201?fmp4=1&start=2026-01-01T00:00:00&speed=1" + query,
                    )
                stream.assert_called_once_with(sock, 201, "2026-01-01T00:00:00", 1.0, transcode, False)

    def test_playback_query_passes_audio_flag(self):
        for query, aud in (("", False), ("&audio=1", True)):
            with self.subTest(aud=aud):
                sock = object()
                with patch.object(ws_stream, "stream_playback") as stream:
                    ws_stream.stream_fmp4(
                        sock,
                        "/201?fmp4=1&start=2026-01-01T00:00:00&speed=1" + query,
                    )
                stream.assert_called_once_with(sock, 201, "2026-01-01T00:00:00", 1.0, False, aud)

    def test_audio_disabled_strips_audio(self):
        command, codec_header, _ = self.run_playback("h264", aud=False)
        self.assertIn("-an", command)
        self.assertNotIn("mp4a", codec_header)

    def test_audio_enabled_maps_and_encodes_aac(self):
        for native in (True, False):
            with self.subTest(native=native):
                command, codec_header, _ = self.run_playback("h264", transcode=not native, aud=True)
                maps = [command[i + 1] for i, a in enumerate(command) if a == "-map"]
                self.assertIn("0:a:0?", maps)
                self.assertEqual(command[command.index("-c:a") + 1], "aac")
                self.assertEqual(codec_header, "avc1.42C01F,mp4a.40.2" if native else "avc1.42C028,mp4a.40.2")

    def test_audio_codec_is_omitted_when_segment_has_no_audio(self):
        command, codec_header, _ = self.run_playback("h264", aud=True, audio_present=False)
        self.assertNotIn("mp4a", codec_header)
        self.assertIn("-an", command)
        self.assertNotIn("0:a:0?", command)

    def test_transcoded_audio_uses_atempo_for_playback_speed(self):
        command, codec_header, _ = self.run_playback("h264", speed=4.0, transcode=True, aud=True)
        audio_filter = command[command.index("-af") + 1]
        self.assertEqual(audio_filter, "aresample=async=1:first_pts=0,atempo=2,atempo=2")
        self.assertEqual(codec_header, "avc1.42C028,mp4a.40.2")


if __name__ == "__main__":
    unittest.main()
