#!/usr/bin/env python3
"""Extract and structurally analyze USB-6009 bulk frames from usbmon pcaps.

Clean-room protocol analysis: operates purely on the committed tshark captures
in artifacts/usb6009-win-vm-daqmx/. No NI code or disassembly involved.

Usage: tshark must be available with root rights to read the pcaps; run via
  tools/parse_frames.py            # analyze all pcaps, print framing summary
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ART = Path(__file__).resolve().parents[1] / "artifacts" / "usb6009-win-vm-daqmx"


def frames(pcap: str) -> list[tuple[int, int, int, bytes]]:
    """Return (frame#, endpoint, data_len, data) for bulk frames to/from dev 7."""
    cmd = [
        "tshark", "-r", str(ART / pcap),
        "-Y", "usb.device_address==7 && usb.transfer_type==3 && usb.capdata",
        "-T", "fields", "-E", "separator=|",
        "-e", "frame.number", "-e", "usb.endpoint_address",
        "-e", "usb.data_len", "-e", "usb.capdata",
    ]
    out = []
    r = subprocess.run(cmd, capture_output=True, text=True)
    for line in r.stdout.splitlines():
        parts = line.split("|")
        if len(parts) != 4:
            continue
        num, ep, ln, hexdata = parts
        if not hexdata:
            continue
        out.append((int(num), int(ep, 0), int(ln), bytes.fromhex(hexdata)))
    return out


def h(b: bytes) -> str:
    return b.hex()


def analyze(pcap: str) -> None:
    fr = frames(pcap)
    print(f"== {pcap}: {len(fr)} bulk frames")
    # Frame length histogram
    hist: dict[tuple[int, int], int] = {}
    for _, ep, ln, _ in fr:
        hist[(ep, ln)] = hist.get((ep, ln), 0) + 1
    for (ep, ln), n in sorted(hist.items()):
        print(f"  ep 0x{ep:02x} len {ln:4d} x {n}")
    # Check length-prefix hypothesis: first u32 == frame length? Or offsets.
    print("  -- header field check (first 8 bytes of unique OUT/IN shapes) --")
    seen = set()
    for _, ep, ln, data in fr:
        if (ep, ln) in seen or ln < 8:
            continue
        seen.add((ep, ln))
        import struct
        u32le = struct.unpack("<I", data[:4])[0]
        u32be = struct.unpack(">I", data[:4])[0]
        u16a = struct.unpack("<H", data[4:6])[0]
        u16b = struct.unpack("<H", data[6:8])[0]
        print(f"  ep 0x{ep:02x} len {ln:4d} hdr={h(data[:8])} "
              f"u32le={u32le} u32be={u32be} u16@4={u16a} u16@6={u16b}")


if __name__ == "__main__":
    for pcap in ("reset.pcapng", "ao.pcapng", "ai.pcapng"):
        analyze(pcap)
