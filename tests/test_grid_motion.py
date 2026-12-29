"""Unit tests for grid-format motion detection support.
Tests grid_set/grid_cells parsing of 90-char (15 rows, older models) and
108-char (18 rows) gridMap strings, and mask_file PGM generation.
Setup-agnostic: uses temp DB and synthetic camera ids, no reliance on
specific camera configurations or running cameras."""
import os, sys, tempfile, re

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cams, motion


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


if __name__ == "__main__":
    tests = [(name, value) for name, value in globals().items()
             if name.startswith("test_") and callable(value)]
    for name, test in tests:
        test()
    print("Passed %d grid motion tests" % len(tests))
