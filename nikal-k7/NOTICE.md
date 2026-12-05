nikal-k7: NI-KAL fork for Linux kernel 7.x
=============================================

This directory is a fork of NI-KAL 15.0.0f1 shipped by NI-DAQmx Base 15.0.0.

Original work:
  Copyright 2002-2015 National Instruments Corporation. All Rights Reserved.
  Original file header (nikal.c) references NI license terms:
  http://www.ni.com/linux/  and any then-current license agreement.

No separate license file is shipped inside the NI-KAL RPM. NI copyright and
license references are preserved verbatim in nikal.c/nikal.h. Our additions
(port.py, compat shims stdbool.h/stdarg.h/stddef.h, Makefile ccflags-y patch,
build.sh, this NOTICE, README) are provided for compatibility; NI license still
governs the original NI-KAL code. Verify NI license before redistributing.

Clean-room note (librenidaq docs/approach.md): observed behavior + shipped
NI-KAL *source*; NI binaries are NOT disassembled. nipalk-unversioned.o is NI\x27s
own precompiled client blob, linked unmodified; not reverse-engineered.
