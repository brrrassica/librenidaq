---
title: librenidaq
---

# librenidaq

**Clean-room, open-source reimplementation of the NI-DAQmx C API for the NI
USB-6009.** No NI software required: no runtime, no drivers, no kernel
modules. Your DAQmx code runs through a libusb-based stack whose device
grammar was reverse-engineered purely from observed USB traffic, and is
byte-identical to NI's for everything implemented.

The name is layered on purpose: **libre** + **lib** + **re** (reverse
engineering), and also "lib re-NIDAQ".

```
C programs  ·  nidaqmx-python  ·  omariglol (planned)
        │  the NI-DAQmx C ABI (268 symbols)
        ▼
libnidaqmx.so ── libusb-1.0 ──► NI USB-6009
```

## What it can do today

- **Analog output** (ao0/ao1, on-demand): NI-matching DAC codes, verified
  byte-for-byte.
- **Analog input** (ai0, on-demand and 1–2-channel finite timed):
  returns volts, loopback-verified to ~6 mV.
- **Digital I/O** on `port0` (12 lines): reads, writes, direction
  switching, digital start trigger on PFI0.
- **Counter** (`ctr0`): edge counting on PFI0.
- **NI-compatible validation surfaces**: ranges, trigger sources, counter
  refusals, with the same error codes and zero bus traffic.
- The full 268-symbol ABI is exported; everything else is served canned
  or honestly refused.

Round-by-round status with wire evidence: the
[parity tracker](technical/parity.md).

## Quick start

```sh
git clone https://github.com/brrrassica/librenidaq && cd librenidaq
make                                        # builds build/libnidaqmx.so
LIBRENIDAQ_USB=1 LD_LIBRARY_PATH=build ./your-daqmx-program
```

Python users get `nidaqmx-python` working with a two-line
`find_library` override; see [Getting started](guide/getting-started.md)
and [Using with Python](guide/python.md).

## Documentation

<div class="grid cards" markdown>

- **[Getting started](guide/getting-started.md)**  
  Build, first program, the `LIBRENIDAQ_USB` switch.
- **[Device guide](guide/hardware.md)**  
  What the USB-6009 can and cannot do here, quirks included.
- **[Supported API surface](guide/api-support.md)**  
  Which calls are real, which are canned, which refuse.
- **[Troubleshooting](guide/troubleshooting.md)**  
  Permissions, busy devices, error codes.
- **[Wire protocol](technical/wire-protocol.md)**  
  The reverse-engineered frame grammar and conversions.
- **[omariglol integration plan](technical/integration-omariglol.md)**  
  How the USB-6009 becomes driveable from omariglol.

</div>

## Design rules

1. Target the **C ABI**, not any vendor Python layer. `nidaqmx-python` is
   only the oracle.
2. Stay clean-room: public headers, public docs, and observed USB traffic
   only; no disassembly of NI binaries.
3. Preserve NI flash contents before any firmware work. Dump first, erase
   last.
4. Keep the main QAM HIL lab independent of this project.

## License

MIT; see [LICENSE](https://github.com/brrrassica/librenidaq/blob/master/LICENSE).

## Status

Open source, no NI code or headers involved. The device grammar is
verified against nine rounds of committed captures; known limitations
(other AI channels, AO cal parsing, continuous acquisition) are tracked
honestly in the [parity tracker](technical/parity.md) and the
[device guide](guide/hardware.md#what-is-not-supported-here).
