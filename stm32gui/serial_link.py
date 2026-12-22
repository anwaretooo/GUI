"""Owns the open port and reads frames from it on a background thread."""
from __future__ import annotations

import threading
import time

import serial
from PySide6.QtCore import QObject, Signal

from .protocol import FrameParser
from .simulator import SimulatedDevice

SIMULATOR_PORT = "SIMULATOR"


class SerialLink(QObject):
    """Open a port, read frames in a thread, and emit them as Qt signals.

    Signals are delivered to the GUI thread automatically, so slots connected
    to them can touch widgets safely.
    """

    frame_received = Signal(object, float)   # protocol.Frame, time.perf_counter() on arrival
    connected = Signal(str)
    disconnected = Signal(str)   # reason, empty if the user asked
    error = Signal(str)
    _lost = Signal()             # emitted from the reader thread

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._port = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._write_lock = threading.Lock()
        self.parser = FrameParser()
        # Queued connection: the reader thread asks the GUI thread to close.
        self._lost.connect(self._on_lost)

    @property
    def is_open(self) -> bool:
        return self._port is not None

    def open(self, port_name: str, baudrate: int) -> None:
        if self._port is not None:
            self.close()
        try:
            if port_name == SIMULATOR_PORT:
                port = SimulatedDevice()
            else:
                port = serial.Serial(port_name, baudrate, timeout=0.05)
        except (serial.SerialException, OSError, ValueError) as exc:
            self.error.emit(f"Could not open {port_name}: {exc}")
            return
        self._port = port
        self.parser = FrameParser()
        self._stop.clear()
        self._thread = threading.Thread(target=self._read_loop, args=(port,), daemon=True)
        self._thread.start()
        self.connected.emit(port_name)

    def close(self, reason: str = "") -> None:
        port, self._port = self._port, None
        if port is None:
            return
        self._stop.set()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=1.0)
        self._thread = None
        try:
            port.close()
        except Exception:
            pass
        self.disconnected.emit(reason)

    def _on_lost(self) -> None:
        self.close("connection lost")

    def send(self, data: bytes) -> bool:
        port = self._port
        if port is None:
            self.error.emit("Not connected")
            return False
        try:
            with self._write_lock:
                port.write(data)
            return True
        except (serial.SerialException, OSError) as exc:
            self.error.emit(f"Write failed: {exc}")
            return False

    def _read_loop(self, port) -> None:
        parser = self.parser
        while not self._stop.is_set():
            try:
                chunk = port.read(max(1, port.in_waiting))
            except (serial.SerialException, OSError, TypeError) as exc:
                # Board unplugged or reset. Close from the GUI side.
                if not self._stop.is_set():
                    self.error.emit(f"Connection lost: {exc}")
                    self._lost.emit()
                return
            if chunk:
                t = time.perf_counter()
                for frame in parser.feed(chunk):
                    self.frame_received.emit(frame, t)
