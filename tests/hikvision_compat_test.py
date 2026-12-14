import os
import sys
import tempfile
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cams, isapi_common


def test_video_input_list_exposes_active_cameras_as_channels():
    old_db = cams.DB
    with tempfile.TemporaryDirectory() as temp_dir:
        cams.DB = os.path.join(temp_dir, "nvr.db")
        try:
            cams.add_cam("Front", cid=1)
            cams.add_cam("Disabled", cid=3)
            cams.set_enabled(3, False)
            cams.add_cam("Garage", cid=4)

            root = ET.fromstring(
                isapi_common.STATIC["/ISAPI/System/Video/inputs/channels"]()
            )
            actual = []
            for channel in root:
                values = {
                    child.tag.rsplit("}", 1)[-1]: child.text
                    for child in channel
                }
                actual.append((int(values["id"]), values["name"], values["enabled"]))

            assert actual == [(1, "Front", "true"), (2, "Garage", "true")]
        finally:
            cams.DB = old_db


if __name__ == "__main__":
    tests = [(name, value) for name, value in globals().items()
             if name.startswith("test_") and callable(value)]
    for name, test in tests:
        test()
    print("Passed %d Hikvision compatibility tests" % len(tests))
