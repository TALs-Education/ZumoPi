# Setup notes

Findings from setting up the first Pi Zero (December 2026). For the steps themselves, see the [WS_PiZero README](https://github.com/TALs-Education/WS_PiZero).

## Hardware

- Raspberry Pi Zero 2 W Rev 1.0, 512 MB memory (415 MB usable)
- Raspberry Pi Camera Module 3 Wide, the same as on ZumoPi_V02
- An OV5647 camera was detected but sent no pictures. Reseating its cable did not help, and the Camera Module 3 worked on the same Pi, so that camera or its cable is faulty.

## System

- Raspberry Pi OS Trixie (Debian 13), 64-bit, kernel 6.18
- System packages instead of pip where possible. No Dash and no matplotlib: they are heavy for this Pi.

## Network

- **One Wi-Fi radio:** the Pi is either a hotspot or joins another network. The hotspot is the default at every start.
- **Channel 6:** the Pi chose channel 13 by itself, which many PCs and phones cannot see.
- **No internet over USB:** the university network does not allow sharing it. The Pi gets internet over its own Wi-Fi (`pizeroConnect`).
- **No gateway or DNS from the Pi:** otherwise a connected PC may send its internet traffic to the Pi and go offline. See `91-pizero.conf` in `setup_pizero.sh`.
- **Searching for networks** only works while the hotspot is off.
- `nmcli device wifi connect` can fail with "key-mgmt: property is missing", so the script writes the full connection settings itself.

## USB on Windows

- Uses `rpi-usb-gadget` 1.0.6. Without the Raspberry Pi driver, Windows shows the Pi as a USB serial port that does not work.
- Driver: `rpi-usb-gadget-driver-setup.exe` from <https://github.com/raspberrypi/rpi-usb-gadget/releases>, signed by Raspberry Pi Limited.
- All Pis use the same USB address, so connect one at a time.

## Measured camera speed

| Example | Picture | Frames per second |
|---|---|---|
| `CameraStream.py` | 768 x 432, JPEG 50 | about 28 |
| `ImageProcessing.py edges` | 640 x 360, JPEG 50 | about 25 |

The live examples take about 15 seconds to start.
