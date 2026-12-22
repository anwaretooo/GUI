import time

from stm32gui.protocol import Cmd
from stm32gui.recorder import HEADER, ImuRecorder

X, Y, Z, G = Cmd.ACCEL_X, Cmd.ACCEL_Y, Cmd.ACCEL_Z, Cmd.G_VECTOR


def record(tmp_path, cmds):
    rec = ImuRecorder(str(tmp_path / "a.csv"))
    t = time.perf_counter()
    for i, cmd in enumerate(cmds):
        rec.add(cmd, float(i), t + i * 0.001)
    rec.close()
    lines = (tmp_path / "a.csv").read_text().splitlines(keepends=True)
    assert lines[0] == HEADER
    rows = [line.strip().split(",") for line in lines[1:]]
    assert rec.rows == len(rows)
    return [[float(c) if c else None for c in r[2:]] for r in rows]


def test_one_row_per_sample_and_other_frames_ignored(tmp_path):
    rows = record(tmp_path, [X, Y, Z, G, Cmd.POT_ANGLE, X, Y, Z, G])
    assert rows == [[0, 1, 2, 3], [5, 6, 7, 8]]


def test_starting_mid_sample_does_not_shift_rows(tmp_path):
    assert record(tmp_path, [Z, G, X, Y, Z, G]) == [[None, None, 0, 1], [2, 3, 4, 5]]


def test_lost_frames_leave_an_empty_cell(tmp_path):
    # ay lost in the first sample, ax lost in the second
    rows = record(tmp_path, [X, Z, G, X, Y, Z, G, Y, Z, G, X, Y, Z, G])
    assert rows == [[0, None, 1, 2], [3, 4, 5, 6], [None, 7, 8, 9], [10, 11, 12, 13]]


def test_frames_received_before_the_start_are_skipped(tmp_path):
    before = time.perf_counter()
    rec = ImuRecorder(str(tmp_path / "a.csv"))
    rec.add(X, 1.0, before)
    rec.close()
    assert rec.rows == 0
