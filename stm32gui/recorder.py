"""Saves the ICM42670 values to a CSV file, one row per sample."""
from __future__ import annotations

import time
from datetime import datetime, timedelta

from .protocol import Cmd

COLUMNS = {Cmd.ACCEL_X: "ax_g", Cmd.ACCEL_Y: "ay_g", Cmd.ACCEL_Z: "az_g",
           Cmd.G_VECTOR: "g_vector"}
HEADER = "date_time,time_s," + ",".join(COLUMNS.values()) + "\n"


class ImuRecorder:
    """Groups ACCEL_X/Y/Z and G_VECTOR frames into rows.

    The four values arrive in separate frames. A new row starts at ACCEL_X, or
    when a value repeats, so a lost frame leaves one empty cell and does not
    shift the rows after it. Times are time.perf_counter() values taken when
    the PC received the first frame of the row.
    """

    def __init__(self, path: str) -> None:
        self.path = path
        self.rows = 0
        self._row: dict[int, float] = {}
        self._row_t = 0.0
        self._file = open(path, "w", encoding="ascii", newline="\n")
        self._file.write(HEADER)
        self._file.flush()
        self._start_t = time.perf_counter()
        self._start_date = datetime.now()

    def add(self, cmd: int, value: float, t: float) -> None:
        if cmd not in COLUMNS or t < self._start_t:
            return
        if self._row and (cmd == Cmd.ACCEL_X or cmd in self._row):
            self._write_row()
        if not self._row:
            self._row_t = t
        self._row[cmd] = value

    def _write_row(self) -> None:
        elapsed = self._row_t - self._start_t
        date = self._start_date + timedelta(seconds=elapsed)
        cells = [date.isoformat(" ", "milliseconds"), f"{elapsed:.4f}"]
        cells += [f"{self._row[c]:.5f}" if c in self._row else "" for c in COLUMNS]
        self._row = {}
        self._file.write(",".join(cells) + "\n")
        self.rows += 1

    def flush(self) -> None:
        """Push rows to the disk file, so little is lost if the PC crashes."""
        self._file.flush()

    def close(self) -> None:
        try:
            if self._row:
                self._write_row()
        finally:
            self._file.close()
