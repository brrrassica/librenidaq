# Phase 1: NI USB-6009 wire capture — evidence & status

Clean-room rules apply (see [approach.md](approach.md)): observed traffic only, **no
disassembling NI binaries**, check NI EULA, **preserve NI flash before erasing**.

## Device verified on hardware

Real `lsusb` + descriptor reads on this machine (no kernel driver bound, `Driver=none`):

| Field | Value |
|---|---|
| idVendor:idProduct | `0x3923:0x717b` (National Instruments NI USB-6009) |
| bcdUSB / bcdDevice | `2.00` / `1.04` |
| Speed | full-speed 12 Mbps, bus-powered `MaxPower=500mA` |
| Manufacturer / product | "National Instruments" / "NI USB-6009" |
| Serial | `0302BEF2` |
| Interfaces / endpoints | 1 vendor interface, **4 bulk endpoints, 64-byte packets** |
| Endpoints | `0x81` EP1 IN, `0x01` EP1 OUT, `0x82` EP2 IN, `0x02` EP2 OUT |

Full descriptors: `artifacts/usb6009-20261205-231110/descriptors.txt`. The same facts are
re-derivable on hardware with `make usb-probe && sudo ./build/usb6009_probe`, which reads
them via libusb.

## Capture tooling verified

- `usbmon` loads; `/dev/usbmon1` exists; no debugfs usbmon.
- `dumpcap` (tshark) present; `tcpdump` **not** installed. `scripts/capture-usb.sh` accepts
  either and emits `.pcapng`. `usbmon1` chosen by BUS=1.
- `sudo dumpcap` drops privileges; capture to a world-writable `/tmp`, then copy in.
- **Real pcapng produced:** `artifacts/usb6009-20261205-231110/usb-6009.pcapng`,
  captured around a device re-enumeration (`authorized 0→1` on `/sys/bus/usb/devices/...`):
  **62 packets captured, 0 dropped**. Filter in Wireshark: `usb.bus_id==1 && usb.device_address==<n>`.
- Raw fallback `usbmon-enumeration.bin` also saved. Reproduce with
  `scripts/phase1-probe.sh` or `scripts/capture-usb.sh 1 <dev> out.pcapng`.

## What is NOT yet captured (honest gap)

The five Phase-1 goals (control transfers beyond enumeration, AO bulk-OUT codes, AI bulk-IN
samples, **firmware-download transfers**, calibration location/format) require **NI-DAQmx to
drive the device** so that `nidaqmx-python` calls generate USB traffic to correlate against
the `usbmon` capture. That is not achievable on this host; see blocker.

## Blocker (user action needed; not a librenidaq bug)

- `nidaqmx installdriver` supports only ubuntu/opensuse/rhel; **rejects Omarchy**.
- NI-DAQmx Base 15.0.0 installed (AUR `ni-daqmx-base-bin`, inner RPMs extracted, `ldconfig`
  clean, `ldd` no missing deps). **But its library is `libnidaqmxbase.so` with `DAQmxBase*`
  symbols**, not `libnidaqmx.so`/`DAQmx*`, so `nidaqmx-python` cannot use it unchanged.
- **NI-DAQmx Base requires the `nipalk`/`nikal` kernel driver.** NI-KAL 15.0.0 cannot build on
  Omarchy kernel `7.2.15-4-omarchy`:
  `Could not locate the current NI-KAL configuration for kernel version 7.2.15-4-omarchy`;
  `../nikal/Makefile.in: No such file or directory`; `failed to build nipalk`. No `nipalk.ko`,
  no `/dev/nipalk`, nothing loaded. No NI-KAL config exists for this kernel version.
- Firmware `NIUSBMXB6009.bin` ships at
  `/usr/local/natinst/nidaqmxbase/bin/support/NIUSBMXB6009.bin`, but firmware-download capture
  requires NI-DAQmx to run, which requires `nipalk`.
