#!/usr/bin/env python3
"""
USB A-to-C Cable Tester
Tests USB A-to-C cable connectivity, speed capability, and port compatibility
using laptop ports via Linux sysfs and udev interfaces.
"""

import os
import sys
import subprocess
import time
import tempfile
import shutil
import glob
import argparse


# ─────────────────────────────── helpers ────────────────────────────────────

def run(cmd, capture=True):
    """Run a shell command; return stdout string (stripped) or None on error."""
    try:
        result = subprocess.run(
            cmd, shell=True, capture_output=capture,
            text=True, timeout=10
        )
        return result.stdout.strip() if capture else None
    except Exception:
        return None


def separator(char="─", width=60):
    print(char * width)


def section(title):
    separator()
    print(f"  {title}")
    separator()


# ─────────────────────────────── USB helpers ────────────────────────────────

def list_usb_devices():
    """Return list of dicts describing every USB device from lsusb."""
    raw = run("lsusb")
    if not raw:
        return []
    devices = []
    for line in raw.splitlines():
        # Bus 001 Device 003: ID 05ac:12a8 Apple, Inc. iPhone 5/5C/5S/6/SE
        parts = line.split()
        if len(parts) < 6:
            continue
        try:
            bus = parts[1]
            dev = parts[3].rstrip(":")
            vid_pid = parts[5]
            name = " ".join(parts[6:])
            devices.append({"bus": bus, "dev": dev, "vid_pid": vid_pid, "name": name, "raw": line})
        except IndexError:
            continue
    return devices


def get_sysfs_usb_paths():
    """Return all /sys/bus/usb/devices/* paths that represent real devices."""
    return glob.glob("/sys/bus/usb/devices/*/idVendor")


def read_sysfs(base, attr):
    """Read a sysfs attribute file; return stripped string or ''."""
    path = os.path.join(base, attr)
    try:
        with open(path) as f:
            return f.read().strip()
    except Exception:
        return ""


def sysfs_devices():
    """
    Enumerate USB devices via sysfs for richer info than lsusb.
    Returns list of dicts.
    """
    devices = []
    for vendor_path in get_sysfs_usb_paths():
        base = os.path.dirname(vendor_path)
        d = {
            "path":        base,
            "port":        os.path.basename(base),
            "vendor_id":   read_sysfs(base, "idVendor"),
            "product_id":  read_sysfs(base, "idProduct"),
            "manufacturer": read_sysfs(base, "manufacturer"),
            "product":     read_sysfs(base, "product"),
            "serial":      read_sysfs(base, "serial"),
            "speed":       read_sysfs(base, "speed"),           # Mbps
            "version":     read_sysfs(base, "version"),         # USB spec e.g. "3.10"
            "bMaxPower":   read_sysfs(base, "bMaxPower"),
            "dev_class":   read_sysfs(base, "bDeviceClass"),
            "rx_lanes":    read_sysfs(base, "rx_lanes"),
            "tx_lanes":    read_sysfs(base, "tx_lanes"),
        }
        devices.append(d)
    return devices


def speed_label(speed_str):
    """Map Mbps string to a human-readable USB generation label."""
    try:
        s = float(speed_str)
    except (ValueError, TypeError):
        return "Unknown"
    if s >= 20000:
        return "USB 3.2 Gen 2×2  (20 Gbps)"
    if s >= 10000:
        return "USB 3.2 Gen 2   (10 Gbps)"
    if s >= 5000:
        return "USB 3.2 Gen 1   (5  Gbps)"
    if s >= 480:
        return "USB 2.0         (480 Mbps)"
    if s >= 12:
        return "USB 1.1         (12  Mbps)"
    if s >= 1.5:
        return "USB 1.0         (1.5 Mbps)"
    return f"{speed_str} Mbps"


def is_usb_hub(dev):
    """Hubs have device class 0x09."""
    return dev.get("dev_class") == "09"


# ─────────────────────────────── port scan ──────────────────────────────────

def scan_ports():
    """
    Walk sysfs to find all host-controller ports and what is plugged in.
    Returns (ports_info, attached_devices)
    """
    # Host controllers are the top-level items: usb1, usb2, …
    hcs = glob.glob("/sys/bus/usb/devices/usb*")
    ports_info = []
    for hc in sorted(hcs):
        speed  = read_sysfs(hc, "speed")
        ver    = read_sysfs(hc, "version")
        name   = read_sysfs(hc, "product") or os.path.basename(hc)
        ports_info.append({
            "hc":      os.path.basename(hc),
            "name":    name,
            "speed":   speed,
            "version": ver,
        })
    return ports_info


