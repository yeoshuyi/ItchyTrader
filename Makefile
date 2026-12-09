# Entry points. `make help` lists them.
#   make TOP=nic|flow|feed|t2t {lint,sim,build,program}

SHELL  := /bin/bash
TOPS   := nic flow feed t2t
TOP    ?= nic
PYTHON ?= .venv/bin/python

# Board-specific settings (for example JTAG_SERIAL) go in an untracked local.mk.
-include local.mk
VIVADO_SETTINGS ?= /tools/Xilinx/2025.1/Vivado/settings64.sh
JTAG_SERIAL     ?=
export VIVADO_SETTINGS JTAG_SERIAL

ifeq ($(filter $(TOP),$(TOPS)),)
$(error TOP must be one of: $(TOPS))
endif

SH_SRC := $(shell git ls-files '*.sh' 2>/dev/null)
PY_DIRS := $(wildcard tools sw tb)

.PHONY: help venv lint lint-py lint-sh sim test-sw hw-scan

help:
	@echo "make venv          create .venv with the simulation and dev tools (uv sync)"
	@echo "make lint          ruff, mypy and shellcheck"
	@echo "make sim           cocotb testbenches (pytest tb/)"
	@echo "make test-sw       host software and tool tests (pytest sw/ tools/)"
	@echo "make hw-scan       list JTAG cables and find the AS02MC04 (read-only)"
	@echo "Variables: TOP=$(TOP) ($(TOPS))  JTAG_SERIAL=$(or $(JTAG_SERIAL),<auto>)"
	@echo "           VIVADO_SETTINGS=$(VIVADO_SETTINGS)"

venv:
	uv sync

lint: lint-py lint-sh

lint-py:
	$(PYTHON) -m ruff check .
	$(PYTHON) -m ruff format --check .
	@if [ -n "$(PY_DIRS)" ]; then $(PYTHON) -m mypy $(PY_DIRS); fi

lint-sh:
	@if [ -n "$(SH_SRC)" ]; then .venv/bin/shellcheck $(SH_SRC); fi

sim:
	$(PYTHON) -m pytest tb

test-sw:
	$(PYTHON) -m pytest sw tools

hw-scan:
	@$(MAKE) -s -C bsp hw-scan
