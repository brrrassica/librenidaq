# librenidaq

**Clean-room, open-source reimplementation of the NI-DAQmx C API for the NI
USB-6009.** No NI software required — your DAQmx code runs through a
libusb-based stack whose device grammar was learned purely from observed
USB traffic and is byte-identical to NI's for everything implemented.

```
C programs  ·  nidaqmx-python  ·  omariglol (planned)
        │  the NI-DAQmx C ABI (268 symbols)
        ▼
libnidaqmx.so ── libusb-1.0 ──► NI USB-6009
```

## What it can do today

- **Analog output** (ao0/ao1, on-demand) with NI-matching DAC codes.
- **Analog input** (ai0 on-demand; 1–2-channel finite timed) returning
  volts, loopback-verified.
- **Digital I/O** on `port0` (12 lines), digital start trigger on PFI0.
- **Counter** `ctr0` edge counting on PFI0.
- NI-compatible validation surfaces (ranges, trigger sources, refusals)
  with zero bus traffic, and the full 268-symbol ABI exported (the rest
  served canned or honestly refused).

## Quick start

```sh
git clone https://github.com/brrrassica/librenidaq && cd librenidaq
make                                        # builds build/libnidaqmx.so
LIBRENIDAQ_USB=1 LD_LIBRARY_PATH=build ./your-daqmx-program
```

Python: `pip install nidaqmx`, then point it at `build/libnidaqmx.so`
with a two-line `ctypes.util.find_library` override — see
[Using with Python](docs/guide/python.md).

## Documentation

The full user guide lives in the [documentation site](https://brrrassica.github.io/librenidaq/)
(built from [`docs/`](docs/) via mkDocs):

| | |
|---|---|
| [Getting started](docs/guide/getting-started.md) | build, first program, `LIBRENIDAQ_USB` |
| [Using with Python](docs/guide/python.md) | `nidaqmx-python` setup, environment variables |
| [Using from C](docs/guide/c.md) | linking, SONAME notes, raw transport |
| [Device guide (USB-6009)](docs/guide/hardware.md) | capabilities, quirks, wiring |
| [Supported API surface](docs/guide/api-support.md) | real / state / canned tiers |
| [Troubleshooting](docs/guide/troubleshooting.md) | permissions, busy device, error codes |

Technical reference: [wire protocol](docs/technical/wire-protocol.md),
[parity tracker](docs/technical/parity.md) (round-by-round status with
wire evidence), [capture evidence](docs/technical/captures.md),
[reverse-engineering approach](docs/technical/approach.md),
[C8051F320 firmware programming](docs/technical/programming.md), and the
[omariglol integration plan](docs/technical/integration-omariglol.md).

## Design rules

1. Target the **C ABI**, not any vendor Python layer. `nidaqmx-python` is
   only the oracle.
2. Stay clean-room: public headers, public docs, and observed USB traffic
   only — no disassembly of NI binaries.
3. Preserve NI flash contents before any firmware work. Dump first, erase
   last.
4. Keep the main QAM HIL lab independent of this project.

## License

MIT — see [LICENSE](LICENSE). No NI code, headers, or firmware involved in
the implementation.

## Building and developing

```sh
make              # build build/libnidaqmx.so (generates the shim first)
make test         # ABI harness against the shim (hermetic, no device)
make usb-probe    # standalone raw-transport demo (needs the device)
```

Source layout: `tools/gen_stub.py` generates the 268-symbol shim
(`src/librenidaq_stub.c` — never hand-edit); `src/usb6009.c` is the real
transport; `harness/round*.py` are live ABI harnesses, one per parity
round; `artifacts/usb6009-win-vm-daqmx/` holds all capture evidence
([index](artifacts/usb6009-win-vm-daqmx/README.md)).