# ─────────────────────────────── throughput test ────────────────────────────

def throughput_test(mount_point, size_mb=32):
    """
    Write then read SIZE_MB of random data to/from mount_point.
    Returns (write_mb_s, read_mb_s) or (None, None).
    """
    test_file = os.path.join(mount_point, ".usb_cable_test_tmp")
    data_size  = size_mb * 1024 * 1024

    try:
        # ── WRITE ──
        buf = os.urandom(min(data_size, 4 * 1024 * 1024))  # 4 MB chunks
        t0  = time.monotonic()
        written = 0
        with open(test_file, "wb") as fh:
            while written < data_size:
                chunk = buf[: min(len(buf), data_size - written)]
                fh.write(chunk)
                written += len(chunk)
            fh.flush()
            os.fsync(fh.fileno())
        write_s = time.monotonic() - t0
        write_speed = (data_size / write_s) / (1024 * 1024)

        # ── READ ──
        t0 = time.monotonic()
        with open(test_file, "rb") as fh:
            while fh.read(4 * 1024 * 1024):
                pass
        read_s = time.monotonic() - t0
        read_speed = (data_size / read_s) / (1024 * 1024)

        return write_speed, read_speed

    except Exception as e:
        print(f"    ⚠  Throughput test error: {e}")
        return None, None
    finally:
        try:
            os.remove(test_file)
        except Exception:
            pass


# ─────────────────────────────── report helpers ─────────────────────────────

PASS = "✅"
WARN = "⚠️ "
FAIL = "❌"
INFO = "ℹ️ "


def grade_speed(speed_str):
    """Return (symbol, verdict) for a speed reading."""
    try:
        s = float(speed_str)
    except (ValueError, TypeError):
        return WARN, "Could not determine speed"
    if s >= 5000:
        return PASS, "SuperSpeed (USB 3.x) – cable supports high-speed data"
    if s >= 480:
        return WARN, "Hi-Speed (USB 2.0) – cable may not be USB 3.x capable"
    return FAIL, "Full/Low-Speed – very slow; check cable quality"


def grade_throughput(write_mbs, read_mbs):
    """Grade measured MB/s figures."""
    results = []
    for label, val in [("Write", write_mbs), ("Read", read_mbs)]:
        if val is None:
            results.append(f"  {WARN} {label}: measurement failed")
        elif val >= 100:
            results.append(f"  {PASS} {label}: {val:.1f} MB/s  (excellent)")
        elif val >= 30:
            results.append(f"  {WARN} {label}: {val:.1f} MB/s  (acceptable – may be USB 2.0 speed)")
        else:
            results.append(f"  {FAIL} {label}: {val:.1f} MB/s  (poor – check cable/port)")
    return results


# ─────────────────────────────── main report ────────────────────────────────

def print_host_ports(ports_info):
    section("HOST USB PORTS DETECTED")
    if not ports_info:
        print("  No USB host controllers found.")
        return
    for p in ports_info:
        sym, verdict = grade_speed(p["speed"])
        print(f"  {sym} {p['hc']}  [{p['name']}]")
        print(f"       USB spec : {p['version'].strip()}")
        print(f"       Speed    : {speed_label(p['speed'])}")
        print(f"       {verdict}")
        print()


def print_attached_devices(devs):
    section("USB DEVICES CURRENTLY ATTACHED")
    non_hub = [d for d in devs if not is_usb_hub(d)]
    if not non_hub:
        print("  No non-hub USB devices detected.")
        print(f"  {INFO} Plug your USB A-to-C cable into this machine, attach a")
        print("     storage device or phone to the C end, then re-run the tester.")
        return

    for d in non_hub:
        sym, verdict = grade_speed(d["speed"])
        mfr  = d["manufacturer"] or "Unknown manufacturer"
        prod = d["product"]      or "Unknown device"
        print(f"  {sym} {mfr} – {prod}")
        print(f"       VID:PID  : {d['vendor_id']}:{d['product_id']}")
        print(f"       Port     : {d['port']}")
        print(f"       USB ver  : {d['version'].strip()}")
        print(f"       Speed    : {speed_label(d['speed'])}")
        if d["bMaxPower"]:
            print(f"       Power    : {d['bMaxPower']}")
        if d["rx_lanes"] or d["tx_lanes"]:
            print(f"       Lanes    : RX={d['rx_lanes'] or '?'}, TX={d['tx_lanes'] or '?'}")
        print(f"       → {verdict}")
        print()


