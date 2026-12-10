# Capture evidence

Every wire fact in this documentation comes from a USB capture of real
NI-DAQmx driving the USB-6009 (Windows VM with NI-DAQmx, `usbmon` on the
host), committed as pcapng plus frame dumps and driver logs under
[`artifacts/usb6009-win-vm-daqmx/`](https://github.com/brrrassica/librenidaq/tree/master/artifacts/usb6009-win-vm-daqmx).

The directory's [README](https://github.com/brrrassica/librenidaq/blob/master/artifacts/usb6009-win-vm-daqmx/README.md)
describes each capture; `SHA256SUMS` covers all 64+ evidence files. The
nine parity rounds each produced captures that their round summaries in
the [parity tracker](parity.md) reference by name (`ai.pcapng`,
`digtrig.pcapng`, `ci.pcapng`, `airange.pcapng`, …), including live
"round-run" captures proving librenidaq's own traffic is byte-identical to
NI's for the implemented grammar.

Clean-room rule: nothing ships in the transport without committed capture
evidence; shim-side state tracking needs no wire facts. The
[reverse-engineering approach](approach.md) page explains the method.
