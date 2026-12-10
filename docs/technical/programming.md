# C8051F320 programming options

The USB-6009 contains:

- **SiLabs C8051F320** USB MCU with on-chip Flash — field-upgradable.
- **TI ADS7871** ADC front end.
- Two fixed-function **TI DAC7512N** 12-bit AO DACs.

The DAC chips are not reprogrammable. The MCU is. NI-DAQmx refreshes MCU firmware when the
device connects, so the firmware image and download path are observable over USB.

## Programmer compatibility

| Programmer | C8051F320 support | Notes |
|---|---|---|
| SiLabs USB Debug Adapter (official or clone) | Yes | Easiest path. Works with Simplicity Studio / flash utilities. |
| RP2040 (`pico-c2-debugger`) | Yes, with open-source firmware | Cheap and hackable. Start here if no UDA is available. |
| Linux `c2port` + GPIO | Yes, flash only | Kernel driver exports sysfs `flash_data`, `flash_erase`, `reset`. |
| SEGGER J-Link | **Maybe, not out of the box** | J-Link supports the C2 interface, but the current SEGGER device-family list has C8051F38x/F85x/F86x/F92x/F93x — no C8051F32x. Check the exact device selector. If missing, use the J-Link Device Support Kit or pick another programmer. |
| ST-Link | No native support | ST-Link speaks SWD/JTAG, not C2. Custom firmware could bit-bang C2, but that is more work than a $5 RP2040 or UDA clone. |

So: find the J-Link and try it, but do not depend on it. The ST-Link is effectively a dead end
for this chip.

## RP2040 Pico wiring

An unsoldered Raspberry Pi Pico is enough — solder a header, or use pogo pins on the castellated
edges. `pico-c2-debugger` uses:

| Pico | Signal | USB-6009 / C8051F32x debug header |
|---|---|---|
| GPIO 4 (physical pin 6) | C2CK | pin 7 |
| GPIO 5 (physical pin 7) | C2D | pin 4 |
| Any GND (pin 3/8/13/...) | GND | pin 2/3/9 |

Optional: a 47–100 pF capacitor from C2D to GND near the target improves stability with long
wires. Keep the target at 3.3 V; never drive C2 with 5 V logic.

Install MicroPython on the Pico, then:

```sh
mpremote cp c2_interface.py :
mpremote
```

```python
from c2_interface import init_debugger

prog, dbg = init_debugger()
print(prog.get_device_info())
data = prog.read_flash(0x0000, 0x4000)   # dump first, do not erase
```

The repo targets the C8051F340. The C8051F320/1 differs in several constants:

| Item | C8051F340 (repo) | C8051F320/1 (target) |
|---|---|---|
| Device ID | `0x0F` | `0x09` |
| Revision ID | `0x02` | `0x01` (Rev B) |
| FPDAT address | `0xAD` | `0xB4` |
| Flash size | 64 KB | 16 KB |
| FPCTL unlock key | `02 04 01` | `02 01` |

So `quick_test()`, `init_debugger()`, the FPDAT address, flash bounds, FPCTL sequence, and the
F340 SFR name map all need patching. The C2 frame primitives themselves are reusable; the
RP2040-specific pin and clock layer is not.

## Portability to ESP32

`pico-c2-debugger` is **not** plain portable MicroPython. It imports `rp2`, defines an
`@rp2.asm_pio()` strobe program, runs a `rp2.StateMachine` at 16 MHz, and pokes RP2040
`GPIO_OUT_SET` / `PADS_BANK0` registers directly. All of that is RP2040-only.

What is portable is the layer above it:

- `C2Programmer` — C2 instructions, PI commands, flash read/write/erase.
- The Intel HEX parser and verification logic.
- The protocol logic from AN127.

To move to an ESP32, replace only the low-level `C2Interface` methods:

- `_strobe()` — generate a ~2 µs C2CK low pulse, ~1 µs high, then sample C2D.
- `_d_out()` / `_d_in()` — switch C2D between push-pull output and high-Z input.
- `reset()` — hold C2CK low for >20 µs.
- Remove RP2040 pad drive/slew tweaks; set ESP32 drive strength low if configurable.

Timing is the concern. MicroPython `time.sleep_us()` on ESP32 has interpreter and GC jitter,
which can desync the C2 framing. A native ESP-IDF/Arduino C driver using `ets_delay_us()` or
the RMT peripheral would be safer. Electrically the ESP32 is fine: it is 3.3 V logic.

For now the Pico is the ready-made path; the ESP32 port is a reasonable follow-up if you want a
single dedicated C2 programmer in the lab.

## C2 protocol documentation

C2 is proprietary, but well enough documented to implement:

- **AN127 — Flash Programming via the C2 Interface**: bit-level frames, C2 instructions,
  programming commands (`GET_VERSION`, `BLOCK_READ`, `BLOCK_WRITE`, `PAGE_ERASE`,
  `DEVICE_ERASE`, direct/indirect read/write), and example source.
- **AN124 — Pin Sharing Techniques for the C2 Interface**: required isolation when C2CK/C2D
  are shared with `/RST` and GPIO.
- **AN136 — Production Programming Options**: official programming flows.
- **C8051F32x datasheet**: C2 electrical and debug interface description.
- **Linux `drivers/misc/c2port`**: open-source flash-only implementation and sysfs API.

Only three signals are strictly required: **C2CK**, **C2D**, and **GND**, plus target 3.3 V
power. C2CK is often shared with `/RST` and C2D with a GPIO, so follow AN124 isolation guidance
rather than driving the pins directly.

## Before flashing anything

1. Dump the entire C8051F320 Flash image via C2 and save it under `data/stock-firmware/`.
2. Look for calibration constants in Flash and preserve them.
3. Capture the stock firmware-update transfer with `scripts/capture-usb.sh`.
4. Only then consider erasing or replacing firmware.

If readback is locked, stop: you may not be able to recover without a C2 programmer and an
erase. Prefer read-only probing until the image is safely archived.