def find_usb_storage_mounts(devs):
    """
    Return list of (device_node, mount_point) for USB storage devices.
    """
    mounts = []
    lsblk = run("lsblk -o NAME,TRAN,MOUNTPOINT -J 2>/dev/null")
    if not lsblk:
        return mounts
    import json
    try:
        tree = json.loads(lsblk)
    except Exception:
        return mounts

    def walk(devices_list):
        for blk in devices_list or []:
            if blk.get("tran") == "usb":
                for child in blk.get("children") or []:
                    mp = child.get("mountpoint")
                    if mp:
                        mounts.append((f"/dev/{child['name']}", mp))
            walk(blk.get("children"))

    walk(tree.get("blockdevices", []))
    return mounts


def run_throughput_section(devs, size_mb):
    section("THROUGHPUT TEST  (USB storage devices)")
    storage_mounts = find_usb_storage_mounts(devs)
    if not storage_mounts:
        print(f"  {INFO} No mounted USB storage found – skipping throughput test.")
        print("     Attach a USB flash drive or phone (in MTP/file-transfer mode)")
        print("     to the C end of your cable and re-run with --throughput.")
        return

    for dev_node, mount_point in storage_mounts:
        print(f"  Testing {dev_node} mounted at {mount_point}  ({size_mb} MB) …")
        w, r = throughput_test(mount_point, size_mb)
        for line in grade_throughput(w, r):
            print(line)
        print()


def print_summary(devs, ports_info):
    section("SUMMARY & RECOMMENDATIONS")
    non_hub = [d for d in devs if not is_usb_hub(d)]
    if not non_hub:
        print(f"  {WARN} No device detected through the USB A-to-C cable.")
        print()
        print("  Checklist:")
        print("   □ Is the USB-A end firmly seated in the laptop port?")
        print("   □ Is the USB-C end firmly seated in the target device?")
        print("   □ Try a different laptop USB port.")
        print("   □ Try a known-good cable to rule out a faulty cable.")
        return

    low_speed = [d for d in non_hub if float(d["speed"] or 0) < 5000]
    high_speed = [d for d in non_hub if float(d["speed"] or 0) >= 5000]

    if high_speed:
        print(f"  {PASS} Cable passes: at least one device connected at USB 3.x speed.")
    if low_speed:
        print(f"  {WARN} Some devices negotiated USB 2.0 speed.")
        print("     Possible causes:")
        print("      • Cable is rated USB 2.0 only (not USB 3.x).")
        print("      • Laptop port is USB 2.0 — check port specifications.")
        print("      • Device itself is USB 2.0.")
        print("      • Try the cable in a blue (USB 3.0) or USB-C port.")

    print()
    print("  General tips for USB A-to-C cables:")
    print("   • USB 3.0 A ports are usually colour-coded blue inside.")
    print("   • A USB 3.x A-to-C cable can carry up to 5/10/20 Gbps.")
    print("   • If only USB 2.0 speed is seen, the cable may lack the")
    print("     extra SuperSpeed conductors required for USB 3.x.")
    print("   • For charging, ensure the cable is rated for the wattage")
    print("     you need (USB PD requires a USB-C port, not USB-A).")


# ─────────────────────────────── entry point ────────────────────────────────

def parse_args():
    p = argparse.ArgumentParser(
        description="Test a USB A-to-C cable using your laptop's USB ports."
    )
    p.add_argument(
        "--throughput", action="store_true",
        help="Run a read/write throughput test on any mounted USB storage device."
    )
    p.add_argument(
        "--size", type=int, default=32, metavar="MB",
        help="Size of throughput test data in MB (default: 32)."
    )
    return p.parse_args()


def main():
    args = parse_args()

    print()
    print("╔══════════════════════════════════════════════════╗")
    print("║       USB A-to-C Cable Tester                   ║")
    print("╚══════════════════════════════════════════════════╝")
    print()

    ports_info = scan_ports()
    devs       = sysfs_devices()

    print_host_ports(ports_info)
    print_attached_devices(devs)

    if args.throughput:
        run_throughput_section(devs, args.size)

    print_summary(devs, ports_info)
    separator()
    print()


if __name__ == "__main__":
    main()
