# omariglol integration plan

[omariglol](https://github.com/brrrassica/omariglol) is a Rust/Tauri
SCPI/LXI instrument tool (CLI + GUI + Omarchy shell plugin over a
`omariglol-core` protocol core, with a Python scripting frontend). The
USB-6009 is *not* an SCPI instrument, so it does not fit omariglol's
existing VXI-11 / raw-TCP / USBTMC transports — it needs a first-class
**DAQ backend** in the core, driven by librenidaq.

Decision (2026-12): **Rust core backend first**, with the Python scripting
surface and GUI/plugin surfaces following on top of it.

## How it fits omariglol's architecture

omariglol's core has two extension points that map cleanly:

1. `Transport` enum + `Target` in `crates/omariglol-core/src/device.rs` —
   where a connection type is declared and dialed (`Vxi11`, `Raw`, `Usb`).
2. `crates/omariglol-core/src/usb/` — already a feature-gated libusb layer
   (`rusb` backend behind `UsbHandle`), used by the USBTMC driver.

librenidaq's raw transport (`src/usb6009.c`) is plain libusb-1.0, so the
Rust side reuses the *same libusb context* instead of dlopening
`libnidaqmx.so` — no C FFI, no SONAME conflicts, and omariglol's existing
udev/permission plumbing works unchanged. The frame grammar
(`[u16 flags][u16 total][u16 total-4][payload]`, big-endian) and the AO/AI
command templates move to Rust; librenidaq remains the C/Python-facing
ABI-compatible library and the reference implementation the Rust port is
diffed against.

## Changes in librenidaq

1. **Extract a documented transport API** from `src/usb6009.c` into
   `src/usb6009.h` (it already holds most of it): open/claim, AO write,
   AI on-demand read, timed-arm/poll/fetch, digital port ops, counter
   read — with the settle quirk and volts/code conversion constants
   exported or documented, so the Rust port has a single spec to follow
   ([wire protocol](wire-protocol.md) stays the narrative reference).
2. **A conformance script** (`tools/conformance.py` or extend a round
   harness) that exercises each primitive against the real device and
   prints machine-comparable output, so the Rust backend can be validated
   side-by-side on the same hardware (both cannot hold the device at
   once; run sequentially).
3. **Shared device knowledge**: the discovered device facts (ranges,
   trigger rules, counter constraints) live in
   [hardware guide](../guide/hardware.md) + [parity
   tracker](parity.md); the Rust side implements exactly that matrix.

## Changes in omariglol

All in `~/projects/omariglol`, feature-gated like the existing `usb`
feature:

1. **Core — new module `crates/omariglol-core/src/daq/`** behind a `daq`
   cargo feature:
   - `usb6009.rs` — the librenidaq frame grammar ported to Rust on top of
     the existing `rusb` `UsbHandle`: open + 300 ms settle, EEPROM/config
     read skip, AO on-demand write (codes = 813.25·V − 9.25 per-channel
     model), AI on-demand read + volts fit, finite timed acquisition
     (divisor 24 MHz/rate, 1–2 ch template), digital port read/write,
     counter read.
   - `task.rs` — the small task/channel state machine (create/commit
     rules, range envelopes, lazy AO range enforcement, refusals) matching
     [hardware guide](https://github.com/brrrassica/librenidaq/blob/master/docs/guide/hardware.md).
   - NI-compatible error codes surfaced through omariglol's `Error` type.
2. **`Transport::Daq` + `Target::Daq { serial }`** in `device.rs`, and
   `Session::open` dispatch in `transport/mod.rs` to the new module.
3. **Discovery**: `discovery.rs` learns to list USB-6009 devices
   (`3923:717b`) alongside USBTMC instruments, reporting serial + a
   friendly name, so the GUI/plugin see the DAQ as just another device.
4. **Driver layer** (`driver.rs`): a `Usb6009Driver` presenting the same
   primitive surface the SCPI drivers present (identity, read/write
   value, acquire, set analog out, count edges) so the GUI timeline,
   `measure`, and `waveform` modules can consume DAQ data without special
   cases.
5. **Scripting**: `omariglol-script` gains `omariglol.connect_daq(serial)`
   returning a handle with `read_ai`, `write_ao`, `read_di`, `write_do`,
   `count_edges`, `acquire` — matching the core driver above.
6. **Packaging**: `scripts/99-omariglol-usb.rules` adds `3923:717b`; the
   doctor script learns the check.
7. **GUI/plugin** (later): the Tauri app and the Omarchy bar widget treat
   the DAQ as a device row; only the driver surface needs to exist first.

## Sequencing

| Phase | Content | Gate |
|---|---|---|
| 1 | Core `daq` module + `Transport::Daq` + AO/AI on-demand behind the feature | Rust primitives byte-match librenidaq's frames on the same actions |
| 2 | Timed acquisition + digital + counter in Rust | conformance script parity |
| 3 | Discovery + driver + scripting bindings | device shows up in `omariglol discover` |
| 4 | GUI/plugin surfaces, packaging/doctor | — |

**Status (2026-12-11): phase 1 shipped for AO, AI, DIO and counter on demand.**
The
AO port landed in round 10; round 11 added the AI on-demand port
(`ai_read_raw` / `ai_read_volts` / `ai_volts_from_code`, CLI
`riglol daq read`), gated by `tools/conformance.py --ai N`: 95 EP1
frames byte-identical across the two backends, EP2 ADC codes within
loopback noise. The AI template's ARM frame (`00 14 02 03`) gets no
EP1 ACK — its response is the 2-byte ADC result itself on EP2 IN,
exactly as captured. Round 12 added the digital port
(`dio_read_port` / `dio_write_port` / `dio_set_dir`, CLI
`riglol daq dio read|write|dir`), gated by `tools/conformance.py
--dio`: 12 EP1 frames byte-identical, including the extended read ACK
carrying the port value. Round 13 added the counter
(`ci_start` / `ci_read_count` / `ci_stop`, CLI `riglol daq count`),
gated by `tools/conformance.py --counter N`: 12 EP1 frames
byte-identical, count ACKs included (PFI0 is unwired, so nonzero
counts are not gated). The shipped form still differs from the original
plan in one respect: rather than adding a
`Transport::Daq` variant to the SCPI `Target`/`Session` machinery, the DAQ
backend stands beside it (`crates/omariglol-core/src/daq/` + `riglol daq`
CLI commands) — the USB-6009 is not an SCPI instrument, and forcing it
through `Target { address: IpAddr }` would have been a lie. The
discovery/driver/scripting layers are the remaining phase-1/2 work.

The byte-match gates keep the clean-room rule intact: nothing enters the
Rust core that was not already proven by committed librenidaq captures.
