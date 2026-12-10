# Troubleshooting

## Permission denied

libusb needs write access to the device. The USB-6009 ships without a
kernel driver, so a udev rule is the usual fix:

```sh
echo 'SUBSYSTEM=="usb", ATTRS{idVendor}=="3923", ATTRS{idProduct}=="717b", MODE="0666"' \
  | sudo tee /etc/udev/rules.d/99-librenidaq.rules
sudo udevadm control --reload-rules
```

then replug the device (or `sudo udevadm trigger`).

## Device busy / "USB-6009 not available"

The device can be claimed by only one process. Common causes:

- Another librenidaq program still running.
- **A virtual machine has the device passed through** (VMware/VirtualBox
  grab it exclusively). Shut the VM down; on some setups a replug is needed.
- Check `lsusb` shows `3923:717b`.

## The program runs but nothing reaches the device

You forgot `LIBRENIDAQ_USB=1`. Without it librenidaq runs in shim mode and
never touches hardware — this is intentional, so tests stay hermetic. See
[Environment variables](python.md#environment-variables).

## First AO write after open seems ignored

Handled inside the library (a 300 ms settle at open), but if you drive the
raw transport directly (`src/usb6009.c`) you must settle or write twice
yourself — see the quirk notes in the
[wire protocol doc](../technical/wire-protocol.md#open-time-ao-quirk-empirical).

## Error codes

NI-compatible codes are used where NI uses them (e.g. `-200077` invalid
value, `-200082` min ≥ max, `-200430` counter configuration). librenidaq's
own conditions use the negative-5000 range with plain-text messages:

| Code | Meaning |
|---|---|
| `-5001` | Bad arguments (e.g. unknown task handle) |
| `-5002` | USB-6009 not available (busy, missing, or no `LIBRENIDAQ_USB=1`) |
| `-5006` | Operation not implemented for the current state |

Use `DAQmxGetErrorString` / `nidaqmx` exceptions to see the text.

## When a failure can wedge the device

A failed *timed* acquisition attempt on the device can leave it in a state
where the next attempt also fails; a physical replug recovers it. If you
are developing against timed mode and see cascading failures, replug once
and retest before debugging the code.

## Still stuck

Check the call trace (`LIBRENIDAQ_LOG`) — it records every DAQmx entry
point with arguments, which usually shows exactly which call misbehaved.
The [parity tracker](../technical/parity.md) documents known limitations.
