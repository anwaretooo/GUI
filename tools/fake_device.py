"""Run the fake board on a pseudo-terminal (Linux/macOS only).

    python tools/fake_device.py [--fail-imu] [--noise]

Prints a path like /dev/pts/5. Type that path into the GUI's Port box.
--fail-imu makes SBIT report the IMU test as failed.
--noise injects random garbage bytes and corrupt frames, to test CRC handling.
On Windows, use the GUI's built-in SIMULATOR port instead.
"""
import os
import pty
import random
import select
import sys
import time
import tty

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from stm32gui.simulator import DeviceLogic  # noqa: E402


def main() -> None:
    master, slave = pty.openpty()
    tty.setraw(slave)
    print(f"Fake board listening on {os.ttyname(slave)}  (Ctrl+C to stop)", flush=True)
    logic = DeviceLogic()
    logic.fail_imu = "--fail-imu" in sys.argv
    noise = "--noise" in sys.argv
    os.write(master, logic.boot())
    try:
        while True:
            r, _, _ = select.select([master], [], [], 0.005)
            if r:
                reply = logic.receive(os.read(master, 1024))
                if reply:
                    os.write(master, reply)
            out = logic.poll()
            if out:
                if noise and random.random() < 0.2:
                    out = bytearray(out)
                    out[random.randrange(len(out))] ^= 0xFF      # corrupt a byte
                    out = bytes(random.randbytes(random.randint(1, 5))) + bytes(out)
                os.write(master, out)
            time.sleep(0.002)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
