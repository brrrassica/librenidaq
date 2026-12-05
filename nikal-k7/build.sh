#!/bin/sh
# nikal-k7 build (NOT YET FULLY BUILDING on kernel 7.x; see README)
set -e
KVER=${KVER:-$(uname -r)}
KDIR=${KDIR:-/lib/modules/$KVER/build}
[ -f Makefile.in ] || ./configure
make nikal.ko KDIR="$KDIR" \
  KCFLAGS="-I$(pwd) -Wno-error -Wno-error=incompatible-pointer-types -Wno-incompatible-pointer-types -Wno-error=int-conversion -Wno-int-conversion -Wno-error=designated-init" \
  CONFIG_WERROR=n
