"""Testy nagrywania dzwieku: mapowanie strumieni (-map 0:v -map 0:a?), ustawienie per kamera
(domyslnie wylaczone), restart ffmpeg po zmianie ustawienia i eksport MP4 z audio (AAC).
Uruchomienie: python3 tests/recorder_audio_test.py"""
import os, sys, tempfile, unittest
from unittest.mock import Mock, patch

D = tempfile.mkdtemp()
os.environ.update(REC_DIR=D, NVR_DB=D + "/nvr.db", DATA_DIR=D, DISKS_DIR=D + "/disks")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import recorder, storage, poc_api, playback

CAM = {"id": 1, "ip": "192.0.2.10", "port": 554, "user": "u", "password": "p", "name": "t"}


def cam_cfg_save(cid, **kw):
    """cam_save z zapisem do tymczasowego storage.json (REC_DIR wskazuje na katalog testowy)."""
    return storage.cam_save(cid, **kw)


class StreamMappingTest(unittest.TestCase):
    """start_ff: video zawsze, audio tylko gdy wlaczone; zadne strumienie danych (-map 0 zakazane)."""

    def run_start_ff(self, audio):
        proc = Mock()
        with patch.object(recorder.camsrc, "input_args", return_value=["-rtsp_transport", "tcp", "-i", "rtsp://x"]), \
             patch.object(recorder.subprocess, "Popen", return_value=proc) as popen:
            recorder.start_ff(CAM, D, 300, 1, audio)
        return popen.call_args.args[0]

    def test_video_always_mapped(self):
        for audio in (False, True):
            with self.subTest(audio=audio):
                cmd = self.run_start_ff(audio)
                self.assertEqual(cmd[cmd.index("-map") + 1], "0:v")

    def test_audio_optional_only_when_enabled(self):
        self.assertIn("0:a?", self.run_start_ff(True))
        self.assertNotIn("0:a?", self.run_start_ff(False))

    def test_never_maps_all_streams(self):
        """-map 0 laczylby rowniez strumienie danych, ktorych Matroska nie przyjmuje."""
        for audio in (False, True):
            with self.subTest(audio=audio):
                cmd = self.run_start_ff(audio)
                maps = [cmd[i + 1] for i, a in enumerate(cmd) if a == "-map"]
                self.assertNotIn("0", maps)


class CamAudioSettingTest(unittest.TestCase):
    """Ustawienie audio per kamera: domyslnie False, zapis i odczyt przez storage.json."""

    def test_default_off(self):
        self.assertIs(storage.cam_cfg(99)["audio"], False)

    def test_save_and_read(self):
        cam_cfg_save(7, audio=True)
        self.assertIs(storage.cam_cfg(7)["audio"], True)
        cam_cfg_save(7, audio=False)
        self.assertIs(storage.cam_cfg(7)["audio"], False)

    def test_api_put_accepts_audio(self):
        storage.api_put({"cam": 8, "audio": True})
        self.assertIs(storage.cam_cfg(8)["audio"], True)
        storage.api_put({"cam": 8, "audio": False})
        self.assertIs(storage.cam_cfg(8)["audio"], False)

    def test_other_fields_untouched(self):
        cam_cfg_save(9, disk="hdd1", keep_days=3, cont_hours=1, audio=True)
        cfg = storage.cam_cfg(9)
        self.assertEqual((cfg["disk"], cfg["keep_days"], cfg["cont_hours"], cfg["audio"]), ("hdd1", 3.0, 1.0, True))


class ScheduleAudioTest(unittest.TestCase):
    def test_schedule_audio_defaults_on_and_reads_track_setting(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertTrue(storage.schedule_audio(1, root=root))
            body = '<Track><id>101</id><SaveAudio>false</SaveAudio></Track>'
            status, _ = storage.tracks_handle("PUT", "/ISAPI/ContentMgmt/record/tracks",
                                              body, root)
            self.assertEqual(status, 200)
            self.assertFalse(storage.schedule_audio(1, root=root))

    def test_recording_requires_camera_and_schedule_opt_ins(self):
        for camera_audio in (False, True):
            for schedule_audio in (False, True):
                with self.subTest(camera_audio=camera_audio, schedule_audio=schedule_audio), \
                     patch.object(recorder.storage, "cam_cfg", return_value={"audio": camera_audio}), \
                     patch.object(recorder.storage, "schedule_audio", return_value=schedule_audio):
                    self.assertEqual(recorder.record_audio_enabled(1, D, 1),
                                     camera_audio and schedule_audio)


class ExportMp4AudioTest(unittest.TestCase):
    """Eksport MP4: wideo kopiowane, audio (zwykle G.711) re-enkodowane do AAC."""

    def run_export(self):
        rows = [("/rec/s1.mkv", 100, 110, 1)]
        done = Mock(returncode=0, stderr=b"")
        with patch.object(playback, "_rows", return_value=rows), \
             patch.object(poc_api.subprocess, "run", return_value=done) as run, \
             patch("os.path.getsize", return_value=5000):
            poc_api.export_mp4(1, 100, 110)
        cmd = run.call_args.args[0]
        maps = [cmd[i + 1] for i, a in enumerate(cmd) if a == "-map"]
        return cmd, maps

    def test_audio_mapped_and_aac(self):
        cmd, maps = self.run_export()
        self.assertIn("0:v:0", maps)
        self.assertIn("0:a?", maps)
        self.assertEqual(cmd[cmd.index("-c:a") + 1], "aac")
        self.assertEqual(cmd[cmd.index("-c:v") + 1], "copy")


if __name__ == "__main__":
    unittest.main(verbosity=2)