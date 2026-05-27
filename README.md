# USB A-to-C Cable Tester

A Python tool to test a USB A-to-C cable using your laptop's built-in USB ports.

## What it tests

| Check | How |
|---|---|
| **Host port detection** | Scans all laptop USB host controllers, shows their USB spec version and max speed |
| **Device detection** | Lists every device connected through the cable (phones, drives, hubs) |
| **Speed negotiation** | Reports the USB generation that was actually negotiated (USB 2.0, 3.2 Gen 1, etc.) |
| **Power capability** | Shows the `bMaxPower` value reported by the connected device |
| **Throughput** | Optional read/write speed test on any mounted USB storage device |

## Requirements

- Linux (uses `/sys/bus/usb/` and `lsusb`)
- Python 3.6+
- No third-party packages required

## Usage

### 1 – Basic cable check (detection + speed)

```bash
python3 usb_cable_tester.py
```

Plug the USB-A end into your laptop, connect a phone or USB drive to the USB-C end, then run.

### 2 – Throughput test (requires mounted USB storage)

```bash
python3 usb_cable_tester.py --throughput
```

Writes then reads 32 MB of data to/from the first mounted USB storage device.  
Use `--size` to change the test size:

```bash
python3 usb_cable_tester.py --throughput --size 64
```

## Interpreting results

| Speed reported | What it means |
|---|---|
| ≥ 5000 Mbps | USB 3.x – cable is SuperSpeed capable ✅ |
| 480 Mbps | USB 2.0 speed only – cable may lack USB 3.x conductors ⚠️ |
| < 480 Mbps | Low/Full-Speed – very poor cable or faulty connection ❌ |

## How to use your laptop ports

1. **Identify your ports**: Blue-coloured USB-A ports support USB 3.0+. Black ports are usually USB 2.0.  
2. **Plug in the cable**: Seat the USB-A end firmly in a blue (USB 3.0) port.  
3. **Attach a device to the C end**: A USB flash drive or an Android phone in file-transfer mode works well.  
4. **Run the tester**: The script reads `/sys/bus/usb/` to determine what speed was negotiated.  
5. **Check the summary**: The tool prints a pass/warn/fail verdict and troubleshooting tips.
