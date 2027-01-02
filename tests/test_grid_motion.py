"""Unit tests for grid-format motion detection support.
Tests grid_set/grid_cells parsing of 90-char (15 rows, older models) and
108-char (18 rows) gridMap strings, and mask_file PGM generation.
Setup-agnostic: uses temp DB and synthetic camera ids, no reliance on
specific camera configurations or running cameras."""
import os, sys, tempfile, re, time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db as _dbm
import cams, motion, events, playback


def _grid_108():
    """108 hex chars = 18 rows x 6 hex (22 bits per row). Partial grid: only first cell active."""
    return "800000" + "0" * (108 - 6)


def _grid_90():
    """90 hex chars = 15 rows x 6 hex (22 bits per row). Partial grid: only first cell active."""
    return "800000" + "0" * (90 - 6)


def _grid_all_f_108():
    """All-active 108-char grid (18 rows, all cells on)."""
    return "f" * 108


def _grid_all_f_90():
    """All-active 90-char grid (15 rows, all cells on)."""
    return "f" * 90


def test_grid_set_accepts_108_char_grid():
    old_db = cams.DB
    with tempfile.TemporaryDirectory() as temp_dir:
        cams.DB = os.path.join(temp_dir, "nvr.db")
        try:
            cams.grid_set(1, _grid_108())
            saved = cams.grid_get(1)
            assert saved == _grid_108(), f"expected 108 chars, got {len(saved) if saved else 0}"
        finally:
            cams.DB = old_db


def test_grid_set_accepts_90_char_grid():
    old_db = cams.DB
    with tempfile.TemporaryDirectory() as temp_dir:
        cams.DB = os.path.join(temp_dir, "nvr.db")
        try:
            cams.grid_set(2, _grid_90())
            saved = cams.grid_get(2)
            assert saved == _grid_90(), f"expected 90 chars, got {len(saved) if saved else 0}"
        finally:
            cams.DB = old_db


def test_grid_set_rejects_invalid_lengths():
    old_db = cams.DB
    with tempfile.TemporaryDirectory() as temp_dir:
        cams.DB = os.path.join(temp_dir, "nvr.db")
        try:
            for bad in ("", "f" * 89, "f" * 91, "f" * 107, "f" * 109, "g" * 108):
                cams.grid_set(3, bad)
            assert cams.grid_get(3) is None, "invalid grid should be deleted, not stored"
        finally:
            cams.DB = old_db


def test_grid_cells_108_char_parses_18_rows():
    cells = cams.grid_cells(_grid_all_f_108())
    assert len(cells) == 18, f"expected 18 rows, got {len(cells)}"
    assert all(len(row) == 22 for row in cells), "each row should have 22 cells"
    assert all(all(v == 1 for v in row) for row in cells), "all cells should be active for all-f grid"


def test_grid_cells_90_char_parses_15_rows():
    cells = cams.grid_cells(_grid_all_f_90())
    assert len(cells) == 15, f"expected 15 rows, got {len(cells)}"
    assert all(len(row) == 22 for row in cells), "each row should have 22 cells"
    assert all(all(v == 1 for v in row) for row in cells), "all cells should be active for all-f grid"


def test_grid_cells_mixed_bits():
    # row 0: first bit set only -> 0x800000 (bit 21 of 22)
    grid = "800000" + "0" * (108 - 6)
    cells = cams.grid_cells(grid)
    assert len(cells) == 18
    assert cells[0][0] == 1
    assert all(v == 0 for v in cells[0][1:])
    assert all(all(v == 0 for v in row) for row in cells[1:])


def test_mask_file_108_char_writes_22x18_pgm():
    old_db = cams.DB
    with tempfile.TemporaryDirectory() as temp_dir:
        cams.DB = os.path.join(temp_dir, "nvr.db")
        try:
            cams.grid_set(1, _grid_108())
            mask_path, share = motion.mask_file(temp_dir, 1)
            assert mask_path is not None, "expected a mask path for partial grid"
            pgm = open(mask_path, "rb").read()
            header = pgm.split(b"\n", 3)[:3]
            assert header == [b"P5", b"22 18", b"255"], f"unexpected PGM header: {header}"
            assert 0.0 < share <= 1.0
        finally:
            cams.DB = old_db


