# Phase 2: real transport under `libnidaqmx.so`

Status: **working against real hardware, zero NI code** (2026-12-07).

## Architecture

```
nidaqmx-python (MIT) ──ctypes──> build/libnidaqmx.so
                                    ├─ generated ABI shim (tools/gen_stub.py, 268 symbols)
                                    └─ src/usb6009.c  ← libusb-1.0 (clean-room)
USB-6009 (3923:717b) on the host bus
```

`LIBRENIDAQ_USB=1` switches the shim's AO/AI entry points from canned-success
mode to the real transport. Without the variable behavior is unchanged from
Phase 0 (pure logging shim), so harness tests stay hermetic.

## Wire protocol (all verified from committed captures)

Frame grammar on bulk EP1 OUT/IN, big-endian, verified on every frame of
`reset/ao/ai.pcapng` via `tools/parse_frames.py`:

```
[u16 flags][u16 total_len][u16 total_len-4][payload(total_len-6 B)]
```

- ACK on EP1 IN (12 B frame): payload `01 00 00 00 00 02`.
- AO on-demand write (16 B frame): payload `01 0e 02 21 [chan u16][code u16 BE] 00 00`.
  Codes observed from NI-DAQmx and reproduced byte-exact by librenidaq:
  0 V→`fff7`, 1 V→`0324`, 2.5 V→`07e8`, 5 V→`0fd9`; ao1 4 V→`0c99`.
- AI on-demand read: 16-command template (config, convert programming,
  start/stop, arm `00 14 02 03`, fetch) — the arm command gets **no EP1
  ACK**; the response is the 2-byte ADC code on EP2 IN directly.
- AI timed (2-channel): config template with three parameter words decoded
  by differential comparison:
  - `01 16 02 00 0000 <u32 BE>` = 24 000 000 / sample_rate
    (24 kS/s→1000, 1 kS/s→24000, 100 S/s→240000)
  - `01 0f 02 00 0000 <u16 BE>` = samples per channel
  - `00 12 02 03 0000 <u32 BE>` = stream byte count (n×2 ch×2 B; 10-byte
    payload, 32-bit BE word at payload offset 6 — the continuous arm sends
    0x7fffffff)
  - no ACK on the byte-count frame; then readiness commands, start via the
    `0113 02 03` poll (`01 00 00 00 00 02 0000 0000` running →
    `... 0100 0000` done every 64 ms in NI's driver), samples stream as raw
    16-bit BE interleaved (ai0, ai1, ai0, …) on EP2 IN.

librenidaq replaces NI's 64 ms poll loop with a blocking EP2 read scaled to
the acquisition duration (functionally equivalent for finite reads).

## Live verification (device on host bus, no NI software installed)

`sudo ./build/usb6009_probe` (raw transport + protocol, see
`artifacts/usb6009-win-vm-daqmx/live-probe-output.txt`):

- AO write 0.0 V → ACK, raw code `fff7` (identical to NI's frame)
- AO write 2.5 V → ACK, raw code `07e8` (identical)
- AI on-demand → `0xc77c` (NI-reported floating-input range `c76c..c784`)
- AI timed 1 kS/s × 2 ch × 200 samples → 400 codes, interleaved,
  `c780 c780 c76c c778 …`

Full ABI path (`nidaqmx-python` → `libnidaqmx.so` → libusb → device):
AO write sequence `[0.0, 1.25, 2.5, 3.75]` ACKed frame-by-frame; AI read
sequence returns 8 raw codes
(`artifacts/usb6009-win-vm-daqmx/abi-usb.log`, `live-ai-ondemand-x8.txt`).

## AI volts conversion (empirical, loopback-verified)

With `ao0` jumpered to `ai0`, ao0 was driven through this same transport and
ai0 read back through the captured on-demand template — 11 points, 0–5 V
(`loopback-sweep.txt` in the artifacts directory). Least-squares fit of the
signed raw code:

```
volts = (code - (-16677.86)) / 1571.227
```

Max deviation from the line: 6.4 mV; the full-stack check
(`nidaqmx-python` → shim → device, `loopback-abi.txt`) reads back commanded
AO voltages within ~5 mV (1–5 V; ~17 mV at the 0 V point, dominated by the
AO empirical fit). These are librenidaq's own measured constants — not NI's.
`DAQmxReadAnalogF64` in USB mode applies this fit by default;
`LIBRENIDAQ_AI_RAW=1` returns raw codes instead, `LIBRENIDAQ_AI_SCALE`
replaces the slope. The fit is valid for ai0 with the captured on-demand
template; other channels/ranges were not loopback-verified.

Cross-check: a floating ai0 reads ~-14500 codes → ~1.36 V, matching what
NI-DAQmx reported (~1.4 V) before the VM was shut down.

## Open-time AO quirk (empirical)

The first AO on-demand write issued immediately after interface claim is
ignored by the device (loopback still reads ~0 V); either a >=300 ms settle
after open or a second write makes writes take effect. `nidaq_usb6009_open`
therefore settles 300 ms after claiming the interface. NI's driver masks
the same quirk with its multi-second EEPROM calibration sweep at open.

## Honest limitations (tracked)

1. ~~AI volts conversion unverified~~ **Resolved**: loopback-verified empirical
   fit, max deviation 6.4 mV on ai0 (see "AI volts conversion" above). Not
   yet verified for other channels or AI ranges.
2. **AO volts→code model is an empirical fit** (slope 813.25, offset −9.25
   from the captured pairs; ao1 deviates ~20 codes at 4 V). Per-channel
   factory-cal coefficients are readable from the EEPROM sweep in
   `reset.pcapng` — parsing them is future work.
3. **Timed template is 2-channel only** (that is what was captured);
   1-channel timed config words not yet captured (VM shut down; it can be
   re-created if ever needed).
4. Only on-demand + finite timed AI and on-demand AO are implemented;
   continuous acquisition, counters, DIO are not.
