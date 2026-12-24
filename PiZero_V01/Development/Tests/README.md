# Tests

These scripts test the [WS_PiZero](https://github.com/TALs-Education/WS_PiZero) files on a real Pi Zero 2 W. Run the commands in PowerShell on the PC, in this folder, with the Pi connected over USB. The `WS_PiZero` repository is expected next to the `ZumoPi` folder.

| Script | What it tests | Changes the Pi? |
|---|---|---|
| `test_network.sh` | `system/setup_pizero.sh`: hotspot, USB, start check, joining Wi-Fi | No, it works on copies with stand-in commands |
| `test_restore.sh` | `restore.sh`: first install, reset, no internet | No, it uses a temporary home folder |
| `test_update.sh` | `restore.sh --update`: newest version, student files kept, no internet | No, it uses a temporary home folder |
| `test_wifi_examples.py` | The Pi side of `UdpSensor` and `TcpCommand` with a simulated Nano | No; run it on the Pi next to the two programs |
| `test_examples.sh` | Photo, live view and image processing with the camera | Deletes its own pictures |
| `test_capture.sh` | High-resolution capture during the live view | Deletes its own pictures |

## Network script

```powershell
ssh pi@10.12.194.1 "rm -rf /tmp/pztest; mkdir -p /tmp/pztest"
scp ..\..\..\..\WS_PiZero\system\setup_pizero.sh test_network.sh pi@10.12.194.1:/tmp/pztest/
ssh pi@10.12.194.1 "sh /tmp/pztest/test_network.sh; rm -rf /tmp/pztest"
```

Errors in the output are expected for the cases that test wrong input. The last line must be `real settings unchanged`.

## Restore script

```powershell
ssh pi@10.12.194.1 "rm -rf /tmp/rstest; mkdir -p /tmp/rstest"
scp -r ..\..\..\..\WS_PiZero pi@10.12.194.1:/tmp/rstest/repo
scp test_restore.sh pi@10.12.194.1:/tmp/
ssh pi@10.12.194.1 "rm -rf /tmp/rstest/repo/.git; bash /tmp/test_restore.sh"
```

For `test_update.sh`, use the same steps with that file name.

## Camera examples

These test the examples installed in `~/WS_PiZero` on the Pi. Stop any running example first.

```powershell
scp test_examples.sh test_capture.sh pi@10.12.194.1:/tmp/
ssh pi@10.12.194.1 "bash /tmp/test_examples.sh; bash /tmp/test_capture.sh"
```
