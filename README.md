# librenidaq

Clean-room, open-source reimplementation of the NI-DAQmx C ABI.

The name is layered on purpose: **libre** + **lib** + **re** (reverse engineering), and also
"lib re-NIDAQ". It is a drop-in target for programs that currently load `libnidaqmx.so`.

## Status

Phase 0 is working:

- 268 C symbols extracted from the MIT-licensed `nidaqmx-python` wrapper.
- Generated logging shim that builds as `build/libnidaqmx.so`.
- Python harness that drives real `nidaqmx-python` calls through the shim and records the
  exact DAQmx call order to `artifacts/abi-trace.log`.
- AO and AI sequences complete successfully against the shim.

Phase 1 (wire evidence) is complete: full NI-DAQmx-driven USB captures of the USB-6009 in
`artifacts/usb6009-win-vm-daqmx/` — AO write frames with DAC codes, AI on-demand and timed
acquisitions, EEPROM/cal-table readback at device open, no firmware download.

Phase 2 (real transport) is working against real hardware with **zero NI code**:

- `src/usb6009.c` implements the verified bulk frame grammar
  (`[u16 flags][u16 total][u16 total-4][payload]`), AO on-demand writes (exact NI-matching
  DAC codes: 0 V→`fff7`, 2.5 V→`07e8`), AI on-demand reads (raw ADC codes on EP2), and
  timed AI acquisitions (u32 divisor = 24 MHz/rate, 2-channel template, 1 kS/s verified live).
- Set `LIBRENIDAQ_USB=1` to route `DAQmxWriteAnalogF64`/`DAQmxReadAnalogF64` through the
  real transport; without it the shim stays in canned-success mode.
- Verified live: `nidaqmx-python` → `libnidaqmx.so` → libusb → USB-6009, AO writes ACKed
  and AI samples returned (`artifacts/usb6009-win-vm-daqmx/live-*.txt`).
- AI volts conversion loopback-verified: ao0→ai0 jumper sweep, linear fit
  (max deviation 6.4 mV on ai0); `DAQmxReadAnalogF64` returns volts by default
  (`artifacts/usb6009-win-vm-daqmx/loopback-sweep.txt`, `loopback-abi.txt`).

Known honest limitations: the AI volts fit is verified on ai0/on-demand only; only the
captured 2-channel timed template is implemented; AO volts→code model is an empirical fit
(±20 codes channel-dependent).

## Quick start

```sh
make build
make test
cat artifacts/abi-trace.log
```

The shim is injected by monkeypatching `ctypes.util.find_library` in
`harness/dump_abi.py`; nothing is installed system-wide.

Useful environment variables:

- `LIBRENIDAQ_LOG` — trace path (default `/tmp/librenidaq.log`).
- `LIBRENIDAQ_LIB` — shim path used by the harness.
- `LIBRENIDAQ_RC` — default return code for unimplemented calls.

## Design rules

1. Target the **C ABI**, not any vendor Python layer. `nidaqmx-python` is only the oracle.
2. Stay clean-room: public headers, public docs, and observed USB traffic only.
3. Preserve NI flash contents before any firmware work. Dump first, erase last.
4. Keep the main QAM HIL lab independent of this project.

See [docs/approach.md](docs/approach.md) for the reverse-engineering roadmap and
[docs/programming.md](docs/programming.md) for C8051F320 programmer options.
Feature parity with NI-DAQmx (scoped to the USB-6009) and the remaining-round
plan: [docs/parity.md](docs/parity.md).
