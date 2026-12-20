#!/usr/bin/env python3
"""
zumo_battery.py - battery helpers for the ZumoPi V02 examples.

  * Pi battery: Geekworm X1200 UPS (X1200/X1201/X1202)
      - fuel gauge on I2C bus 1, address 0x36 (voltage + state of charge)
      - "power OK" (external power present) on GPIO 6
  * Zumo motor battery: sent by the Zumo firmware (Teleoperate.ino) inside the
    odometry JSON as "bat" (V) and "batPct" (%) - see zumo_battery_from_msg().

Copy this file next to your script when you copy an example to your Student folder.

Quick test:   python3 zumo_battery.py
"""
import struct
import threading
import time

import smbus
import gpiod

I2C_BUS = 1
GAUGE_ADDR = 0x36
VOLTAGE_REG = 0x02
CAPACITY_REG = 0x04
PLD_PIN = 6                       # power-loss detect: 1 = external power present
GPIO_CHIP_LABEL = "pinctrl-rp1"   # Pi 5 header GPIO (opened by label: the chip number
                                  # changes between kernel versions)
LOW_PERCENT = 20


def _swap(word):
    return struct.unpack("<H", struct.pack(">H", word))[0]


class InputPin:
    """One GPIO input on the Pi 5 header, for both libgpiod Python APIs:
    v1 (Raspberry Pi OS Bookworm) and v2 (Trixie). The chip is found by its
    label, because its number (/dev/gpiochipN) changes between kernels."""

    def __init__(self, pin, label=GPIO_CHIP_LABEL, consumer="zumo_battery"):
        self.pin = pin
        if hasattr(gpiod, "request_lines"):                      # libgpiod v2
            import glob
            from gpiod.line import Direction
            path = None
            for p in sorted(glob.glob("/dev/gpiochip*")):
                with gpiod.Chip(p) as c:
                    if c.get_info().label == label:
                        path = p
                        break
            if path is None:
                raise OSError(f"no GPIO chip labelled {label}")
            self._req = gpiod.request_lines(
                path, consumer=consumer,
                config={pin: gpiod.LineSettings(direction=Direction.INPUT)})
            self._v2 = True
        else:                                                    # libgpiod v1
            chip = gpiod.Chip(label, gpiod.Chip.OPEN_BY_LABEL)
            self._req = chip.get_line(pin)
            self._req.request(consumer=consumer, type=gpiod.LINE_REQ_DIR_IN)
            self._v2 = False

    def value(self):
        """1 = high, 0 = low"""
        if self._v2:
            from gpiod.line import Value
            return 1 if self._req.get_value(self.pin) == Value.ACTIVE else 0
        return self._req.get_value()

    def release(self):
        self._req.release()


def _open_pld_line():
    """Return the GPIO 6 (power OK) input, or None if it cannot be opened."""
    try:
        return InputPin(PLD_PIN)
    except Exception:
        return None


class PiBattery:
    """Reads the X1200 UPS. read() returns a dict, or None values when a part is missing."""

    def __init__(self):
        self.bus = None
        self.pld = _open_pld_line()

    def read(self):
        result = {"voltage": None, "percent": None, "external_power": None}
        if self.pld is not None:
            try:
                result["external_power"] = self.pld.value() == 1
            except Exception:
                pass
        for _ in range(3):                          # I2C can glitch: retry
            try:
                if self.bus is None:
                    self.bus = smbus.SMBus(I2C_BUS)
                v = _swap(self.bus.read_word_data(GAUGE_ADDR, VOLTAGE_REG)) * 1.25 / 1000 / 16
                p = _swap(self.bus.read_word_data(GAUGE_ADDR, CAPACITY_REG)) / 256
                result["voltage"] = round(v, 2)
                result["percent"] = int(min(100, max(0, p)))
                break
            except OSError:
                try:
                    self.bus.close()
                except Exception:
                    pass
                self.bus = None
                time.sleep(0.05)
        return result

    def close(self):
        try:
            if self.pld is not None:
                self.pld.release()
            if self.bus is not None:
                self.bus.close()
        except Exception:
            pass


class PiBatteryMonitor(threading.Thread):
    """Reads the Pi battery every `period` seconds in the background (never in a Dash callback)."""

    def __init__(self, period=2.0):
        super().__init__(daemon=True)
        self.period = period
        self.battery = PiBattery()
        self.latest = {"voltage": None, "percent": None, "external_power": None}
        self.stop_event = threading.Event()   # (not "_stop": Thread uses that name internally)

    def run(self):
        while not self.stop_event.is_set():
            self.latest = self.battery.read()
            self.stop_event.wait(self.period)

    def stop(self):
        self.stop_event.set()
        self.battery.close()


def zumo_battery_from_msg(msg):
    """Motor battery (volts, percent) from a Zumo odometry message dict, or (None, None)
    when the firmware does not send it (older Teleoperate)."""
    return msg.get("bat"), msg.get("batPct")


def battery_text(voltage, percent, external_power=None):
    """Short text for a display, e.g. '4.15 V - 96 % - charging'."""
    if voltage is None:
        return "no data"
    parts = [f"{voltage:.2f} V"]
    if percent is not None:
        parts.append(f"{percent} %")
    if external_power is True:
        parts.append("plugged in")
    elif external_power is False:
        parts.append("on battery")
    if percent is not None and percent < LOW_PERCENT:
        parts.append("LOW")
    return " - ".join(parts)


if __name__ == "__main__":
    b = PiBattery()
    try:
        while True:
            r = b.read()
            print("Pi battery:", battery_text(r["voltage"], r["percent"], r["external_power"]))
            time.sleep(2)
    except KeyboardInterrupt:
        pass
    finally:
        b.close()
