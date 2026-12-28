"""A fake STM32F4 + ICM42670 + potentiometer that speaks the binary protocol.

`SimulatedDevice` has the small part of the pyserial API the GUI uses
(read/write/close/in_waiting), so it can stand in for a real port.
"""
from __future__ import annotations

import math
import random
import threading
import time

from .protocol import (
    ACCEL_SCALES_G, DEFAULT_LEVEL_G, DEFAULT_READ_TIME_MS, LEVEL_MAX_G, DEFAULT_THRESHOLD_G, READ_TIME_MAX_MS, SBIT_ALL_PASS, Cmd, FrameParser,
    Mode, build_frame,
)

TELEMETRY_HZ = 20       # [GUESS] how often the board sends sensor frames
STATUS_PERIOD_S = 1.0   # [GUESS] how often it repeats mode + SBIT


class DeviceLogic:
    """Command handling and telemetry generation, without any I/O."""

    def __init__(self) -> None:
        self.parser = FrameParser()
        self.mode = Mode.LOCK
        self.sbit = 0
        self.t0 = time.monotonic()
        self.next_tel = self.t0
        self.next_status = self.t0
        self.threshold = DEFAULT_THRESHOLD_G
        self.read_time_ms = DEFAULT_READ_TIME_MS
        self.level = DEFAULT_LEVEL_G
        self.bypass = 0
        self.system_on = False
        self.fail_imu = False     # flip to True to see a failing SBIT

    def boot(self) -> bytes:
        self.sbit = self._run_sbit()
        self.mode = Mode.OPERATION if self.sbit == SBIT_ALL_PASS else Mode.FAILURE
        return (build_frame(Cmd.SBIT_RESULT, self.sbit) + build_frame(Cmd.SYSTEM_MODE, int(self.mode))
                + build_frame(Cmd.ACCEL_THRESHOLD, self.threshold)
                + build_frame(Cmd.READ_TIME, self.read_time_ms)
                + build_frame(Cmd.G_LEVEL, self.level)
                + build_frame(Cmd.BYPASS, self.bypass))

    def _run_sbit(self) -> int:
        bits = SBIT_ALL_PASS
        if self.fail_imu:
            bits &= ~1
        return bits

    def receive(self, data: bytes) -> bytes:
        out = b""
        for f in self.parser.feed(data):
            if f.cmd == Cmd.PING:
                out += build_frame(Cmd.ACK, Cmd.PING)
            elif f.cmd == Cmd.SET_MODE:
                try:
                    self.mode = Mode(f.as_uint)
                except ValueError:
                    out += build_frame(Cmd.NACK, Cmd.SET_MODE)
                    continue
                out += build_frame(Cmd.ACK, Cmd.SET_MODE)
                out += build_frame(Cmd.SYSTEM_MODE, int(self.mode))
            elif f.cmd == Cmd.RUN_SBIT:
                self.sbit = self._run_sbit()
                out += build_frame(Cmd.SBIT_RESULT, self.sbit)
            elif f.cmd == Cmd.SET_ACCEL_THRESHOLD:
                th = f.as_float
                if th not in ACCEL_SCALES_G:   # only 2, 4, 8 or 16 g
                    out += build_frame(Cmd.NACK, Cmd.SET_ACCEL_THRESHOLD)
                    continue
                self.threshold = th
                out += build_frame(Cmd.ACK, Cmd.SET_ACCEL_THRESHOLD)
                out += build_frame(Cmd.ACCEL_THRESHOLD, th)
            elif f.cmd == Cmd.SET_READ_TIME:
                ms = f.as_uint
                if ms > READ_TIME_MAX_MS:
                    out += build_frame(Cmd.NACK, Cmd.SET_READ_TIME)
                    continue
                self.read_time_ms = ms
                out += build_frame(Cmd.ACK, Cmd.SET_READ_TIME)
                out += build_frame(Cmd.READ_TIME, ms)
            elif f.cmd == Cmd.SET_G_LEVEL:
                lv = f.as_float
                if not 0.0 < lv <= LEVEL_MAX_G:   # also rejects NaN
                    out += build_frame(Cmd.NACK, Cmd.SET_G_LEVEL)
                    continue
                self.level = lv
                out += build_frame(Cmd.ACK, Cmd.SET_G_LEVEL)
                out += build_frame(Cmd.G_LEVEL, lv)
            elif f.cmd == Cmd.SET_BYPASS:
                if f.as_uint > 1:
                    out += build_frame(Cmd.NACK, Cmd.SET_BYPASS)
                    continue
                self.bypass = f.as_uint
                out += build_frame(Cmd.ACK, Cmd.SET_BYPASS)
                out += build_frame(Cmd.BYPASS, self.bypass)
            elif f.cmd == Cmd.SYSTEM_ON:
                if f.as_uint != 1:
                    out += build_frame(Cmd.NACK, Cmd.SYSTEM_ON)
                    continue
                self.system_on = True
                out += build_frame(Cmd.ACK, Cmd.SYSTEM_ON)
            else:
                out += build_frame(Cmd.NACK, f.cmd)
        return out

    def poll(self) -> bytes:
        """Return whatever periodic frames are due now."""
        now = time.monotonic()
        out = b""
        n = 0
        while self.next_tel <= now and n < 50:
            out += self._telemetry(self.next_tel - self.t0)
            self.next_tel += 1.0 / TELEMETRY_HZ
            n += 1
        if n == 50:
            self.next_tel = now
        if now >= self.next_status:
            out += build_frame(Cmd.SYSTEM_MODE, int(self.mode))
            # Demo only: switch the acceleration LED every 3 s.
            out += build_frame(Cmd.ACCEL_PASSED, int((now - self.t0) % 6.0 >= 3.0))
            out += build_frame(Cmd.SBIT_RESULT, self.sbit)
            out += build_frame(Cmd.ACCEL_THRESHOLD, self.threshold)
            out += build_frame(Cmd.READ_TIME, self.read_time_ms)
            out += build_frame(Cmd.G_LEVEL, self.level)
            out += build_frame(Cmd.BYPASS, self.bypass)
            self.next_status = now + STATUS_PERIOD_S
        return out

    @staticmethod
    def _telemetry(t: float) -> bytes:
        # Board slowly tilting around X, with a little noise.
        tilt = math.radians(30) * math.sin(2 * math.pi * 0.2 * t)
        n = lambda: random.gauss(0, 0.01)  # noqa: E731
        ax = n()
        ay = math.sin(tilt) + n()
        az = math.cos(tilt) + n()
        if (t % 6.0) < 0.4:          # a short bump every 6 s
            az += 1.6 * math.sin(math.pi * (t % 6.0) / 0.4)
        g = math.sqrt(ax * ax + ay * ay + az * az)
        pot = 90 + 80 * math.sin(2 * math.pi * 0.1 * t)
        return (build_frame(Cmd.ACCEL_X, ax) + build_frame(Cmd.ACCEL_Y, ay)
                + build_frame(Cmd.ACCEL_Z, az) + build_frame(Cmd.G_VECTOR, g)
                + build_frame(Cmd.POT_ANGLE, pot))


class SimulatedDevice:
    """In-process fake serial port backed by DeviceLogic."""

    def __init__(self) -> None:
        self.logic = DeviceLogic()
        self.is_open = True
        self._out = bytearray(self.logic.boot())
        self._lock = threading.Lock()

    @property
    def in_waiting(self) -> int:
        with self._lock:
            self._out += self.logic.poll()
            return len(self._out)

    def read(self, size: int = 1) -> bytes:
        with self._lock:
            self._out += self.logic.poll()
            data = bytes(self._out[:size])
            del self._out[:size]
        if not data:
            time.sleep(0.01)
        return data

    def write(self, data: bytes) -> int:
        with self._lock:
            self._out += self.logic.receive(data)
        return len(data)

    def close(self) -> None:
        self.is_open = False
