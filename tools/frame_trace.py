#!/usr/bin/env python3
"""Dump a chronological command/response trace of USB-6009 bulk frames.

Complements parse_frames.py: prints every frame in order with decoded header
and payload hex, suitable for deriving the command grammar in docs.

Usage: python3 tools/frame_trace.py [pcap ...]
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from parse_frames import ART, frames  # noqa: E402


def decode(data: bytes) -> str:
    if len(data) < 6:
        return "short"
    flags = int.from_bytes(data[0:2], "big")
    total = int.from_bytes(data[2:4], "big")
    len2 = int.from_bytes(data[4:6], "big")
    ok = total == len(data) and len2 == total - 4
    return (f"flags={flags} total={total} len2={len2} {'OK' if ok else 'MISMATCH'} "
            f"payload={data[6:].hex()}")


if __name__ == "__main__":
    pcaps = sys.argv[1:] or ["reset.pcapng", "ao.pcapng", "ai.pcapng"]
    for pcap in pcaps:
        print(f"===== {pcap} =====")
        for num, ep, ln, data in frames(pcap):
            d = "OUT" if ep & 0x80 == 0 else "IN "
            print(f"#{num:4d} EP{ep:02x} {d} len={ln:4d} {decode(data)}")
