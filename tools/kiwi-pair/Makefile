# Run from a checkout or the standalone research package. No RF or network actions.
SHELL := /bin/bash
.DEFAULT_GOAL := help
PYTHON ?= python3
JOBS ?= 2
OUT ?= $(CURDIR)/build
export PAIR_LIB := $(abspath $(OUT))/libpair.so
export OPENBLAS_NUM_THREADS := 1
export OMP_NUM_THREADS := 1
export MKL_NUM_THREADS := 1
export NUMEXPR_NUM_THREADS := 1
export PYTHONDONTWRITEBYTECODE := 1
unexport PYTHONPATH PYTHONHOME PYTHONOPTIMIZE
ROOT := ../..
NATIVE := $(addprefix $(ROOT)/rust/src/modem/,bw500.rs waveform.rs coding.rs)
.PHONY: help smoke test bench bench-modern bench-x86-focal field report verify examples package demo
help:
	@printf '%s\n' 'make smoke      Build modem, run tests, generate and replay synthetic examples' \
	  'make bench      Strict original 97-row count comparison (see archive.sh)' \
	  'make bench-modern  Reproduce and check the documented Python 3.11 differences' \
	  'make verify     Check the published CSV arithmetic and UCSD figures' \
	  'make report     Verify data and write an offline report and plot data' \
	  'make field MANIFEST=/path/to/manifest.json  Replay approved local clips' \
	  'make package    Build an allowlisted, checksummed research ZIP' \
	  'Set OUT to a fresh directory for repeat runs. Default: ./build'
$(PAIR_LIB): build.sh bridge.rs $(NATIVE)
	mkdir -p "$(dir $@)"
	bash build.sh "$@"
test: $(PAIR_LIB)
	$(PYTHON) -B -m unittest -v test_pair test_conflict
	$(PYTHON) -B -m unittest discover -s . -v
	$(PYTHON) -B -m unittest discover -s field -v
examples: $(PAIR_LIB)
	$(PYTHON) -B smoke.py "$(OUT)/examples"
demo: $(PAIR_LIB)
	$(PYTHON) -I -B field/replay_field.py --demo "$(OUT)/demo"
smoke: test examples demo verify
bench: $(PAIR_LIB)
	$(PYTHON) -B run_sweeps.py "$(OUT)/studies" --jobs "$(JOBS)"
bench-modern: $(PAIR_LIB)
	$(PYTHON) -B run_sweeps.py "$(OUT)/studies" --jobs "$(JOBS)" --modern
bench-x86-focal: $(PAIR_LIB)
	$(PYTHON) -B run_sweeps.py "$(OUT)/studies" --jobs "$(JOBS)" --x86-focal
field: $(PAIR_LIB)
	@test -n "$(MANIFEST)" || { echo 'Provide MANIFEST=/path/to/manifest.json or use make demo for synthetic clips.' >&2; exit 2; }
	$(PYTHON) -I -B field/replay_field.py "$(MANIFEST)" --output "$(OUT)/field.json"
verify:
	$(PYTHON) -I -B $(ROOT)/lab-notes/evidence/2026-12-27-bw500/verify.py
	cd $(ROOT) && $(PYTHON) -I -B tools/ucsd_plots.py && $(PYTHON) -I -B tools/ucsd_plots.py --summary
report: verify
	mkdir -p "$(OUT)"
	$(PYTHON) -I -B paper.py "$(OUT)/report"
package: verify
	$(PYTHON) -I -B package.py "$(OUT)/release"
