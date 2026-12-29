# STM32F4 UART Monitor (v1.2.1)

Desktop GUI for an STM32F4 board over UART, using 11-byte binary frames with
CRC-16 MODBUS. Python 3.10+, PySide6 and pyserial.

![screenshot](screenshot.png)

## Sections

1. **COM connection**: port list (or type `COM5`, `/dev/ttyUSB0`), baud, connect,
   ping, link lamp, and counters for good frames, CRC errors, EOF errors and junk bytes.
2. **SBIT**: overall PASS/FAIL, one lamp per test (IMU, pot/ADC, servo PWM, UART,
   Impact sensor 1, Impact sensor 2), raw bitmask, and a Run SBIT button.
3. **ICM42670 feedback**: ax_g, ay_g, az_g and g_vector as large readouts (no graph).
   Below them: **Accel scale threshold** (±2/4/8/16 g list, default ±4 g),
   **Threshold value** (default 1.5 g) and **Read threshold time (ms)**
   (default 1 ms), sent to the board together with one **Set** button. The line
   under them shows what the board is using. The **Bypass threshold** switch is
   sent to the board as soon as you click it (default off).
   **Save data to file…** records ax_g, ay_g, az_g and g_vector to a CSV file
   until you press **Stop saving** or disconnect. Columns: `date_time`, `time_s`
   (seconds since saving started), `ax_g`, `ay_g`, `az_g`, `g_vector`. The times
   are when the PC received the sample; a value lost on the link is an empty cell.
4. **Potentiometer angle (servo)**: 0–180° gauge.
5. **System mode**: indicator of the mode the board reports:
   0 = OPERATION MODE (green), 1 = LOCK MODE (red), 2 = FAILURE MODE (orange).
   Below it, the **CCT** (Correlated Color Temperature) push button sends one command to the board per
   click, and the **acceleration LED** is switched by the board: green = passed,
   red = not passed, grey = nothing received yet.

If the board stops sending for 1.5 s, the ICM42670 boxes keep their colour and
say "(no data)", and the pot gauge turns grey. A debug frame log
(every frame decoded and in hex, plus manual send) is hidden by default; tick
"Show frame log" in the COM section to open it.

The frame format and all command codes are in [PROTOCOL.md](PROTOCOL.md).

## Run it

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate     Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
python -m stm32gui
```

Pick **SIMULATOR** in the port list to try it with no hardware.

## Build a Windows .exe

On a Windows PC with Python 3.10+ installed (python.org, tick "Add python.exe to PATH"),
double-click **`build_exe.bat`**. After a few minutes you get
`dist\STM32F4_UART_Monitor.exe`, a single file that runs on any Windows 10/11 PC
without Python. The first start takes a few seconds while it unpacks.

`.github/workflows/build-exe.yml` does the same build on GitHub's Windows servers
if this folder is pushed to a GitHub repository.

## Testing without a board

* **SIMULATOR** port in the GUI works on every OS.
* `python tools/fake_device.py` (Linux/macOS) makes a pseudo-terminal that acts as
  the board through real pyserial. Add `--noise` to inject corrupt frames and
  garbage bytes, or `--fail-imu` to make SBIT fail.
* `pip install pytest && python -m pytest tests` runs the protocol tests
  (CRC check value, frame layout, resync after noise).

## Files

```
stm32gui/
  protocol.py     frame build/parse, CRC-16 MODBUS, command codes  <- edit guesses here
  serial_link.py  opens the port, parses frames on a background thread
  recorder.py     writes ICM42670 samples to a CSV file
  main_window.py  the five sections and the debug frame log
  widgets.py      lamp, value tile, angle gauge
  simulator.py    fake board
tools/fake_device.py
tests/test_protocol.py
```
