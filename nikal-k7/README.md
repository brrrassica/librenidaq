# nikal-k7 — NI-KAL fork for Linux kernel 7.x

Goal: make NI-DAQmx's kernel abstraction layer (NI-KAL 15.0.0f1, shipped inside
NI-DAQmx Base 15.0.0) build on **mainline Linux kernel 7.x**, starting from Omarchy
`7.2.15-4-omarchy`. This is the NI-DAQmx-on-mainline work; it is **separate** from
librenidaq's own clean-room `libnidaqmx.so` reimplementation (Phase 0/2).

## Clean-room & license

- Observed behavior + **shipped NI-KAL source**; NI binaries are NOT disassembled.
- `nipalk-unversioned.o` is NI's own precompiled client blob, **linked unmodified**.
- Original NI copyright preserved in `nikal.c`/`nikal.h`. **See NOTICE.md.** Verify
  NI-KAL license before redistribution.

## Baseline (unpatched NI-KAL 15.0.0f1 on kernel 7.2.15-4-omarchy)

- `nidaqmx-python`'s `nidaqmx installdriver` rejects non-ubuntu/rhel/opensuse.
- NI-KAL `nikalKernelInstaller.sh` fails: `Could not locate current NI-KAL
  configuration for kernel version 7.2.15-4-omarchy`; `../nikal/Makefile.in:
  No such file or directory`; `failed to build nipalk`.
- NI ships `nikal/src/nikal/{configure,Makefile,nikal.c,nikal.h}` + precompiled
  `nipalk-unversioned.o`, but **no generated `Makefile.in`**.

## What this fork fixes (verified on kernel 7.2.15-4-omarchy)

1. **Standalone `./configure` works** → generates `Makefile.in`
   (`KERNELDIRECTORY`, `MODPATH`, `KERNEL_VARIANTS`); only benign warnings.
2. Missing C headers in kernel include path shimmed: `stdbool.h`, `stdarg.h`,
   `stddef.h`, and `linux/stdbool.h` removed on 7.x → shipped `stdbool.h`.
3. **`EXTRA_CFLAGS` renamed `ccflags-y`** in modern kernel kbuild → NI-KAL
   `Makefile` patched; `KERNEL_VARIANTS` + `-DnNIKAL100_kTargetName` now passed.
   (When invoking kbuild directly, `KCFLAGS` is the right hook, not raw `make -C`.)
4. **`MAX_ORDER` renamed `MAX_PAGE_ORDER`** on kernel 7.x → `#if defined(MAX_ORDER)
   … #elif defined(MAX_PAGE_ORDER)`. (`nNIKAL1400_kMaxOrder`.)
5. **`struct file_operations.ioctl` removed** → `.unlocked_ioctl` +
   `nNIKAL100_unlocked_ioctl_k7` adapter.
6. **`PDE_DATA`→`pde_data`.**
7. **`strncpy` removed** → `strscpy`. **`page_cache_release`→`put_page`.**
   **`pte_offset`→`pte_offset_kernel`.** **`mmap_sem`→`mmap_lock`.**
   **`vm_flags |= x`→`vm_flags_set(vma,x)`** (read-only `vm_flags` on 6.3+).

Patch script: `python3 port.py` (applied; kept for re-application).

## Remaining (NOT YET BUILDING) — honest status

`make nikal.ko` still fails. Residual hard errors (~25), all **kernel-7.x API
rework**, not renames; several are in NI-DAQmx-unused subsystems but still must
compile, and two `nNIKAL*` symbols nipalk needs would then need working bodies:

- **ioctl32 removed**: `register_ioctl32_conversion`/`unregister_ioctl32_conversion`.
- **genetlink rework**: `GENL_ID_GENERATE`, `genl_register_family_with_ops`,
  `genlmsg_put`, `genlmsg_unicast` signature changes. (`nikal_netlink_*`.)
- **mmap/get_user_pages rework**: `get_user_pages` (8→4 args),
  `do_mmap` (→9 args incl. 7.x additions), `do_munmap` (→4), `MAP_SHARED`
  (uapi header), `pmd_offset`, `pmd_offset_kernel`, mm.h `VMA_READ_BIT`.
- **vm_flags**: two `vma->vm_flags |= …` sites still need `vm_flags_set`.
- **timer rework**: `init_timer`, `timer_list.data`, `del_timer_sync` removed →
  `timer_setup` + container_of.
- **`struct timeval`/`do_gettimeofday` removed** → `ktime_get_real_ts64`.
- **scatterlist**: `sg->page` removed. **PCI**: `pci_bus.secondary/subordinate`
  removed. **ACPI**: `acpi_op_remove` returns `void`. **serial**: `uart_state.xmit`,
  `tty_insert_flip_char`/`tty_flip_buffer_push`, `ASYNC_CHECK_CD/ASYNC_CTS_FLOW`,
  `uart_remove_one_port`, `set_termios` const. **`current->euid`→`current_euid()`.**
  **`strncpy`** second site. **`pmd`/`pte` walking**.

So `nikal.ko`/`nipalk.ko` are **not yet built or insmod-loaded**, NI-DAQmx is not
yet running on 7.x, and **Phase-1 DAQmx-driven capture is not re-proven here**.
**Kernel 7.3 untested** (no such kernel on this machine). NI-DAQmx Base itself +
clean-room + license questions still apply.

## Build attempt

    sh build.sh    # or: make nikal.ko KCFLAGS=... CONFIG_WERROR=n

## Clean-room librenidaq status (unaffected)

`make test` (268-symbol shim) and `make usb-probe` (libusb USB-6009) still pass.
