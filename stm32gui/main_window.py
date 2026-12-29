"""Main window: COM connection, SBIT, ICM42670 feedback, pot angle, system mode."""
from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import QStandardPaths, Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFileDialog, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout,
    QLabel, QLineEdit, QMainWindow, QPlainTextEdit, QPushButton, QSpinBox, QDoubleSpinBox,
    QVBoxLayout, QWidget,
)
from serial.tools import list_ports

from .protocol import (
    ACCEL_SCALES_G, DEFAULT_LEVEL_G, DEFAULT_READ_TIME_MS, DEFAULT_THRESHOLD_G, READ_TIME_MAX_MS, SBIT_ALL_PASS, SBIT_BITS, Cmd, Frame, Mode,
    build_frame,
)
from .recorder import ImuRecorder
from .serial_link import SIMULATOR_PORT, SerialLink
from .widgets import AMBER, BLUE, GREEN, GREY, ORANGE, RED, AngleGauge, Lamp, ValueTile

BAUD_RATES = ["9600", "19200", "38400", "57600", "115200", "230400", "460800", "921600"]
DEFAULT_BAUD = "115200"     # [GUESS]
LOG_LINES = 3000
TELEMETRY_CMDS = {Cmd.ACCEL_X, Cmd.ACCEL_Y, Cmd.ACCEL_Z, Cmd.G_VECTOR,
                  Cmd.POT_ANGLE, Cmd.SYSTEM_MODE, Cmd.ACCEL_PASSED, Cmd.SBIT_RESULT, Cmd.ACCEL_THRESHOLD,
                  Cmd.READ_TIME, Cmd.G_LEVEL, Cmd.BYPASS}
MODE_COLORS = {Mode.OPERATION: GREEN, Mode.LOCK: RED, Mode.FAILURE: ORANGE}
IMU_CHANNELS = [(Cmd.ACCEL_X, "ax_g", ""), (Cmd.ACCEL_Y, "ay_g", ""),
                (Cmd.ACCEL_Z, "az_g", ""), (Cmd.G_VECTOR, "g_vector", "")]


