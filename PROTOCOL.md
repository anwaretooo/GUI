# STM32F4 ⇄ PC UART protocol (v2, binary frames)

Every item marked **[GUESS]** is a default I picked because the spec didn't say.
Each one is a single constant in `stm32gui/protocol.py`, so it's quick to change.

## Link

| Setting   | Value                         |
|-----------|-------------------------------|
| Transport | UART (through a USB-serial adapter or the ST-Link VCP) |
| Baud      | 115200 **[GUESS]**, selectable in the GUI |
| Framing   | 8N1                           |

## Frame (11 bytes, from the spec)

| Byte | 0    | 1    | 2–3     | 4–7     | 8–9    | 10   |
|------|------|------|---------|---------|--------|------|
|      | SOF  | SOF  | COMMAND | PAYLOAD | CRC-16 | EOF  |
|      | 0x5A | 0xA6 | uint16  | 4 bytes | MODBUS | 0x6A |

* **COMMAND** is big-endian (high byte in byte 2) **[GUESS]**.
* **PAYLOAD** is little-endian, the STM32's native order **[GUESS]**:
  `float32` for sensor values, `uint32` for everything else. Unused payload is 0.
* **CRC-16 MODBUS** (poly 0xA001 reflected, init 0xFFFF) over **bytes 2–7**
  (command + payload) **[GUESS]**. Sent **low byte first** (byte 8 = low,
  byte 9 = high), the normal Modbus order **[GUESS]**.
  Check value: CRC of ASCII `"123456789"` = `0x4B37`.

Worked example, PC sends `PING`:

```
5A A6  10 00  00 00 00 00  02 8B  6A
SOF    cmd    payload      CRC    EOF      (CRC = 0x8B02 over 10 00 00 00 00 00)
```

The receiver hunts for `5A A6`, takes 11 bytes, and checks EOF and CRC. On a bad
frame it skips one byte and hunts again, so it recovers from noise on its own.

## Board → PC  [GUESS: every code and the send rate]

| Code     | Name          | Payload | Meaning |
|----------|---------------|---------|---------|
| `0x0101` | ACCEL_X       | float32 | ICM42670 ax, in g |
| `0x0102` | ACCEL_Y       | float32 | ay, in g |
| `0x0103` | ACCEL_Z       | float32 | az, in g |
| `0x0104` | G_VECTOR      | float32 | √(ax²+ay²+az²), in g |
| `0x0201` | POT_ANGLE     | float32 | potentiometer / servo angle, degrees (0–180) |
| `0x0301` | SYSTEM_MODE   | uint32  | see modes below |
| `0x0302` | ACCEL_PASSED  | uint32  | acceleration LED: 1 passed (green), 0 not passed (red) |
| `0x0401` | SBIT_RESULT   | uint32  | bitmask, bit set = test passed |
| `0x0501` | ACCEL_THRESHOLD | float32 | acceleration threshold in use, in g |
| `0x0502` | READ_TIME | uint32 | G_x read time in use, in ms |
| `0x0503` | G_LEVEL | float32 | G_x threshold value in use, in g |
| `0x0504` | BYPASS | uint32 | bypass threshold switch in use, 0 off / 1 on |
| `0x0F00` | ACK           | uint32  | the command code that was accepted |
| `0x0F01` | NACK          | uint32  | the command code that was rejected |

The board sends the four ICM42670 frames and POT_ANGLE as a burst at about
20 Hz. It sends SYSTEM_MODE, SBIT_RESULT, ACCEL_THRESHOLD, READ_TIME, G_LEVEL and BYPASS at boot, about once
a second, and whenever they change. If a value hasn't been updated for 1.5 s, the GUI marks an
ICM42670 value "(no data)" and greys out the pot angle.

## PC → board  [GUESS]

