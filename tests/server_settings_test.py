"""Test ustawien serwera: domyslnie z env, zapis w server.json ma pierwszenstwo. Uruchomienie: python3 tests/server_settings_test.py"""
import os, sys, tempfile
D = tempfile.mkdtemp()
os.environ.update(REC_DIR=D, NVR_DB=D + "/nvr.db", DATA_DIR=D)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import serversettings
assert serversettings.browser_native_passthrough() is False
os.environ["BROWSER_NATIVE_PASSTHROUGH"] = "1"
assert serversettings.browser_native_passthrough() is True        # env = wartosc domyslna
serversettings.set_config({"browser_native_passthrough": False})
assert serversettings.browser_native_passthrough() is False       # zapis z panelu wygrywa
assert serversettings.set_config({"x": 1, "browser_native_passthrough": True}) == {"browser_native_passthrough": True, "sdk_h264_passthrough": False}
assert serversettings.sdk_h264_passthrough() is False             # eksperymentalne: domyslnie wylaczone
serversettings.set_config({"sdk_h264_passthrough": True})
assert serversettings.sdk_h264_passthrough() is True
print("ok server settings")
