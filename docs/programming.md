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
