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

There is **no USB or hardware implementation yet**. The shim returns canned success values so
we can learn what callers ask for before emulating devices.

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