def test_mask_file_90_char_writes_22x15_pgm():
    old_db = cams.DB
    with tempfile.TemporaryDirectory() as temp_dir:
        cams.DB = os.path.join(temp_dir, "nvr.db")
        try:
            cams.grid_set(2, _grid_90())
            mask_path, share = motion.mask_file(temp_dir, 2)
            assert mask_path is not None, "expected a mask path for partial grid"
            pgm = open(mask_path, "rb").read()
            header = pgm.split(b"\n", 3)[:3]
            assert header == [b"P5", b"22 15", b"255"], f"unexpected PGM header: {header}"
            assert 0.0 < share <= 1.0
        finally:
            cams.DB = old_db


def test_mask_file_full_grid_returns_none():
    """A fully-active grid (all cells on) returns no mask file."""
    old_db = cams.DB
    with tempfile.TemporaryDirectory() as temp_dir:
        cams.DB = os.path.join(temp_dir, "nvr.db")
        try:
            cams.grid_set(1, _grid_all_f_108())
            mask_path, share = motion.mask_file(temp_dir, 1)
            assert mask_path is None, "full grid should return None mask"
            assert share == 1.0
        finally:
            cams.DB = old_db


def test_mask_file_no_grid_returns_none():
    """A camera with no grid stored returns no mask file."""
    old_db = cams.DB
    with tempfile.TemporaryDirectory() as temp_dir:
        cams.DB = os.path.join(temp_dir, "nvr.db")
        try:
            mask_path, share = motion.mask_file(temp_dir, 99)
            assert mask_path is None, "no grid should return None mask"
            assert share == 1.0
        finally:
            cams.DB = old_db


# ---------- Motion detection target type tagging tests ----------

def test_cam_ev_record_stores_target_type():
    """cam_ev_record stores target_type in events.db."""
    old_rec_dir = playback.REC_DIR
    old_cams_db = cams.DB
    with tempfile.TemporaryDirectory() as temp_dir:
        playback.REC_DIR = temp_dir
        cams.DB = os.path.join(temp_dir, "nvr.db")
        try:
            events._EV_OPEN.clear(); events._EV_META.clear()
            events.cam_ev_record(1, "vmd", "active", target_type="vehicle")
            c = events._evdb()
            r = c.execute("SELECT target_type FROM ev WHERE cam=1 AND type='vmd'").fetchone()
            c.close()
            assert r is not None, "event should be stored"
            assert r[0] == "vehicle", f"expected target_type='vehicle', got {r[0]}"
        finally:
            playback.REC_DIR = old_rec_dir
            cams.DB = old_cams_db


def test_cam_ev_record_defaults_to_basic():
    """cam_ev_record defaults target_type to 'basic' when not provided."""
    old_rec_dir = playback.REC_DIR
    old_cams_db = cams.DB
    with tempfile.TemporaryDirectory() as temp_dir:
        playback.REC_DIR = temp_dir
        cams.DB = os.path.join(temp_dir, "nvr.db")
        try:
            events._EV_OPEN.clear(); events._EV_META.clear()
            events.cam_ev_record(1, "vmd", "active")
            c = events._evdb()
            r = c.execute("SELECT target_type FROM ev WHERE cam=1 AND type='vmd'").fetchone()
            c.close()
            assert r is not None, "event should be stored"
            assert r[0] == "basic", f"expected target_type='basic', got {r[0]}"
        finally:
            playback.REC_DIR = old_rec_dir
            cams.DB = old_cams_db


def test_cam_ev_record_preserves_target_type_on_renewal():
    """An ongoing event keeps its detected target_type when a basic alert renews it."""
    old_rec_dir = playback.REC_DIR
    old_cams_db = cams.DB
    with tempfile.TemporaryDirectory() as temp_dir:
        playback.REC_DIR = temp_dir
        cams.DB = os.path.join(temp_dir, "nvr.db")
        try:
            events._EV_OPEN.clear(); events._EV_META.clear()
            # First alert with vehicle type
            events.cam_ev_record(1, "vmd", "active", target_type="vehicle")
            # Renewal without target type (basic) - should preserve vehicle
            events.cam_ev_record(1, "vmd", "active", target_type="basic")
            c = events._evdb()
            r = c.execute("SELECT target_type FROM ev WHERE cam=1 AND type='vmd'").fetchone()
            c.close()
            assert r is not None, "event should be stored"
            assert r[0] == "vehicle", f"expected target_type='vehicle' (preserved), got {r[0]}"
        finally:
            playback.REC_DIR = old_rec_dir
            cams.DB = old_cams_db


