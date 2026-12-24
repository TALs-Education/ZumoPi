# Development

Internal tools. Students get only the simple `UdpSensor` and `TcpCommand` examples in [WS_PiZero](https://github.com/TALs-Education/WS_PiZero).

| Folder | Contents |
|---|---|
| `Tests` | Tests of the scripts and examples in WS_PiZero |
| `WifiLab` | Measures and logs delay, packet size, bandwidth and signal strength with one board |
| `MultiClient` | Many clients at once, over UDP and TCP |

In every sketch, replace `PiZeroNet-XXXX` with the name of the Pi's hotspot before uploading.

## WifiLab

Upload `WifiLab/WifiLab.ino` to a Nano ESP32, copy `wifi_lab.py` to the Pi, and run it there:

| Command | Student experiment it prepares |
|---|---|
| `python wifi_lab.py delay` | Round trip delay, UDP and TCP |
| `python wifi_lab.py size` | Packet size and bandwidth |
| `python wifi_lab.py stream` | Same sensor data in small or large packets |
| `python wifi_lab.py distance 5m` | Signal strength and distance; run once at each place |

Results are saved as CSV files in `~/wifi_logs`. To log every packet for Wireshark, run `sudo tcpdump -i wlan0 -s 100 -w ~/wifi_logs/capture.pcap` at the same time.

The Pi cannot measure the signal strength of a board while it is the hotspot, so the board measures it (`WiFi.RSSI()`).

### Reference results

Nano ESP32 on the desk next to the Pi, -23 to -35 dBm, channel 6, 24 December 2026.

| Round trip, median ms | 16 bytes | 128 | 512 | 1400 |
|---|---|---|---|---|
| UDP | 2.1 | 2.3 | 2.6 | 3.1 |
| TCP | 3.0 | 3.1 | 3.8 | 4.4 |

| As fast as possible, kB/s | 8 bytes | 32 | 128 | 512 | 1460 |
|---|---|---|---|---|---|
| UDP | 13 | 50 | 206 | 766 | 1799 |
| TCP | 5 | 20 | 80 | 307 | 546 |

UDP sends about 1200 to 1600 packets per second at every size, so larger packets carry much more data. TCP sends every block at once here (`setNoDelay`).

| 10 kB/s of sensor data in packets of | 10 bytes | 50 | 100 | 500 | 1000 |
|---|---|---|---|---|---|
| Sent over Wi-Fi with IP and UDP headers, kB/s | 38.0 | 15.6 | 12.8 | 10.7 | 10.5 |
| First value waits, ms | 1 | 5 | 10 | 50 | 100 |

No UDP packets were lost in any of these tests.

**Watch out:** reading TCP one character at a time (`client.read()`) took about 15 microseconds for each character and made a 1400 byte round trip 25 ms instead of 4.4 ms. Read in blocks for large packets.

## MultiClient

Upload `MultiClient/MultiClient.ino` to one or more boards and run `python multi_server.py 30` on the Pi. A Nano ESP32 plays 5 clients. `simulate_nanos.py` plays clients on the PC instead.

| Test | Result |
|---|---|
| 30 simulated clients over the USB cable, 20 packets per second each | 6600 UDP packets, none lost; 300 TCP commands, none wrong |
| 5 clients on one Nano ESP32 over Wi-Fi | None lost; UDP median 2.5 to 7 ms, TCP 4 to 13 ms |
| 5 clients on a Nano ESP32 and 1 on a Nano RP2040 Connect, 75 s | None lost, none wrong; UDP median 6 ms (ESP32) and 22 ms (Connect) |

## Open

- **Use `arduino:mbed_nano` for the Nano RP2040 Connect.** With the `rp2040:rp2040` package and WiFiNINA 2.1.1, `MultiClient` froze a few seconds after each start, and the 1200 baud touch no longer worked. The cause is not known. With `arduino:mbed_nano` 4.6.0 it runs.
- `WifiLab` is measured only with the Nano ESP32.
- Larger distances, and more than two boards, are not tested yet.
