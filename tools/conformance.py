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
       python3 tools/conformance.py --ai N [--json PATH]
       python3 tools/conformance.py --dio [--json PATH]
       python3 tools/conformance.py --counter N [--json PATH]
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

# AI on-demand gate: the ao0 level the reads should land on, and how many.
AI_SETPOINT = 2.5
AI_READS_DEFAULT = 3

# DIO gate: fixed port0 sequence. Every port line is kept an output while
# reading, so the read-back value is the driven value (deterministic).
DIO_SEQUENCE = [("set_dir", 0xFF), ("write", 0x0F), ("read", None),
                ("write", 0xA5), ("read", None), ("set_dir", 0xF0)]

# Counter gate: scalar ctr0 reads taken between start and stop. PFI0 is
# unwired, so the counts themselves are not a gate - only the frames are.
CI_READS_DEFAULT = 3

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


# AI on-demand template, verbatim from src/usb6009.c
# (nidaq_usb6009_ai_on_demand_raw; captured in ai.pcapng). 16 OUT frames per
# read: 5 config + 6 mid + ARM + 4 post. The ARM frame gets no EP1 ACK —
# its response is the 2-byte ADC result on EP2 IN.
AI_PRE = [
    bytes([0x01, 0x0f, 0x02, 0x02, 0x00, 0x00, 0x00, 0x04, 0x00, 0x00]),
    bytes([0x01, 0x0e, 0x02, 0x02, 0x00, 0x00, 0x00, 0x03, 0x02, 0x00]),
    bytes([0x01, 0x10, 0x02, 0x02, 0x00, 0x00, 0x00, 0x00, 0x27, 0x10,
           0xff, 0xff, 0xd8, 0xf0, 0xfd, 0xfd, 0x00, 0x04, 0x00, 0x00,
           0x00, 0x00]),
    bytes([0x01, 0x0e, 0x02, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00]),
    bytes([0x01, 0x0f, 0x02, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x01]),
]
AI_MID = [
    bytes([0x01, 0x13, 0x02, 0x00, 0x00, 0x00]),
    bytes([0x01, 0x15, 0x02, 0x00, 0x00, 0x00]),
    bytes([0x01, 0x18, 0x02, 0x00, 0x00, 0x00]),
    bytes([0x01, 0x0f, 0x02, 0x03, 0x00, 0x00]),
    bytes([0x01, 0x09, 0x02, 0x03, 0x00, 0x00]),
    bytes([0x01, 0x09, 0x02, 0x00, 0x00, 0x00]),
]
AI_ARM = bytes([0x00, 0x14, 0x02, 0x03, 0x00, 0x00, 0x00, 0x00, 0x00, 0x01])
AI_POST = [
    bytes([0x01, 0x0b, 0x02, 0x00, 0x00, 0x00]),
    bytes([0x01, 0x0c, 0x02, 0x00, 0x00, 0x00]),
    bytes([0x01, 0x0c, 0x02, 0x03, 0x00, 0x00]),
    bytes([0x01, 0x0d, 0x02, 0x00, 0x00, 0x00]),
]

ACK = bytes([0x01, 0x00, 0x00, 0x00, 0x00, 0x02])


def ai_expected_frames():
    """The ordered EP1/EP2 traffic shape of one on-demand AI read."""
    frames = []
    for payload in AI_PRE + AI_MID:
        frames.append({"ep": "0x01", "hex": frame_hex(payload)})
        frames.append({"ep": "0x81", "hex": frame_hex(ACK)})
    frames.append({"ep": "0x01", "hex": frame_hex(AI_ARM)})
    frames.append({"ep": "0x82", "result": "2-byte ADC code (run-specific)"})
    for payload in AI_POST:
        frames.append({"ep": "0x01", "hex": frame_hex(payload)})
        frames.append({"ep": "0x81", "hex": frame_hex(ACK)})
    return frames


def run_ai(n_reads, json_paths):
    """AI mode: set ao0 to the loopback setpoint through this same shim,
    then take n_reads on-demand readings through the shim's AI path."""
    lib = ctypes.CDLL(os.path.join(REPO, "build", "libnidaqmx.so"))
    dev = ctypes.c_void_p()
    rc = lib.nidaq_usb6009_open(ctypes.byref(dev))
    assert rc == 0, f"nidaq_usb6009_open -> {rc}"
    try:
        # Hold the loopback at the setpoint (shim's own AO path).
        code_out = ctypes.c_uint16()
        rc = lib.nidaq_usb6009_ao_write(dev, 0, ctypes.c_double(AI_SETPOINT),
                                        ctypes.byref(code_out))
        assert rc == 0, f"ao_write -> {rc}"

        lib.nidaq_usb6009_ai_on_demand_volts.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(ctypes.c_double)]
        actions = []
        all_ok = True
        for i in range(n_reads):
            volts = ctypes.c_double()
            rc = lib.nidaq_usb6009_ai_on_demand_volts(dev, ctypes.byref(volts))
            ok = rc == 0
            all_ok = all_ok and ok
            actions.append({
                "op": "ai_read", "index": i, "volts": round(volts.value, 4),
                "shim_rc": rc, "ok": ok,
                "frame_shape": ai_expected_frames(),
            })
            if not ok:
                print(f"FAIL: ai read {i} -> rc {rc}", file=sys.stderr)
    finally:
        lib.nidaq_usb6009_close(dev)

    out = {
        "source": "librenidaq tools/conformance.py (round-11 AI oracle)",
        "mode": "ai_on_demand",
        "setpoint": AI_SETPOINT,
        "grammar": ("[u16 flags=1][u16 total][u16 total-4][payload] big-endian; "
                    "16 OUT frames per read (5 cfg + 6 mid + ARM + 4 post), "
                    "ARM unACKed, result = 2 raw bytes on EP2 IN"),
        "actions": actions,
    }
    text = json.dumps(out, indent=2)
    for path in json_paths:
        with open(path, "w") as fh:
            fh.write(text + "\n")
    print(text)
    return 0 if all_ok else 1