def test_cam_ev_record_updates_target_type_on_new_detection():
    """A new detection type during an ongoing event updates the stored type."""
    old_rec_dir = playback.REC_DIR
    old_cams_db = cams.DB
    with tempfile.TemporaryDirectory() as temp_dir:
        playback.REC_DIR = temp_dir
        cams.DB = os.path.join(temp_dir, "nvr.db")
        try:
            events._EV_OPEN.clear(); events._EV_META.clear()
            # First alert basic
            events.cam_ev_record(1, "vmd", "active", target_type="basic")
            # Renewal with vehicle type - should update to vehicle
            events.cam_ev_record(1, "vmd", "active", target_type="vehicle")
            c = events._evdb()
            r = c.execute("SELECT target_type FROM ev WHERE cam=1 AND type='vmd'").fetchone()
            c.close()
            assert r is not None, "event should be stored"
            assert r[0] == "vehicle", f"expected target_type='vehicle' (updated), got {r[0]}"
        finally:
            playback.REC_DIR = old_rec_dir
            cams.DB = old_cams_db


# ---------- Target type XML parsing tests ----------

def test_parse_target_type_targetTag():
    """Camera 4 (I91DM): <targetType> at top level."""
    assert events.parse_target_type("<Event><targetType>vehicle</targetType></Event>") == "vehicle"


def test_parse_target_type_detectionTarget():
    """Camera 1 (DS-2CD2386G2): <detectionTarget> inside DetectionRegionEntry."""
    xml = "<Event><DetectionRegionEntry><detectionTarget>human</detectionTarget></DetectionRegionEntry></Event>"
    assert events.parse_target_type(xml) == "human"


def test_parse_target_type_prefers_targetType():
    """When both tags are present, top-level <targetType> wins."""
    xml = "<Event><targetType>vehicle</targetType><detectionTarget>human</detectionTarget></Event>"
    assert events.parse_target_type(xml) == "vehicle"


def test_parse_target_type_missing_returns_basic():
    assert events.parse_target_type("<Event><something>else</something></Event>") == "basic"
    assert events.parse_target_type("") == "basic"


def test_parse_target_type_normalizes_case_and_whitespace():
    assert events.parse_target_type("<targetType> Vehicle </targetType>") == "vehicle"
    assert events.parse_target_type("<targetType>HUMAN</targetType>") == "human"


def test_cam_ev_record_gap_close_preserves_target_type():
    """An event closed after a gap (camera never sent 'inactive') keeps its detected
    target_type when the closing alert is basic; the new event starts as basic."""
    old_rec_dir = playback.REC_DIR
    old_cams_db = cams.DB
    with tempfile.TemporaryDirectory() as temp_dir:
        playback.REC_DIR = temp_dir
        cams.DB = os.path.join(temp_dir, "nvr.db")
        try:
            events._EV_OPEN.clear(); events._EV_META.clear(); events._EV_MUTE.clear()
            events.cam_ev_record(1, "vmd", "active", target_type="vehicle")
            old_id = events._EV_OPEN[(1, "vmd")]
            # simulate a gap longer than EV_GAP_S since the last 'active'
            events._EV_META[(1, "vmd")][2] -= events.EV_GAP_S + 100
            events.cam_ev_record(1, "vmd", "active", target_type="basic")   # closes the old event
            new_id = events._EV_OPEN[(1, "vmd")]
            c = events._evdb()
            old_tt = c.execute("SELECT target_type FROM ev WHERE id=?", (old_id,)).fetchone()[0]
            new_tt = c.execute("SELECT target_type FROM ev WHERE id=?", (new_id,)).fetchone()[0]
            c.close()
            assert old_tt == "vehicle", f"closed event should keep 'vehicle', got {old_tt!r}"
            assert new_tt == "basic", f"new event should be 'basic', got {new_tt!r}"
            assert new_id != old_id
        finally:
            playback.REC_DIR = old_rec_dir
            cams.DB = old_cams_db


# ---------- target_type exposure through the JSON API ----------

