# Phase 1: NI USB-6009 wire capture — evidence & status

> **Phase 2 complete:** the protocol decoded from these captures now runs as a real
> transport under `build/libnidaqmx.so` with zero NI code — see
> [phase2-transport.md](phase2-transport.md).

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

## Windows 11 guest: full NI-DAQmx wire evidence captured (2026-12-07)

NI-DAQmx 26.8 (69 nipkg packages) installed in the Windows 11 IoT LTSC guest
(`sales@172.16.25.128`), where the USB-6009 is passed through from the host
(`USB\VID_3923&PID_717B\0302BEF2`, `Dev1` in DAQmx, driver `niemrkw.sys`).
`nidaqmx` 1.7.0 (Python 3.15) drives `nicaiu.dll`; the host captured **all bus
traffic on `usbmon1`** with tshark while the guest ran the phase driver
`tools/win-guest/daqmx_driver.py` (markers `[HH:MM:SS.mmm]` correlate with the pcap).

Evidence bundle: **`artifacts/usb6009-win-vm-daqmx/`** (README there details every
observation + SHA256SUMS). Highlights — all directly observed, no disassembly:

- **AO bulk-OUT format**: 16-byte framed command on EP1 OUT
  (`00010010 000c 010e 0221 <u16 DAC code> 0000`), ACKed by a 12-byte EP1 IN
  frame. Observed codes: 0 V→`fff7`, 1 V→`0324`, 2.5 V→`07e8`, 5 V→`0fd9`
  (≈810 codes/V, 12-bit DAC + offset calibration), both-channel write packs two
  codes. Written values confirmed: on-demand writes of 0.0/2.5/5.0/1.0/0.0 V
  and [1.0, 4.0] V all succeeded.
- **AI bulk-IN**: on-demand reads return 2-byte raw ADC codes on EP2 IN
  (`c784`, …); timed acquisitions programmed via a 28-byte config frame
  (sample-interval word `0x2710` = 10000 ↔ 1 kS/s), start/stop commands
  (`0113 02` / `0115 02`), then sample streaming on EP2 IN. Verified at
  1 kS/s ±10 V, 1 kS/s ±1 V, 100 S/s, 24 kS/s (2 ch × 2400 samples).
- **Firmware download: none observed.** Max bulk-OUT frame across all captures
  is 28 bytes; the USB-6009 firmware is flash-resident — device open triggers
  no image upload. This closes the "firmware-download transfers" goal with an
  honest negative result.
- **Calibration location/format**: at task open, DAQmx reads the factory-cal
  table from device EEPROM over the bulk protocol — memory-read command
  (`0114 02 04` + address) sweeping 0x0000→0x10000+ in 0x2000 steps, 48-byte
  framed responses carrying 32-byte data blocks of float32-like cal values
  (see `reset.pcapng`). Host side stores nothing cal-related:
  `C:\ProgramData\National Instruments` holds only installer caches; device
  binding is registry-only (Enum key → service `niemrkw`). `self_cal` is
  unsupported on this device (-200445) — evidence captured.
- **Capability facts proven via DAQmx errors on wire**: AO is OnDemand-only
  (SampClk → -200077 "Possible Values: DAQmx_Val_OnDemand"); AO default ±10 V
  rejected (range 0–5 V); AI max rate 48 kS/s (50 kHz rejected); AI ranges
  ±1/1.25/2/2.5/4/5/10/20 V.
- **Metadata queries touch no wire traffic** (`enumerate.pcapng` = idle bus):
  product/serial/ranges come from host caches; product_num 29051 (0x717B),
  serial 50511602 (0x0302BEF2).

## Blocker — NI-DAQmx on Linux (historical; superseded by the Windows-VM captures above)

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
it no longer lists the device either). **This Ubuntu VM has since been destroyed** (2026-12-06,
after evidence extraction); all evidence from it lives in this repository. Phase-1 evidence
continues on a Windows 11 IoT LTSC guest with full NI-DAQmx (the only full-DAQmx path that
drives a USB-6009).

## Not claimed

No NI wire opcodes are invented. Enumeration facts above are verified observation, not verified
NI command protocol. Nothing in this document was derived from disassembly of NI binaries.
