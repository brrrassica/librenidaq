#!/usr/bin/env python3
"""Round-10 conformance oracle for the omariglol Rust daq backend.

Drives a fixed analog-output sequence through the librenidaq C shim
(real USB transport, LIBRENIDAQ_USB=1) and prints the actions with their
expected wire frames as JSON, so the Rust port
(omariglol-core/src/daq/usb6009.rs) can be byte-matched against
librenidaq's captured grammar on the same hardware.

The expected frames use the committed round-2 grammar
(docs/technical/wire-protocol.md):

    [u16 flags=1][u16 total][u16 total-4] + payload, big-endian
    AO write payload: 01 0e 02 21 [chan u16 BE][code u16 BE] 00 00
    volts->code:      code = 813.25*V - 9.25 (round half away from zero)

The live byte-match run captures both sides under usbmon and diffs the
OUT/ACK payloads byte-for-byte; this script's JSON is the label sheet.

Usage: python3 tools/conformance.py [--json PATH]
"""
import ctypes
import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("LIBRENIDAQ_USB", "1")

# Fixed sequence (ao0 loopback wiring: ao0->ai0 jumper stays in place).
SEQUENCE = [("ao0", 0.0), ("ao0", 1.25), ("ao0", 2.5), ("ao0", 3.75),
            ("ao0", 5.0), ("ao1", 4.0)]

SLOPE, OFFSET = 813.25, -9.25
DAQMX_VAL_VOLTS = 13971
DAQMX_VAL_GROUP_BY_CHANNEL = 0

def ao_code(volts):
    c = SLOPE * volts + OFFSET
    c = max(-32768.0, min(32767.0, c))
    return int(c - 0.5 if c < 0 else c + 0.5) & 0xFFFF

def frame_hex(payload):
    total = 6 + len(payload)
    head = bytes([0x00, 0x01]) + total.to_bytes(2, "big") + \
        (total - 4).to_bytes(2, "big")
    return (head + bytes(payload)).hex()

def ao_payload(chan, code):
    return bytes([0x01, 0x0e, 0x02, 0x21, 0x00, chan,
                  (code >> 8) & 0xFF, code & 0xFF, 0x00, 0x00])

def main():
    args = [a for a in sys.argv[1:] if a != "--json"]
    lib = ctypes.CDLL(os.path.join(REPO, "build", "libnidaqmx.so"))
    lib.DAQmxCreateTask.argtypes = [ctypes.c_char_p,
                                    ctypes.POINTER(ctypes.c_void_p)]
    lib.DAQmxCreateAOVoltageChan.argtypes = [
        ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p,
        ctypes.c_double, ctypes.c_double, ctypes.c_int32, ctypes.c_char_p]
    lib.DAQmxWriteAnalogF64.argtypes = [
        ctypes.c_void_p, ctypes.c_int32, ctypes.c_bool, ctypes.c_double,
        ctypes.c_int32, ctypes.POINTER(ctypes.c_double),
        ctypes.POINTER(ctypes.c_int32), ctypes.POINTER(ctypes.c_char_p)]
    lib.DAQmxClearTask.argtypes = [ctypes.c_void_p]

    actions = []
    for name, volts in SEQUENCE:
        chan = int(name[2])
        code = ao_code(volts)
        # One task per physical channel: writes route through the task's
        # channels, so a single-channel task is the unambiguous way to
        # target ao1 (and matches how round-2's captures were produced).
        task = ctypes.c_void_p()
        rc = lib.DAQmxCreateTask(b"", ctypes.byref(task))
        assert rc == 0, f"CreateTask -> {rc}"
        rc = lib.DAQmxCreateAOVoltageChan(task, f"Dev1/{name}".encode(), b"",
                                          0.0, 5.0, DAQMX_VAL_VOLTS, b"")
        assert rc == 0, f"CreateAOVoltageChan({name}) -> {rc}"
        value = ctypes.c_double(volts)
        written = ctypes.c_int32()
        rc = lib.DAQmxWriteAnalogF64(
            task, 1, True, 10.0, DAQMX_VAL_GROUP_BY_CHANNEL,
            ctypes.byref(value), ctypes.byref(written), None)
        lib.DAQmxClearTask(task)
        ok = rc == 0 and written.value == 1
        actions.append({
            "op": "ao_write", "channel": name, "volts": volts,
            "dac_code": f"0x{code:04x}", "dac_code_int": code,
            "frame": frame_hex(ao_payload(chan, code)),
            "shim_rc": rc, "written": written.value, "ok": ok,
        })
        if not ok:
            print(f"FAIL: {name} {volts} V -> rc {rc}, written {written.value}",
                  file=sys.stderr)
    lib.DAQmxClearTask(task)

    out = {
        "source": "librenidaq tools/conformance.py (round-10 oracle)",
        "grammar": "[u16 flags=1][u16 total][u16 total-4][payload] big-endian",
        "model": "code = 813.25*V - 9.25, round half away from zero",
        "actions": actions,
    }
    text = json.dumps(out, indent=2)
    for path in args:
        with open(path, "w") as fh:
            fh.write(text + "\n")
    print(text)
    return 0 if all(a["ok"] for a in actions) else 1

if __name__ == "__main__":
    raise SystemExit(main())