# DIO port primitives: captured forms (dio.pcapng frames 1616-1658).
def dio_expected_frames(op, arg):
    """The EP1 traffic shape of one DIO primitive (payloads, not headers)."""
    if op == "set_dir":
        out = bytes([0x01, 0x12, 0x02, 0x10, 0x00, 0x00, 0x00, 0x04,
                     arg, 0x00, 0x00, 0x04, 0x00, 0x00])
        return [{"ep": "0x01", "hex": frame_hex(out)},
                {"ep": "0x81", "hex": frame_hex(ACK)}]
    if op == "write":
        out = bytes([0x01, 0x0f, 0x02, 0x10, 0x00, 0x00, 0x00, 0x03,
                     0x00, 0x00, 0x03, arg, 0x00, 0x00])
        return [{"ep": "0x01", "hex": frame_hex(out)},
                {"ep": "0x81", "hex": frame_hex(ACK)}]
    # read: request is 10 B; the ACK is the extended 10-B form carrying the
    # whole-port value at byte 8 (line masking is host-side).
    out = bytes([0x01, 0x0e, 0x02, 0x10, 0x00, 0x00, 0x00, 0x03, 0x00, 0x00])
    ext = bytes([0x01, 0x00, 0x00, 0x00, 0x00, 0x02, 0x00, 0x03, arg, 0x00])
    return [{"ep": "0x01", "hex": frame_hex(out)},
            {"ep": "0x81", "hex": frame_hex(ext),
             "note": "extended ACK; byte 8 = port value"}]


def run_dio(json_paths):
    """DIO mode: drive the fixed port0 sequence through the shim's DIO
    primitives. Reads happen while all lines are outputs, so the value the
    shim reads back is the value it drove."""
    lib = ctypes.CDLL(os.path.join(REPO, "build", "libnidaqmx.so"))
    lib.nidaq_usb6009_dio_set_dir.argtypes = [ctypes.c_void_p, ctypes.c_uint8]
    lib.nidaq_usb6009_dio_write_port.argtypes = [ctypes.c_void_p, ctypes.c_uint8]
    lib.nidaq_usb6009_dio_read_port.argtypes = [ctypes.c_void_p,
                                               ctypes.POINTER(ctypes.c_uint8)]
    dev = ctypes.c_void_p()
    rc = lib.nidaq_usb6009_open(ctypes.byref(dev))
    assert rc == 0, f"nidaq_usb6009_open -> {rc}"
    actions = []
    all_ok = True
    driven = None
    try:
        for op, arg in DIO_SEQUENCE:
            if op == "set_dir":
                rc = lib.nidaq_usb6009_dio_set_dir(dev, arg)
                ok = rc == 0
                actions.append({"op": op, "mask": arg, "shim_rc": rc, "ok": ok,
                                "frame_shape": dio_expected_frames(op, arg)})
            elif op == "write":
                rc = lib.nidaq_usb6009_dio_write_port(dev, arg)
                driven = arg
                ok = rc == 0
                actions.append({"op": op, "value": arg, "shim_rc": rc, "ok": ok,
                                "frame_shape": dio_expected_frames(op, arg)})
            else:
                value = ctypes.c_uint8()
                rc = lib.nidaq_usb6009_dio_read_port(dev, ctypes.byref(value))
                ok = rc == 0 and (driven is None or value.value == driven)
                actions.append({"op": op, "value": value.value,
                                "expected": driven, "shim_rc": rc, "ok": ok,
                                "frame_shape": dio_expected_frames(op, value.value)})
            all_ok = all_ok and ok
            if not ok:
                print(f"FAIL: dio {op} {arg} -> rc {rc}", file=sys.stderr)
    finally:
        lib.nidaq_usb6009_close(dev)

    out = {
        "source": "librenidaq tools/conformance.py (round-12 DIO oracle)",
        "mode": "dio_port0",
        "grammar": ("[u16 flags=1][u16 total][u16 total-4][payload] big-endian; "
                    "read ACK is the extended form 01 00 00 00 00 02 00 03 <V8> 00"),
        "actions": actions,
    }
    text = json.dumps(out, indent=2)
    for path in json_paths:
        with open(path, "w") as fh:
            fh.write(text + "\n")
    print(text)
    return 0 if all_ok else 1