- **Full Phase 1 + hardware-verified Phase 2 require either:** (a) an OS/kernel NI-DAQmx
  supports (e.g. ubuntu 22.04/24.04, rhel 9/10, opensuse 15.6/16.0), or (b) a clean-room
  protocol reference. On this host, **only USB enumeration + re-enumeration traffic** can be
  captured, not NI-DAQmx-driven transfers.

## Root cause (2026-12-06): NI-DAQmx Linux does not support USB-6009 at all

NI-DAQmx full **26.8.0** was installed in the Ubuntu Server 24.04 VM (`renidaq-usb6009`,
kernel `6.8.0-155-generic`, USB-6009 passed through, serial `0302BEF2`). The runtime is
healthy and the stack is fully loaded, but the device is never enumerated. Evidence in
`artifacts/daqmx-linux-usb6009-unsupported/`:

- `DAQmxGetSysDevNames` returns rc=0 with an **empty device list** (probe: `daqprobe.c`).
- `DAQmxCreateTask`/error-string round-trip works (rc=-200604 "NULL pointer was passed for a
  required parameter"), so the library itself is functioning — it just has no device.
- `lsni -e daqmx -v -u -a` → `No resources found`, as root too (not a permissions issue).
- The device enumerated **before** the NI modules loaded (t=2.2s vs t=6.3s), so we re-plugged
  it after boot: a genuine hotplug event (dmesg t=738.5s, device number 5) **after** the full
  NI stack was up produced **zero** nipalk log lines and still no `Dev1`. Hotplug ordering
  eliminated as a cause.
- `systemctl restart nipal nimxssvr nidevldu nidrum` then rescan: still nothing.
- No `niusb6009` (or any `*niusb*`) module exists in `/lib/modules`, and `apt-cache search
  ni-daqmx | grep -i usb` finds **no USB device-support package** in the 2026 Q4 repo. The
  DAQmx kernel modules present (nistc2, nidmxf, nimxsdr, …) are all PCI/PXI bus drivers.
- NI's own documentation confirms this is by design, not an installation fault:
  - NI KB "USB DAQ Devices Support For Linux": *"all USB Multifunction DAQ devices are not
    supported on Linux distributions yet."*
  - NI-DAQmx for Linux readme (e.g. 21.3, `ni.com/pdf/manuals/378678b.html`): supported-device
    tables check **no USB column** for X/M/AO/TIO/DSA series; the "Low-Cost USB" section
    (which lists NI USB-6009) exists only in the **Windows** readme (`374768ak.html`).
  - NI forum (NI staff, 2020): *"all USB devices (except for USB cDAQ) are excluded in the NI
    Linux device drivers since the release in 2018"*; a Feb 2025 report shows USB-6501 failing
    identically on 2025 Q1 drivers.
- The 2026 Q4 driver zip (`NILinux2026Q4DeviceDrivers.zip`) contains only distro
  metapackages — no per-device readme contradicting the above.

**Consequence for Phase 1:** an NI-DAQmx-driven `usbmon` capture of the USB-6009 on Linux is
impossible with any shipping NI-DAQmx Linux release. `nisyscfg` seeing the hardware earlier
was device detection by System Configuration, not DAQmx driver support (and after the replug
it no longer lists the device either). The five remaining Phase-1 goals (non-enumeration
control transfers, AO bulk-OUT command codes, AI bulk-IN sample format, firmware download,
calibration location/format) therefore need either:

1. a **Windows VM** guest with full NI-DAQmx + USB passthrough + Wireshark usbmon capture
   (the only full-DAQmx path that drives a USB-6009), or
2. NI-DAQmx Base 15.0 on an old-kernel guest (drives USB-6009, but is `DAQmxBase*`, EOL, and
   was ruled insufficient for this project), or
3. accepting the documented negative result and leaving Phase-2 NI wiring gated.

## Not claimed

No NI wire opcodes are invented. Enumeration facts above are verified observation, not verified
NI command protocol. Nothing in this document was derived from disassembly of NI binaries.
