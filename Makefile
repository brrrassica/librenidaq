CC ?= cc
CFLAGS ?= -O0 -g -fPIC -Wall -Wextra
LDFLAGS ?= -shared

BUILD := build
STUB_SRC := src/librenidaq_stub.c
STUB_SO := $(BUILD)/libnidaqmx.so
VENV ?= /tmp/opencode/qamviz-venv
PYTHON := $(shell command -v $(VENV)/bin/python 2>/dev/null || command -v python3)

.PHONY: all stub build test clean refresh-symbols

all: build

stub:
	$(PYTHON) tools/gen_stub.py

build: $(STUB_SO)

$(STUB_SO): $(STUB_SRC) stub
	@mkdir -p $(BUILD)
	$(CC) $(CFLAGS) $(LDFLAGS) -o $@ $<

test: build
	LIBRENIDAQ_LOG=$(CURDIR)/artifacts/abi-trace.log \
	LIBRENIDAQ_LIB=$(CURDIR)/$(STUB_SO) \
	$(PYTHON) harness/dump_abi.py

refresh-symbols:
	$(PYTHON) tools/gen_stub.py --from-install

clean:
	rm -rf $(BUILD) artifacts/*.log artifacts/*.pcapng