# Counter input primitives: captured forms (ci.pcapng frames 343-435).
def ci_expected_frames(op):
    """The EP1 traffic shape of one counter primitive."""
    if op == "start":
        arm = bytes([0x01, 0x0f, 0x02, 0x20, 0, 0, 0, 0, 0, 0])
        go = bytes([0x01, 0x09, 0x02, 0x20, 0, 0])
        return [{"ep": "0x01", "hex": frame_hex(arm)},
                {"ep": "0x81", "hex": frame_hex(ACK)},
                {"ep": "0x01", "hex": frame_hex(go)},
                {"ep": "0x81", "hex": frame_hex(ACK)}]
    if op == "read":
        req = bytes([0x01, 0x0e, 0x02, 0x20, 0, 0])
        return [{"ep": "0x01", "hex": frame_hex(req)},
                {"ep": "0x81",
                 "note": "extended ACK: 01 00 00 00 00 02 + 32-bit count "
                         "(little-endian) at bytes 6..9 (runtime value)"}]
    stop = bytes([0x01, 0x0c, 0x02, 0x20, 0, 0])
    return [{"ep": "0x01", "hex": frame_hex(stop)},
            {"ep": "0x81", "hex": frame_hex(ACK)}]


def run_counter(n_reads, json_paths):
    """Counter mode: start ctr0, take n_reads scalar counts, stop."""
    lib = ctypes.CDLL(os.path.join(REPO, "build", "libnidaqmx.so"))
    lib.nidaq_usb6009_ci_start.argtypes = [ctypes.c_void_p]
    lib.nidaq_usb6009_ci_read_count.argtypes = [ctypes.c_void_p,
                                               ctypes.POINTER(ctypes.c_uint32)]
    lib.nidaq_usb6009_ci_stop.argtypes = [ctypes.c_void_p]
    dev = ctypes.c_void_p()
    rc = lib.nidaq_usb6009_open(ctypes.byref(dev))
    assert rc == 0, f"nidaq_usb6009_open -> {rc}"
    actions = []
    all_ok = True
    try:
        rc = lib.nidaq_usb6009_ci_start(dev)
        actions.append({"op": "ci_start", "shim_rc": rc, "ok": rc == 0,
                        "frame_shape": ci_expected_frames("start")})
        all_ok = all_ok and rc == 0
        for i in range(n_reads):
            count = ctypes.c_uint32()
            rc = lib.nidaq_usb6009_ci_read_count(dev, ctypes.byref(count))
            actions.append({"op": "ci_read", "index": i, "count": count.value,
                            "shim_rc": rc, "ok": rc == 0,
                            "frame_shape": ci_expected_frames("read")})
            all_ok = all_ok and rc == 0
        rc = lib.nidaq_usb6009_ci_stop(dev)
        actions.append({"op": "ci_stop", "shim_rc": rc, "ok": rc == 0,
                        "frame_shape": ci_expected_frames("stop")})
        all_ok = all_ok and rc == 0
    finally:
        lib.nidaq_usb6009_close(dev)

    out = {
        "source": "librenidaq tools/conformance.py (round-13 counter oracle)",
        "mode": "counter_ctr0",
        "grammar": ("[u16 flags=1][u16 total][u16 total-4][payload] big-endian; "
                    "start = arm 01 0f 02 20 + go 01 09 02 20; each read is "
                    "01 0e 02 20 -> extended ACK with the 32-bit count "
                    "little-endian at bytes 6..9; stop = 01 0c 02 20"),
        "note": "PFI0 is unwired: counts are not a gate, only the frames are",
        "actions": actions,
    }
    text = json.dumps(out, indent=2)
    for path in json_paths:
        with open(path, "w") as fh:
            fh.write(text + "\n")
    print(text)
    return 0 if all_ok else 1


def main():
    argv = sys.argv[1:]
    if "--ai" in argv:
        i = argv.index("--ai")
        n_reads = int(argv[i + 1]) if i + 1 < len(argv) and argv[i + 1].isdigit() \
            else AI_READS_DEFAULT
        rest = [a for j, a in enumerate(argv)
                if j not in (i, i + 1) and a != "--json"]
        return run_ai(n_reads, rest)
    if "--dio" in argv:
        rest = [a for a in argv if a not in ("--dio", "--json")]
        return run_dio(rest)
    if "--counter" in argv:
        i = argv.index("--counter")
        n_reads = int(argv[i + 1]) if i + 1 < len(argv) and argv[i + 1].isdigit() \
            else CI_READS_DEFAULT
        rest = [a for j, a in enumerate(argv)
                if j not in (i, i + 1) and a != "--json"]
        return run_counter(n_reads, rest)
    args = [a for a in argv if a != "--json"]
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
