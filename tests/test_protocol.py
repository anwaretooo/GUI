import struct

from stm32gui.protocol import (
    EOF_BYTE, SBIT_ALL_PASS, SOF, Cmd, FrameParser, Mode, build_frame, crc16_modbus,
)
from stm32gui.simulator import DeviceLogic


def test_crc16_modbus_known_vector():
    # Standard check value for CRC-16/MODBUS over "123456789".
    assert crc16_modbus(b"123456789") == 0x4B37


def test_build_frame_layout():
    f = build_frame(Cmd.ACCEL_X, 1.0)
    assert len(f) == 11 and f[:2] == SOF and f[10] == EOF_BYTE
    assert f[2:4] == b"\x01\x01"
    assert struct.unpack("<f", f[4:8])[0] == 1.0
    assert struct.unpack("<H", f[8:10])[0] == crc16_modbus(f[2:8])


def test_parser_roundtrip_and_resync():
    p = FrameParser()
    good = build_frame(Cmd.POT_ANGLE, 42.5)
    bad = bytearray(build_frame(Cmd.ACCEL_Y, 0.5))
    bad[5] ^= 0xFF
    stream = b"\x00\x5A\x11" + bytes(bad) + good + good[:4]
    frames = p.feed(stream)
    assert [f.cmd for f in frames] == [Cmd.POT_ANGLE]
    assert abs(frames[0].as_float - 42.5) < 1e-6
    assert p.crc_errors == 1
    frames = p.feed(good[4:])
    assert len(frames) == 1


def test_parser_byte_by_byte():
    p = FrameParser()
    out = []
    for b in build_frame(Cmd.SBIT_RESULT, SBIT_ALL_PASS) * 3:
        out += p.feed(bytes([b]))
    assert len(out) == 3 and out[0].as_uint == SBIT_ALL_PASS


def test_device_logic():
    d = DeviceLogic()
    boot = FrameParser().feed(d.boot())
    assert boot[0].cmd == Cmd.SBIT_RESULT and boot[1].as_uint == Mode.OPERATION
    replies = FrameParser().feed(d.receive(build_frame(Cmd.SET_MODE, int(Mode.LOCK))))
    assert [r.cmd for r in replies] == [Cmd.ACK, Cmd.SYSTEM_MODE]
    assert replies[1].as_uint == Mode.LOCK
    replies = FrameParser().feed(d.receive(build_frame(0x7777, 0)))
    assert replies[0].cmd == Cmd.NACK


def test_threshold_command():
    d = DeviceLogic()
    r = FrameParser().feed(d.receive(build_frame(Cmd.SET_ACCEL_THRESHOLD, 8.0)))
    assert [x.cmd for x in r] == [Cmd.ACK, Cmd.ACCEL_THRESHOLD]
    assert r[1].as_float == 8.0 and d.threshold == 8.0
    for bad in (99.0, 2.25, 0.0, float("nan")):
        r = FrameParser().feed(d.receive(build_frame(Cmd.SET_ACCEL_THRESHOLD, bad)))
        assert r[0].cmd == Cmd.NACK and d.threshold == 8.0


def test_read_time_command():
    d = DeviceLogic()
    r = FrameParser().feed(d.receive(build_frame(Cmd.SET_READ_TIME, 500)))
    assert [x.cmd for x in r] == [Cmd.ACK, Cmd.READ_TIME]
    assert r[1].as_uint == 500 and d.read_time_ms == 500
    r = FrameParser().feed(d.receive(build_frame(Cmd.SET_READ_TIME, 60001)))
    assert r[0].cmd == Cmd.NACK and d.read_time_ms == 500


def test_level_command_and_defaults():
    d = DeviceLogic()
    assert (d.threshold, d.level, d.read_time_ms) == (4.0, 1.5, 1)
    r = FrameParser().feed(d.receive(build_frame(Cmd.SET_G_LEVEL, 2.5)))
    assert [x.cmd for x in r] == [Cmd.ACK, Cmd.G_LEVEL] and d.level == 2.5
    for bad in (0.0, 17.0, float("nan")):
        r = FrameParser().feed(d.receive(build_frame(Cmd.SET_G_LEVEL, bad)))
        assert r[0].cmd == Cmd.NACK and d.level == 2.5


def test_bypass_switch():
    d = DeviceLogic()
    assert d.bypass == 0
    r = FrameParser().feed(d.receive(build_frame(Cmd.SET_BYPASS, 1)))
    assert [x.cmd for x in r] == [Cmd.ACK, Cmd.BYPASS] and r[1].as_uint == 1 and d.bypass == 1
    r = FrameParser().feed(d.receive(build_frame(Cmd.SET_BYPASS, 7)))
    assert r[0].cmd == Cmd.NACK and d.bypass == 1


def test_system_on_frame():
    frame = build_frame(Cmd.SYSTEM_ON, 1)
    assert frame == bytes.fromhex("5A A6 10 07 01 00 00 00 B6 B7 6A")
    d = DeviceLogic()
    r = FrameParser().feed(d.receive(frame))
    assert [x.cmd for x in r] == [Cmd.ACK] and r[0].as_uint == Cmd.SYSTEM_ON
    assert d.system_on


def test_accel_passed_frames():
    assert build_frame(Cmd.ACCEL_PASSED, 1) == bytes.fromhex("5A A6 03 02 01 00 00 00 78 14 6A")
    assert build_frame(Cmd.ACCEL_PASSED, 0) == bytes.fromhex("5A A6 03 02 00 00 00 00 79 E8 6A")