def hexstr(b: bytes) -> str:
    return " ".join(f"{x:02X}" for x in b)


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("STM32F4 UART Monitor")
        self.resize(1100, 640)

        self.link = SerialLink(self)
        self.link.frame_received.connect(self.on_frame)
        self.link.connected.connect(self.on_connected)
        self.link.disconnected.connect(self.on_disconnected)
        self.link.error.connect(lambda msg: self.log("!!", msg))

        self.last_mode_t = 0.0
        self.last_sbit_t = 0.0
        self.last_pot_t = 0.0
        self.board_threshold: float | None = None
        self.board_read_time: int | None = None
        self.board_level: float | None = None
        self.board_bypass: int | None = None
        self._seeded: set[int] = set()
        self.recorder: ImuRecorder | None = None
        self.save_dir = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation)

        self._build_ui()
        self.refresh_ports()
        self._set_connected(False)

        QTimer(self, interval=500, timeout=self.housekeeping).start()

    # ================= UI =================
    def _build_ui(self) -> None:
        """Five sections in a grid, with an optional frame log underneath.

            | COM connection   | SBIT             | System mode |
            | ICM42670 feedback (2 columns)       | Pot angle   |
        """
        central = QWidget()
        root = QVBoxLayout(central)
        grid = QGridLayout()
        grid.addWidget(self._build_com_box(), 0, 0)
        grid.addWidget(self._build_sbit_box(), 0, 1)
        grid.addWidget(self._build_mode_box(), 0, 2)
        grid.addWidget(self._build_imu_box(), 1, 0, 1, 2)
        grid.addWidget(self._build_pot_box(), 1, 2)
        for c in range(3):
            grid.setColumnStretch(c, 1)
        grid.setRowStretch(1, 1)
        root.addLayout(grid, 1)
        self.log_box = self._build_log_box()
        self.log_box.setVisible(False)
        self.log_box.setMinimumHeight(200)
        root.addWidget(self.log_box)

        self.setCentralWidget(central)
        self.status_label = QLabel()
        self.statusBar().addWidget(self.status_label, 1)

    # COM connection
    def _build_com_box(self) -> QGroupBox:
        box = QGroupBox("COM connection")
        form = QFormLayout(box)
        row = QHBoxLayout()
        self.port_box = QComboBox(editable=True)
        self.port_box.setToolTip("Pick a port, or type one like COM5 or /dev/ttyUSB0")
        row.addWidget(self.port_box, 1)
        self.refresh_btn = QPushButton("↻", clicked=self.refresh_ports, maximumWidth=32)
        self.refresh_btn.setToolTip("Refresh port list")
        row.addWidget(self.refresh_btn)
        form.addRow("Port:", row)
        self.baud_box = QComboBox(editable=True)
        self.baud_box.addItems(BAUD_RATES)
        self.baud_box.setCurrentText(DEFAULT_BAUD)
        form.addRow("Baud:", self.baud_box)
        btns = QHBoxLayout()
        self.connect_btn = QPushButton("Connect", clicked=self.toggle_connection)
        btns.addWidget(self.connect_btn)
        self.ping_btn = QPushButton("Ping", clicked=lambda: self.send(Cmd.PING, 0))
        btns.addWidget(self.ping_btn)
        form.addRow(btns)
        self.conn_lamp = Lamp("Disconnected")
        form.addRow("Link:", self.conn_lamp)
        self.stats_label = QLabel("—")
        self.stats_label.setStyleSheet("color: #555;")
        form.addRow("Frames:", self.stats_label)
        self.show_log = QCheckBox("Show frame log (debug)")
        self.show_log.toggled.connect(self._toggle_log)
        form.addRow(self.show_log)
        return box

    def _toggle_log(self, on: bool) -> None:
        self.log_box.setVisible(on)
        if on and not self.isMaximized():
            self.resize(self.width(), max(self.height(), 860))

    # ICM42670
    def _build_imu_box(self) -> QGroupBox:
        box = QGroupBox("ICM42670 feedback")
        lay = QVBoxLayout(box)
        tiles = QGridLayout()
        self.imu_tiles: dict[int, ValueTile] = {}
        for i, (cmd, name, _) in enumerate(IMU_CHANNELS):
            t = ValueTile(name, "g", big=True)
            self.imu_tiles[cmd] = t
            tiles.addWidget(t, i // 2, i % 2)
        lay.addLayout(tiles, 1)

        row = QHBoxLayout()
        row.addWidget(QLabel("Accel scale threshold:"))
        self.th_combo = QComboBox()
        for g in ACCEL_SCALES_G:
            self.th_combo.addItem(f"\u00b1{g:g} g", g)
        self.th_combo.setCurrentIndex(ACCEL_SCALES_G.index(DEFAULT_THRESHOLD_G))
        self.th_combo.setToolTip("ICM42670 full scale: 2, 4, 8 or 16 g")
        self.th_combo.currentIndexChanged.connect(self._limit_level)
        row.addWidget(self.th_combo)
        row.addSpacing(12)

        row.addWidget(QLabel("Threshold value:"))
        self.lv_spin = QDoubleSpinBox(decimals=2, singleStep=0.1, suffix=" g",
                                      minimum=0.01, maximum=DEFAULT_THRESHOLD_G,
                                      value=DEFAULT_LEVEL_G)
        self.lv_spin.setToolTip("G_x level the board compares ax_g with.")
        row.addWidget(self.lv_spin)
        row.addSpacing(12)

        row.addWidget(QLabel("Read threshold time (ms):"))
        self.rt_spin = QSpinBox(minimum=0, maximum=READ_TIME_MAX_MS, singleStep=1,
                                value=DEFAULT_READ_TIME_MS)
        self.rt_spin.setToolTip("How long G_x must stay at or above the threshold "
                                "value before the board activates something.")
        row.addWidget(self.rt_spin)
        row.addSpacing(12)

        self.th_btn = QPushButton("Set", clicked=self._send_accel_settings)
        self.th_btn.setToolTip("Send scale, threshold value and read time to the board")
        row.addWidget(self.th_btn)
        row.addSpacing(12)

        self.bypass_chk = QCheckBox("Bypass threshold")
        self.bypass_chk.setToolTip("Switch: tells the board to bypass the threshold "
                                   "condition. Sent as soon as you click it.")
        self.bypass_chk.clicked.connect(
            lambda on: self.send(Cmd.SET_BYPASS, 1 if on else 0))
        row.addWidget(self.bypass_chk)
        row.addStretch()
        lay.addLayout(row)

        self.th_board = QLabel("board: —")
        self.th_board.setStyleSheet("color: #555;")
        lay.addWidget(self.th_board)

        row = QHBoxLayout()
        self.save_btn = QPushButton("Save data to file…", clicked=self.toggle_saving)
        self.save_btn.setToolTip("Record ax_g, ay_g, az_g and g_vector to a CSV file "
                                 "until you press Stop saving")
        row.addWidget(self.save_btn)
        self.save_label = QLabel("Not saving")
        self.save_label.setStyleSheet("color: #555;")
        self.save_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        row.addWidget(self.save_label, 1)
        lay.addLayout(row)
        return box

    def toggle_saving(self) -> None:
        if self.recorder is not None:
            self.stop_saving()
            return
        name = time.strftime("ICM42670_%Y-%m-%d_%H-%M-%S.csv")
        path, _ = QFileDialog.getSaveFileName(
            self, "Save ICM42670 data", str(Path(self.save_dir) / name), "CSV file (*.csv)")
        if not path:
            return
        if not self.link.is_open:       # the board went away while the dialog was open
            self.save_label.setText("Not saving: the board is disconnected")
            return
        try:
            self.recorder = ImuRecorder(path)
        except OSError as exc:
            hint = (" (is the file open in another program?)"
                    if isinstance(exc, PermissionError) else "")
            self.save_label.setText(f"Could not save: {exc.strerror}{hint}")
            return
        self.save_dir = str(Path(path).parent)
        self.save_btn.setText("Stop saving")
        self._show_saving()

    def stop_saving(self, error: OSError | None = None) -> None:
        rec, self.recorder = self.recorder, None
        if rec is None:
            return
        try:
            rec.close()
        except OSError as exc:
            error = error or exc
        self.save_btn.setText("Save data to file…")
        if error is not None:
            self.save_label.setText(f"Saving stopped, write error: {error.strerror}")
        else:
            self.save_label.setText(f"Saved {rec.rows} samples to {rec.path}")
        self.save_label.setToolTip(rec.path)

    def _show_saving(self) -> None:
        self.save_label.setText(f"Saving: {self.recorder.rows} samples · "
                                f"{Path(self.recorder.path).name}")
        self.save_label.setToolTip(self.recorder.path)

    def _limit_level(self) -> None:
        # The threshold value can't be above the selected scale.
        self.lv_spin.setMaximum(float(self.th_combo.currentData()))

    def _send_accel_settings(self) -> None:
        self.send(Cmd.SET_ACCEL_THRESHOLD, float(self.th_combo.currentData()))
        self.send(Cmd.SET_G_LEVEL, float(self.lv_spin.value()))
        self.send(Cmd.SET_READ_TIME, int(self.rt_spin.value()))

    def _show_board_settings(self) -> None:
        sc = "—" if self.board_threshold is None else f"\u00b1{self.board_threshold:g} g"
        lv = "—" if self.board_level is None else f"{self.board_level:.2f} g"
        rt = "—" if self.board_read_time is None else f"{self.board_read_time} ms"
        bp = "—" if self.board_bypass is None else ("ON" if self.board_bypass else "OFF")
        self.th_board.setText(f"board: scale {sc} · threshold {lv} · read time {rt}"
                              f" · bypass {bp}")

    # Potentiometer angle
    def _build_pot_box(self) -> QGroupBox:
        box = QGroupBox("Potentiometer angle (servo)")
        lay = QVBoxLayout(box)
        self.gauge = AngleGauge(0, 180)   # [GUESS] servo range 0..180 degrees
        lay.addWidget(self.gauge, 1)
        return box

    # System mode
    def _build_mode_box(self) -> QGroupBox:
        box = QGroupBox("System mode")
        lay = QVBoxLayout(box)
        self.mode_label = QLabel("UNKNOWN", alignment=Qt.AlignCenter)
        f = QFont()
        f.setPointSize(20)
        f.setBold(True)
        self.mode_label.setFont(f)
        self.mode_label.setMinimumHeight(80)
        self._paint_mode(None)
        lay.addWidget(self.mode_label, 1)
        self.mode_age = QLabel("", alignment=Qt.AlignCenter)
        self.mode_age.setStyleSheet("color: #555;")
        lay.addWidget(self.mode_age)
        self.system_on_btn = QPushButton(
            "CCT", clicked=lambda: self.send(Cmd.SYSTEM_ON, 1))
        self.system_on_btn.setMinimumHeight(36)
        self.system_on_btn.setToolTip("Correlated Color Temperature: sends one SYSTEM_ON "
                                      "frame (0x1007) to the board per click")
        lay.addWidget(self.system_on_btn)
        self.accel_lamp = Lamp()
        self.accel_lamp.setToolTip("Switched by the board with ACCEL_PASSED frames")
        self._paint_accel(None)
        lay.addWidget(self.accel_lamp)
        return box

    # SBIT
    def _build_sbit_box(self) -> QGroupBox:
        box = QGroupBox("SBIT (built-in test)")
        lay = QVBoxLayout(box)
        self.sbit_overall = QLabel("NO RESULT", alignment=Qt.AlignCenter)
        f = QFont()
        f.setPointSize(16)
        f.setBold(True)
        self.sbit_overall.setFont(f)
        self.sbit_overall.setMinimumHeight(44)
        lay.addWidget(self.sbit_overall)
        grid = QGridLayout()
        self.sbit_lamps: dict[int, Lamp] = {}
        for i, (bit, name) in enumerate(SBIT_BITS):
            lamp = Lamp(name)
            self.sbit_lamps[bit] = lamp
            grid.addWidget(lamp, i // 2, i % 2)
        lay.addLayout(grid)
        row = QHBoxLayout()
        self.sbit_raw = QLabel("raw: —")
        self.sbit_raw.setStyleSheet("color: #555;")
        row.addWidget(self.sbit_raw, 1)
        self.run_sbit_btn = QPushButton("Run SBIT", clicked=lambda: self.send(Cmd.RUN_SBIT, 0))
        row.addWidget(self.run_sbit_btn)
        lay.addLayout(row)
        self._paint_sbit(None)
        return box

    # Frame log + raw send
    def _build_log_box(self) -> QWidget:
        w = QGroupBox("Frame log")
        lay = QVBoxLayout(w)
        self.log_view = QPlainTextEdit(readOnly=True)
        self.log_view.setMaximumBlockCount(LOG_LINES)
        mono = QFont("Monospace")
        mono.setStyleHint(QFont.TypeWriter)
        self.log_view.setFont(mono)
        lay.addWidget(self.log_view, 1)
        row = QHBoxLayout()
        self.show_tel = QCheckBox("Show telemetry frames")
        row.addWidget(self.show_tel)
        self.show_hex = QCheckBox("Show hex", checked=True)
        row.addWidget(self.show_hex)
        row.addWidget(QPushButton("Clear", clicked=self.log_view.clear))
        row.addSpacing(20)
        row.addWidget(QLabel("Send cmd 0x"))
        self.raw_cmd = QLineEdit(placeholderText="1000", maxLength=4, maximumWidth=60)
        row.addWidget(self.raw_cmd)
        row.addWidget(QLabel("payload 0x"))
        self.raw_payload = QLineEdit(placeholderText="00000000 (LE bytes)", maxLength=8,
                                     maximumWidth=150)
        row.addWidget(self.raw_payload)
        self.raw_send_btn = QPushButton("Send", clicked=self.send_raw)
        row.addWidget(self.raw_send_btn)
        row.addStretch()
        lay.addLayout(row)
        return w

    # ================= connection =================
    def refresh_ports(self) -> None:
        current = self.port_box.currentData() or self.port_box.currentText()
        self.port_box.clear()
        for p in sorted(list_ports.comports(), key=lambda p: p.device):
            desc = p.description if p.description and p.description != "n/a" else ""
            self.port_box.addItem(f"{p.device}  {desc}".strip(), p.device)
        self.port_box.addItem(f"{SIMULATOR_PORT}  (fake board)", SIMULATOR_PORT)
        idx = self.port_box.findData(current)
        self.port_box.setCurrentIndex(idx if idx >= 0 else 0)

    def _selected_port(self) -> str:
        idx = self.port_box.currentIndex()
        text = self.port_box.currentText().strip()
        if idx >= 0 and self.port_box.itemText(idx) == text:
            return self.port_box.itemData(idx)
        return text.split()[0] if text else ""

    def toggle_connection(self) -> None:
        if self.link.is_open:
            self.link.close()
            return
        port = self._selected_port()
        try:
            baud = int(self.baud_box.currentText())
        except ValueError:
            self.log("!!", f"Bad baud rate: {self.baud_box.currentText()}")
            return
        if port:
            self.link.open(port, baud)

    def on_connected(self, port: str) -> None:
        self._set_connected(True, port)
        self.board_threshold = None
        self.board_read_time = None
        self.board_level = None
        self.board_bypass = None
        self._seeded: set[int] = set()
        self._show_board_settings()
        self.last_mode_t = 0.0
        self._paint_mode(None)
        self._paint_accel(None)
        self.log("--", f"Connected to {port} @ {self.baud_box.currentText()}")

    def on_disconnected(self, reason: str) -> None:
        self.stop_saving()
        self._set_connected(False)
        self._paint_accel(None)     # the LED must not show an old state
        self.log("--", "Disconnected" + (f" ({reason})" if reason else ""))

    def _set_connected(self, on: bool, port: str = "") -> None:
        self.connect_btn.setText("Disconnect" if on else "Connect")
        for w in (self.port_box, self.baud_box, self.refresh_btn):
            w.setEnabled(not on)
        for w in (self.ping_btn, self.run_sbit_btn, self.raw_send_btn,
                  self.th_btn, self.bypass_chk, self.save_btn, self.system_on_btn):
            w.setEnabled(on)
        self.conn_lamp.set_color(GREEN if on else GREY)
        self.conn_lamp.label.setText(f"Connected ({port})" if on else "Disconnected")
        self.status_label.setText(f"Connected: {port}" if on else "Not connected")

    # ================= sending =================
    def send(self, cmd: int, payload: int | float | bytes) -> None:
        frame = build_frame(int(cmd), payload)
        if self.link.send(frame):
            f = Frame(int(cmd), frame[4:8])
            self.log(">>", f.describe(), frame)

    def send_raw(self) -> None:
        try:
            cmd = int(self.raw_cmd.text() or "0", 16)
            payload = bytes.fromhex((self.raw_payload.text() or "0").zfill(8))
        except ValueError:
            self.log("!!", "Raw send: cmd must be 1-4 hex digits, payload 1-8 hex digits")
            return
        self.send(cmd, payload)

    # ================= receiving =================
    def on_frame(self, f: Frame, t: float) -> None:
        now = time.monotonic()
        if f.cmd in self.imu_tiles:
            v = f.as_float
            self.imu_tiles[f.cmd].set_value(v)
            if self.recorder is not None:
                try:
                    self.recorder.add(f.cmd, v, t)
                except OSError as exc:
                    self.stop_saving(exc)
        elif f.cmd == Cmd.POT_ANGLE:
            self.last_pot_t = now
            self.gauge.set_angle(f.as_float)
        elif f.cmd == Cmd.SYSTEM_MODE:
            self.last_mode_t = now
            self._paint_mode(f.as_uint)
        elif f.cmd == Cmd.ACCEL_PASSED:
            self._paint_accel(f.as_uint)
        elif f.cmd in (Cmd.ACCEL_THRESHOLD, Cmd.G_LEVEL, Cmd.READ_TIME, Cmd.BYPASS):
            # Show what the board uses; the first time, also start the inputs there.
            first = f.cmd not in self._seeded
            self._seeded.add(f.cmd)
            if f.cmd == Cmd.ACCEL_THRESHOLD:
                self.board_threshold = f.as_float
                i = self.th_combo.findData(self.board_threshold)
                if first and i >= 0:
                    self.th_combo.setCurrentIndex(i)
            elif f.cmd == Cmd.G_LEVEL:
                self.board_level = f.as_float
                if first:
                    self.lv_spin.setValue(self.board_level)
            elif f.cmd == Cmd.BYPASS:
                self.board_bypass = f.as_uint
                self.bypass_chk.setChecked(bool(self.board_bypass))   # always mirror the board
            else:
                self.board_read_time = f.as_uint
                if first and self.board_read_time <= READ_TIME_MAX_MS:
                    self.rt_spin.setValue(self.board_read_time)
            self._show_board_settings()
        elif f.cmd == Cmd.SBIT_RESULT:
            self.last_sbit_t = now
            self._paint_sbit(f.as_uint)
        if f.cmd not in TELEMETRY_CMDS or self.show_tel.isChecked():
            raw = build_frame(f.cmd, f.payload)
            self.log("<<", f.describe(), raw)

    def _paint_mode(self, value: int | None, stale: bool = False) -> None:
        if value is None:
            name, color = "UNKNOWN", GREY
        else:
            try:
                m = Mode(value)
                name, color = f"{m.name} MODE", MODE_COLORS[m]
            except ValueError:
                name, color = f"MODE {value}", AMBER
        if stale:
            color = GREY
        self.mode_label.setText(name)
        self.mode_label.setStyleSheet(
            f"background: {color}; color: white; border-radius: 6px;")

    def _paint_accel(self, value: int | None) -> None:
        text, color = {
            None: ("Acceleration: no data", GREY),
            0: ("Acceleration NOT PASSED", RED),
            1: ("Acceleration PASSED", GREEN),
        }.get(value, (f"Acceleration: unknown value {value}", AMBER))
        self.accel_lamp.label.setText(text)
        self.accel_lamp.set_color(color)

    def _paint_sbit(self, bits: int | None) -> None:
        if bits is None:
            self.sbit_overall.setText("NO RESULT")
            self.sbit_overall.setStyleSheet(
                f"background: {GREY}; color: white; border-radius: 6px;")
            for lamp in self.sbit_lamps.values():
                lamp.set_color(GREY)
            return
        ok = (bits & SBIT_ALL_PASS) == SBIT_ALL_PASS
        self.sbit_overall.setText("SBIT PASS" if ok else "SBIT FAIL")
        self.sbit_overall.setStyleSheet(
            f"background: {GREEN if ok else RED}; color: white; border-radius: 6px;")
        for bit, lamp in self.sbit_lamps.items():
            lamp.set_color(GREEN if bits & (1 << bit) else RED)
        self.sbit_raw.setText(f"raw: 0x{bits:08X}")

    # ================= periodic =================
    def housekeeping(self) -> None:
        for t in self.imu_tiles.values():
            t.check_stale()
        if self.recorder is not None:
            try:
                self.recorder.flush()
                self._show_saving()
            except OSError as exc:
                self.stop_saving(exc)
        self.gauge.set_stale(time.monotonic() - self.last_pot_t > 1.5)
        p = self.link.parser
        self.stats_label.setText(
            f"{p.good} ok · {p.crc_errors} CRC err · {p.framing_errors} EOF err · "
            f"{p.dropped_bytes} junk bytes")
        # The firmware may only send SYSTEM_MODE when the mode changes, so keep
        # showing the last reported mode and just say how old it is.
        if self.last_mode_t:
            age = time.monotonic() - self.last_mode_t
            self.mode_age.setText("reported by the board" if age < 2
                                  else f"last reported {age:.0f} s ago")
        else:
            self.mode_age.setText("waiting for SYSTEM_MODE frames")

    def log(self, direction: str, text: str, raw: bytes | None = None) -> None:
        stamp = time.strftime("%H:%M:%S")
        line = f"{stamp} {direction} {text}"
        if raw is not None and self.show_hex.isChecked():
            line = f"{line:<52} [{hexstr(raw)}]"
        self.log_view.appendPlainText(line)
        sb = self.log_view.verticalScrollBar()
        sb.setValue(sb.maximum())

    def closeEvent(self, event) -> None:
        self.stop_saving()
        self.link.close()
        super().closeEvent(event)
