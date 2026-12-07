CC ?= cc
CFLAGS ?= -O0 -g -fPIC -Wall -Wextra
LDFLAGS ?= -shared

BUILD := build
STUB_SRC := src/librenidaq_stub.c
STUB_SO := $(BUILD)/libnidaqmx.so
VENV ?= /tmp/opencode/qamviz-venv
PYTHON := $(shell command -v $(VENV)/bin/python 2>/dev/null || command -v python3)

USB6009_SRC := src/usb6009.c
USB6009_CFLAGS := $(shell pkg-config --cflags --libs libusb-1.0)

.PHONY: all stub build test clean refresh-symbols usb-probe

all: build

stub:
	$(PYTHON) tools/gen_stub.py

build: $(STUB_SO)

$(STUB_SO): $(STUB_SRC) $(USB6009_SRC) src/usb6009.h stub
	@mkdir -p $(BUILD)
	$(CC) $(CFLAGS) $(LDFLAGS) -Isrc -o $@ $(STUB_SRC) $(USB6009_SRC) $(USB6009_CFLAGS)

test: build
	LIBRENIDAQ_LOG=$(CURDIR)/artifacts/abi-trace.log \
	LIBRENIDAQ_LIB=$(CURDIR)/$(STUB_SO) \
	$(PYTHON) harness/dump_abi.py

refresh-symbols:
	$(PYTHON) tools/gen_stub.py --from-install

usb-probe: $(BUILD)/usb6009_probe

$(BUILD)/usb6009_probe: harness/usb6009_probe.c src/usb6009.c src/usb6009.h
	@mkdir -p $(BUILD)
	$(CC) $(CFLAGS) -Isrc -o $@ harness/usb6009_probe.c src/usb6009.c $(shell pkg-config --cflags --libs libusb-1.0)

clean:
	rm -rf $(BUILD) artifacts/*.log artifacts/*.pcapng