def _tagged_events_db(temp_dir):
    """events.db in temp_dir with one tagged event for cam 1 at 'now'."""
    playback.REC_DIR = temp_dir
    events._EV_OPEN.clear(); events._EV_META.clear()
    events.cam_ev_record(1, "vmd", "active", target_type="vehicle")
    events.cam_ev_record(1, "vmd", "inactive")
    return events._evdb()


def test_events_json_includes_target_type():
    import json as _json
    import poc_api
    old_rec_dir = playback.REC_DIR
    old_cams_db = cams.DB
    with tempfile.TemporaryDirectory() as temp_dir:
        cams.DB = os.path.join(temp_dir, "nvr.db")
        try:
            c = _tagged_events_db(temp_dir); c.close()
            out = _json.loads(poc_api.events_json(cam="1"))
            assert out["events"], "expected at least one event"
            assert out["events"][0]["target_type"] == "vehicle", out["events"][0]
        finally:
            playback.REC_DIR = old_rec_dir
            cams.DB = old_cams_db


def test_timeline_json_includes_target_type():
    import json as _json
    import time as _time
    import poc_api
    old_rec_dir = playback.REC_DIR
    old_cams_db = cams.DB
    with tempfile.TemporaryDirectory() as temp_dir:
        cams.DB = os.path.join(temp_dir, "nvr.db")
        try:
            c = _tagged_events_db(temp_dir); c.close()
            day = _time.strftime("%Y-%m-%d", _time.localtime())
            out = _json.loads(poc_api.timeline_json(1, day))
            assert out["ev"], "expected at least one event on the timeline"
            assert out["ev"][0][3] == "vehicle", out["ev"][0]   # 4th column = target_type
        finally:
            playback.REC_DIR = old_rec_dir
            cams.DB = old_cams_db


# ---------- Migration: pre-existing events.db without target_type column ----------

def _legacy_events_db(temp_dir):
    """events.db in temp_dir created WITHOUT target_type column (legacy schema)."""
    playback.REC_DIR = temp_dir
    events._EV_OPEN.clear(); events._EV_META.clear()
    c = _dbm.connect(os.path.join(temp_dir, "events.db"))
    c.execute("CREATE TABLE ev(id INTEGER PRIMARY KEY, cam INTEGER, type TEXT, start REAL, end REAL)")
    c.execute("INSERT INTO ev(cam,type,start,end) VALUES(1,'vmd',?,?)", (time.time(), time.time() + 10))
    c.commit()
    c.close()


def test_events_json_migrates_legacy_db():
    """events_json must not fail with 'no such column: target_type' on legacy events.db."""
    import json as _json
    import poc_api
    old_rec_dir = playback.REC_DIR
    old_cams_db = cams.DB
    with tempfile.TemporaryDirectory() as temp_dir:
        cams.DB = os.path.join(temp_dir, "nvr.db")
        try:
            _legacy_events_db(temp_dir)
            out = _json.loads(poc_api.events_json(cam="1"))
            assert out["events"], "expected at least one event"
            assert out["events"][0]["target_type"] == "", out["events"][0]
        finally:
            playback.REC_DIR = old_rec_dir
            cams.DB = old_cams_db


def test_timeline_json_migrates_legacy_db():
    """timeline_json must not fail with 'no such column: target_type' on legacy events.db."""
    import json as _json
    import time as _time
    import poc_api
    old_rec_dir = playback.REC_DIR
    old_cams_db = cams.DB
    with tempfile.TemporaryDirectory() as temp_dir:
        cams.DB = os.path.join(temp_dir, "nvr.db")
        try:
            _legacy_events_db(temp_dir)
            day = _time.strftime("%Y-%m-%d", _time.localtime())
            out = _json.loads(poc_api.timeline_json(1, day))
            assert out["ev"], "expected at least one event on the timeline"
            assert out["ev"][0][3] == "", out["ev"][0]   # 4th column = target_type (empty after migration)
        finally:
            playback.REC_DIR = old_rec_dir
            cams.DB = old_cams_db


if __name__ == "__main__":
    tests = [(name, value) for name, value in globals().items()
             if name.startswith("test_") and callable(value)]
    for name, test in tests:
        test()
    print("Passed %d grid motion tests" % len(tests))