| Code     | Name      | Payload           | Board replies |
|----------|-----------|-------------------|---------------|
| `0x1000` | PING      | 0                 | ACK 0x1000 |
| `0x1001` | SET_MODE  | uint32 mode       | ACK 0x1001, then SYSTEM_MODE (or NACK). **Optional: the GUI no longer sends it** (mode is display-only) |
| `0x1002` | RUN_SBIT  | 0                 | SBIT_RESULT |
| `0x1003` | SET_ACCEL_THRESHOLD | float32, g (2, 4, 8 or 16) | ACK 0x1003, then ACCEL_THRESHOLD (or NACK 0x1003) |
| `0x1004` | SET_READ_TIME | uint32, ms (0 to 60000) | ACK 0x1004, then READ_TIME (or NACK 0x1004) |
| `0x1005` | SET_G_LEVEL | float32, g (0 < v ≤ 16) | ACK 0x1005, then G_LEVEL (or NACK 0x1005) |
| `0x1006` | SET_BYPASS | uint32, 0 off / 1 on | ACK 0x1006, then BYPASS (or NACK 0x1006) |
| `0x1007` | SYSTEM_ON | uint32, always 1 | ACK 0x1007 (optional, the GUI does not wait for it) |

Any unknown code gets `NACK <code>`.

## Accel settings (one Set button)

The GUI's **Set** button sends three frames in a row:

| Box | Command | Default |
|-----|---------|---------|
| Accel scale threshold (±2/4/8/16 g list) | SET_ACCEL_THRESHOLD 0x1003 | ±4 g |
| Threshold value (g) | SET_G_LEVEL 0x1005 | 1.5 g |
| Read threshold time (ms) | SET_READ_TIME 0x1004 | 1 ms |

The firmware acts when |G_x| stays at or above the threshold value for the read
time: `GUI_GxHeld(ax, gui_data.g_level, gui_data.read_time_ms)`. The threshold
value box can't go above the selected scale.

The **Bypass threshold** switch sends SET_BYPASS as soon as it is clicked
(default off). The firmware stores it in `gui_data.bypass_threshold`; what
"bypass" does is up to the firmware logic.

## Acceleration threshold  [GUESS]

* Set from the GUI with SET_ACCEL_THRESHOLD, picked from a drop-down list.
  The value is an ICM42670 accel full scale: the board accepts **only 2.0, 4.0,
  8.0 or 16.0 g**, switches the ICM42670 to that range (ACCEL_CONFIG0), and
  answers NACK for any other value, keeping the old one.
* Default after boot: **4.0 g**.
* The GUI only trusts the value the board reports back (ACCEL_THRESHOLD), not
  the value it sent.

## System modes

| Value | GUI shows | Colour |
|-------|-----------|--------|
| 0     | OPERATION MODE | green |
| 1     | LOCK MODE      | red   |
| 2     | FAILURE MODE   | orange |

Any other value shows as `MODE n` in amber.

## CCT button and acceleration LED

Each click on **CCT** (Correlated Color Temperature) sends the SYSTEM_ON frame once; what it does is up to the firmware:

```
5A A6  10 07  01 00 00 00  B6 B7  6A
```

The LED under it is grey until the board sends ACCEL_PASSED, and then keeps the
last value received. The board can send it only when it changes:

```
5A A6  03 02  01 00 00 00  78 14  6A     passed (green)
5A A6  03 02  00 00 00 00  79 E8  6A     not passed (red)
```

## SBIT bits  [GUESS]

| Bit | Test |
|-----|------|
| 0   | IMU (ICM42670 WHO_AM_I responds) |
| 1   | Potentiometer / ADC reading in range |
| 2   | Servo PWM timer running |
| 3   | UART |
| 4   | Impact sensor 1 |
| 5   | Impact sensor 2 |

SBIT passes when all six bits are set (`0x0000003F`).

## Firmware sketch (C)

```c
static uint16_t crc16_modbus(const uint8_t *d, uint16_t n) {
    uint16_t crc = 0xFFFF;
    while (n--) { crc ^= *d++; for (int i = 0; i < 8; i++)
        crc = (crc & 1) ? (crc >> 1) ^ 0xA001 : crc >> 1; }
    return crc;
}

static void send_frame(uint16_t cmd, const void *payload4) {
    uint8_t f[11] = {0x5A, 0xA6, cmd >> 8, cmd & 0xFF};
    memcpy(&f[4], payload4, 4);                 /* little-endian on Cortex-M */
    uint16_t crc = crc16_modbus(&f[2], 6);
    f[8] = crc & 0xFF; f[9] = crc >> 8; f[10] = 0x6A;
    HAL_UART_Transmit(&huart2, f, sizeof f, 10);
}
/* send_frame(0x0101, &ax_g);  where float ax_g */
```
