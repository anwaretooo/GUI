"""Binary frame protocol described in PROTOCOL.md.

Frame (11 bytes):
    0-1  SOF      0x5A 0xA6
    2-3  COMMAND  uint16, big-endian            [GUESS]
    4-7  PAYLOAD  4 bytes (float32 or uint32, little-endian)  [GUESS]
    8-9  CRC-16   MODBUS, low byte first        [GUESS: Modbus convention]
    10   EOF      0x6A

The CRC covers bytes 2..7 (command + payload)  [GUESS]. Change CRC_START to 0
if the firmware includes the SOF bytes.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass
from enum import IntEnum

SOF = b"\x5A\xA6"
EOF_BYTE = 0x6A
FRAME_LEN = 11
CRC_START = 2           # [GUESS] first byte covered by the CRC
CRC_END = 8             # CRC covers frame[CRC_START:CRC_END]


class Cmd(IntEnum):
    # Board -> PC  [GUESS: all codes]
    ACCEL_X = 0x0101        # float32, g
    ACCEL_Y = 0x0102        # float32, g
    ACCEL_Z = 0x0103        # float32, g
    G_VECTOR = 0x0104       # float32, g  (sqrt(ax^2+ay^2+az^2))
    POT_ANGLE = 0x0201      # float32, degrees
    SYSTEM_MODE = 0x0301    # uint32, see Mode
    ACCEL_PASSED = 0x0302   # uint32, 1 = acceleration passed, 0 = not passed
    SBIT_RESULT = 0x0401    # uint32, bitmask, see SBIT_BITS
    ACCEL_THRESHOLD = 0x0501  # float32, g: the threshold the board is using
    READ_TIME = 0x0502      # uint32, ms: G_x read (hold) time the board is using
    G_LEVEL = 0x0503        # float32, g: G_x threshold value the board is using
    BYPASS = 0x0504         # uint32, 0/1: bypass threshold switch the board is using
    ACK = 0x0F00            # uint32, the command code being acknowledged
    NACK = 0x0F01           # uint32, the command code being rejected
    # PC -> board  [GUESS: all codes]
    PING = 0x1000           # payload 0, board answers ACK
    SET_MODE = 0x1001       # uint32 Mode
    RUN_SBIT = 0x1002       # payload 0, board answers SBIT_RESULT
    SET_ACCEL_THRESHOLD = 0x1003  # float32, g; board answers ACK + ACCEL_THRESHOLD
    SET_READ_TIME = 0x1004  # uint32, ms; board answers ACK + READ_TIME
    SET_G_LEVEL = 0x1005    # float32, g (0 < v <= 16); board answers ACK + G_LEVEL
    SET_BYPASS = 0x1006     # uint32, 0 = off, 1 = on; board answers ACK + BYPASS
    SYSTEM_ON = 0x1007      # uint32, always 1: the SYSTEM ON button was pressed


class Mode(IntEnum):        # GUI_SendSystemMode(n) on the board
    OPERATION = 0
    LOCK = 1
    FAILURE = 2


# SBIT result bitmask: bit set = that test PASSED.  [GUESS]
SBIT_BITS = [
    (0, "IMU (ICM42670)"),
    (1, "Potentiometer / ADC"),
    (2, "Servo PWM"),
    (3, "UART"),
    (4, "Impact sensor 1"),
    (5, "Impact sensor 2"),
]
SBIT_ALL_PASS = sum(1 << b for b, _ in SBIT_BITS)

FLOAT_CMDS = {Cmd.ACCEL_X, Cmd.ACCEL_Y, Cmd.ACCEL_Z, Cmd.G_VECTOR, Cmd.POT_ANGLE,
              Cmd.ACCEL_THRESHOLD, Cmd.SET_ACCEL_THRESHOLD, Cmd.G_LEVEL, Cmd.SET_G_LEVEL}

# Accel scale / threshold: only the ICM42670 full-scale ranges are allowed.
ACCEL_SCALES_G = (2.0, 4.0, 8.0, 16.0)
DEFAULT_THRESHOLD_G = 4.0   # accel scale, matches the firmware default
DEFAULT_LEVEL_G = 1.5       # G_x threshold value, matches the firmware default
LEVEL_MAX_G = 16.0

# G_x read time: how long G_x must stay above its level before the board acts.
READ_TIME_MAX_MS = 60000
DEFAULT_READ_TIME_MS = 1    # matches the firmware default


def crc16_modbus(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


@dataclass(frozen=True)
class Frame:
    cmd: int
    payload: bytes          # always 4 bytes

    @property
    def as_float(self) -> float:
        return struct.unpack("<f", self.payload)[0]

    @property
    def as_uint(self) -> int:
        return struct.unpack("<I", self.payload)[0]

    def cmd_name(self) -> str:
        try:
            return Cmd(self.cmd).name
        except ValueError:
            return f"0x{self.cmd:04X}"

    def describe(self) -> str:
        if self.cmd in FLOAT_CMDS:
            return f"{self.cmd_name()} {self.as_float:.4f}"
        if self.cmd in (Cmd.ACK, Cmd.NACK):
            return f"{self.cmd_name()} {Frame(self.as_uint & 0xFFFF, bytes(4)).cmd_name()}"
        if self.cmd == Cmd.SYSTEM_MODE and self.as_uint in iter(Mode):
            return f"{self.cmd_name()} {Mode(self.as_uint).name}"
        return f"{self.cmd_name()} {self.as_uint} (0x{self.as_uint:08X})"


def build_frame(cmd: int, payload: bytes | int | float = 0) -> bytes:
    if isinstance(payload, float):
        payload = struct.pack("<f", payload)
    elif isinstance(payload, int):
        payload = struct.pack("<I", payload & 0xFFFFFFFF)
    if len(payload) != 4:
        raise ValueError("payload must be 4 bytes")
    body = SOF + struct.pack(">H", cmd) + payload
    crc = crc16_modbus(body[CRC_START:CRC_END])
    return body + struct.pack("<H", crc) + bytes([EOF_BYTE])


class FrameParser:
    """Feed it raw bytes; it returns complete, CRC-checked frames.

    Resynchronises on the SOF bytes after noise or a bad frame.
    """

    def __init__(self) -> None:
        self.buf = bytearray()
        self.good = 0
        self.crc_errors = 0
        self.framing_errors = 0     # bad EOF
        self.dropped_bytes = 0      # bytes skipped while hunting for SOF

    def feed(self, data: bytes) -> list[Frame]:
        self.buf += data
        out: list[Frame] = []
        while True:
            i = self.buf.find(SOF)
            if i < 0:
                keep = 1 if self.buf.endswith(SOF[:1]) else 0
                self.dropped_bytes += len(self.buf) - keep
                del self.buf[: len(self.buf) - keep]
                return out
            if i:
                self.dropped_bytes += i
                del self.buf[:i]
            if len(self.buf) < FRAME_LEN:
                return out
            raw = bytes(self.buf[:FRAME_LEN])
            if raw[10] != EOF_BYTE:
                self.framing_errors += 1
                del self.buf[:1]           # skip this SOF, look for the next
                continue
            crc_rx = struct.unpack("<H", raw[8:10])[0]
            if crc_rx != crc16_modbus(raw[CRC_START:CRC_END]):
                self.crc_errors += 1
                del self.buf[:1]
                continue
            del self.buf[:FRAME_LEN]
            self.good += 1
            out.append(Frame(struct.unpack(">H", raw[2:4])[0], raw[4:8]))
