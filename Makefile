# SPDX-License-Identifier: MIT
$(if $(filter clean,$(MAKECMDGOALS)),.NOTPARALLEL:)
PI32V2_LLVM ?= $(HOME)/toolchains/pi32v2-llvm-23.1.6-2/pi32v2-llvm-23.1.6-2-linux-x64/bin
export CPU_EMU ?= $(HOME)/git/pi32v2-emu
export MINI_EMU ?= $(HOME)/git/uv5rmini-emu
export OWNER_TOOLS ?= $(CURDIR)/tmp/inputs/mm9pdy/tools
export PI32V2_EMU_BUILD := $(CURDIR)/build/emu
export TMPDIR := $(CURDIR)/build
export PYTHONDONTWRITEBYTECODE := 1
CC := $(PI32V2_LLVM)/clang
LD := $(PI32V2_LLVM)/ld.lld
COPY := $(PI32V2_LLVM)/llvm-objcopy
FLAGS := --target=pi32v2 -mcpu=r3 -Oz -ffreestanding -fno-pic -fno-jump-tables -Wall -Wextra -Werror -Iinclude -Isrc
LINK_FLAGS := -O0 --threads=1 --orphan-handling=error
PROGRAM ?= demo/main.c
MODULES ?=
export THEME ?= plain
override build_goals := $(filter-out clean modules,$(or $(MAKECMDGOALS),all))
ifneq ($(build_goals),)
override checks := $(filter test% mutants% gallery,$(MAKECMDGOALS))
override app_files := build/app.bin build/app.elf
# Replace the checkout path before splitting goals, since it can contain spaces.
override other_goals := $(filter-out $(app_files),$(subst $(CURDIR)/,./,$(MAKECMDGOALS)))
override aliases := $(filter $(app_files),$(subst $(CURDIR)/,,$(abspath $(other_goals))))
ifneq ($(filter all sizes preview $(app_files),$(build_goals))$(checks)$(aliases),)
override flags := $(firstword -$(MAKEFLAGS))
ifneq ($(or $(findstring n,$(flags)),$(findstring q,$(flags)),$(findstring t,$(flags))),)
.PHONY: build/app.bin # Keep -t from touching or creating the published file.
else
$(shell rm -f build/app.bin)
ifneq ($(filter preview,$(build_goals)),)
$(shell rm -f build/preview/*.png)
endif
ifeq ($(aliases),)
$(if $(findstring i,$(flags)),$(error Cannot build the app with -i (--ignore-errors)))
endif
endif
$(if $(aliases),$(error Use $(firstword $(aliases)) as the app target))
endif
ifneq ($(checks),)
ifneq ($(strip $(PROGRAM))|$(strip $(MODULES)),demo/main.c|)
$(error Tests require PROGRAM=demo/main.c and empty MODULES)
endif
endif
# Fail once, before starting parallel builds or test runners.
required = $(if $(wildcard $(1)),,$(error Missing $(1). Check $(2)))
$(foreach tool,clang ld.lld llvm-objcopy,$(call required,$(PI32V2_LLVM)/$(tool),PI32V2_LLVM))
ifneq ($(filter sizes,$(MAKECMDGOALS)),)
$(call required,$(PI32V2_LLVM)/llvm-size,PI32V2_LLVM)
endif
ifeq ($(shell command -v python3),)
$(error Missing python3)
endif
ifeq ($(shell python3 -B -c 'from PIL import Image, ImageDraw' 2>/dev/null && echo yes),)
$(error Missing Pillow for python3)
endif
endif

CORE := build/entry.o build/board.o build/lcd.o build/update.o build/flash.o build/hash.o
BASE := $(CORE) build/art-$(THEME).o
.PHONY: test-9600 all test test-display test-update test-images sizes FORCE
all: build/app.bin
.PHONY: preview test-public-preview
preview: build/app.bin
	@OWNER_TOOLS= python3 tools/preview.py "$$KEYS"
test-public-preview: build/app.bin
	python3 tests/preview.py
include mk/modules.mk
.PHONY: modules
modules:
	$(foreach m,$(available_modules),$(info $(m) (requires: $(or $($(m)_requires),none)) - $($(m)_help)))
	@$(if $(available_modules),:,echo 'No optional modules available.')
ifneq ($(build_goals),)
include mk/program.mk
endif
.PHONY: clean
clean:
	rm -rf build
build:
	mkdir -p $@
build/art-%.h: art/screens.py art/convert.py | build
	python3 art/convert.py $@ --theme $*
build/art-%.o: src/art.c build/art-%.h src/internal.h include/mini.h | build
	$(CC) $(FLAGS) -Ibuild -DART_HEADER='"art-$*.h"' -c $< -o $@
build/entry.o: src/entry.S | build
	$(CC) $(FLAGS) -c $< -o $@
build/%.o: src/%.c src/internal.h include/mini.h | build
	$(CC) $(FLAGS) -c $< -o $@
build/app.program.o: demo/main.c include/mini.h demo/font.h FORCE | build
	$(CC) $(FLAGS) -c $< -o $@
build/%.program.o: tests/%.c include/mini.h | build
	$(CC) $(FLAGS) -c $< -o $@
build/full.elf: LINK_FLAGS += --defsym=full_slot_test=1
build/%.elf: $(BASE) build/%.program.o src/mini.ld FORCE
	$(LD) $(LINK_FLAGS) -T src/mini.ld -Map=$(@:.elf=.map) $(filter %.o,$^) -o $@
build/%.bin: build/%.elf
	$(COPY) -O binary $< $@
.PRECIOUS: build/%.elf
sizes: build/app.bin
	$(PI32V2_LLVM)/llvm-size -A build/app.elf && \
	    wc -c build/app.bin && \
	    python3 tools/size_report.py $(owners) || { rm -f build/app.bin; exit 1; }
test: test-images test-display test-update test-9600 test-hardware test-vm test-art test-plain
test-images: build/app.bin build/synthetic.bin build/test-trial.bin build/trial-synthetic.bin
	python3 tests/images.py
test-display: build/app.bin build/crash.bin build/full.bin build/call.bin
	python3 tests/display.py
.PHONY: test-retry test-protocol
test-update: test-retry test-protocol
test-protocol test-retry: build/app.bin build/synthetic.bin
test-protocol:
	python3 tests/update.py Update.test_errors_and_stock_backup Update.test_resealed_bad_lengths_and_wrong_layout
test-retry:
	python3 tests/update.py Update.test_refusal_and_retry Update.test_wrong_digest_and_failed_readback
build/synthetic.o: src/hash.c src/internal.h | build
	$(CC) $(FLAGS) -DSYNTHETIC_LOADER -c $< -o $@
build/synthetic.elf: $(filter-out build/hash.o,$(BASE)) build/synthetic.o build/app.program.o src/mini.ld
	$(LD) $(LINK_FLAGS) -T src/mini.ld -Map=$(@:.elf=.map) $(filter %.o,$^) -o $@
test-9600: build/app.bin build/synthetic.bin
	python3 tests/update.py Slow.at_stock_rate

# Raw chain-load diagnostic only. The factory image layout stays fixed.
TRIAL_ENTRY ?= chord
TRIAL_OBJECTS = $(filter-out build/board.o build/update.o,$(BASE)) build/trial-board.o build/trial-update.o
.PHONY: trial
trial: build/trial.bin
build/trial-board.o build/trial-update.o: build/trial-%.o: src/%.c src/internal.h include/mini.h | build
	$(CC) $(FLAGS) -DTRIAL -c $< -o $@
build/trial.program.o: demo/trial.c demo/font.h src/internal.h include/mini.h | build
	$(CC) $(FLAGS) -DTRIAL -c $< -o $@
build/test-trial.elf: TRIAL_BASE = 0x1e40100
build/test-trial.elf: TRIAL_SIZE = 0x10000
build/test-trial.elf: TRIAL_ENTRY = direct
build/trial.elf build/test-trial.elf: $(TRIAL_OBJECTS) build/trial.program.o src/mini.ld FORCE
	@test -n "$(TRIAL_BASE)" -a -n "$(TRIAL_SIZE)" || { echo "Set TRIAL_BASE and TRIAL_SIZE"; exit 1; }
	@case "$(TRIAL_ENTRY)" in direct|chord) ;; *) echo "Use TRIAL_ENTRY=direct or chord"; exit 1;; esac
	$(LD) $(LINK_FLAGS) --defsym=trial_base=$(TRIAL_BASE) --defsym=trial_size=$(TRIAL_SIZE) \
	    $(if $(filter direct,$(TRIAL_ENTRY)),--defsym=trial_direct=1) -T src/mini.ld \
	    -Map=$(@:.elf=.map) $(filter %.o,$^) -o $@

.PHONY: test-hardware test-vm
build/trial-synthetic.elf: $(filter-out build/hash.o,$(TRIAL_OBJECTS)) build/synthetic.o build/trial.program.o src/mini.ld FORCE
	$(LD) $(LINK_FLAGS) --defsym=trial_base=0x1e40100 --defsym=trial_size=0x10000 \
	    -T src/mini.ld $(filter %.o,$^) -o $@
test-hardware: build/app.bin build/synthetic.bin build/test-trial.bin build/trial-synthetic.bin
	python3 tests/hardware.py Hardware Trial
test-vm: test-bank test-restore test-invalid
.PHONY: test-invalid
test-bank test-restore test-invalid: build/app.bin build/synthetic.bin
test-bank:
	python3 tests/vm.py VM.test_bank_selection_and_page_threshold
test-restore:
	python3 tests/vm.py VM.test_full_bank_and_interrupted_restore
test-invalid:
	python3 tests/vm.py VM.test_invalid_or_unverified_copy_is_never_erased

# Each theme gets a separate test binary. The only test substitution is the loader pin.
build/screen-%.elf: $(filter-out build/hash.o,$(CORE)) build/synthetic.o build/art-%.o build/app.program.o src/mini.ld
	$(LD) $(LINK_FLAGS) -T src/mini.ld -Map=$(@:.elf=.map) $(filter %.o,$^) -o $@
.PHONY: test-art test-plain gallery
.PHONY: test-branded-gpio test-plain-gpio test-branded-spi test-plain-spi
test-art: test-branded-gpio test-branded-spi
test-branded-spi test-branded-gpio: build/app.bin build/screen-mm9pdy.bin
test-branded-gpio:
	python3 tests/artwork.py Branded.test_gpio
test-branded-spi:
	python3 tests/artwork.py Branded.test_spi Branded.test_art_budget Branded.test_damaged_stream_still_installs Branded.test_stall_at_last_pixel
test-plain: test-plain-gpio test-plain-spi
test-plain-spi test-plain-gpio: build/app.bin build/screen-plain.bin
test-plain-gpio:
	python3 tests/artwork.py Plain.test_gpio
test-plain-spi:
	python3 tests/artwork.py Plain.test_spi Plain.test_art_budget Plain.test_anonymous_default
gallery: test-art test-plain
	python3 art/gallery.py

.PHONY: test-guards test-recovery test-wire test-crc test-restore test-bank test-link mutants mutants-uart mutants-flash mutants-entry
test: test-guards test-recovery test-wire test-crc test-link
test-guards: build/app.bin build/synthetic.bin
	python3 tests/guards.py Guards.test_boundaries Guards.test_sole_guards Guards.test_chord_record_and_gates \
	    Guards.test_busy_and_flash_brackets Guards.test_stuck_nor Guards.test_spi_timeout Guards.test_tx Guards.test_watchdog \
	    Guards.test_p33_stuck Guards.test_feed_fault Guards.test_offset Guards.test_echo Guards.test_silence \
	    Guards.test_ring Guards.test_inherited_cursor Guards.test_rearm Guards.test_coalesced Guards.test_count_cap
.PHONY: test-power-cycle test-install test-clock test-clock-trial
test: test-clock test-clock-trial
test-recovery: test-install test-power-cycle
test-install test-power-cycle test-clock: build/app.bin build/synthetic.bin
test-install:
	python3 tests/recovery.py Recovery.test_installs Recovery.test_torn_length_at_bank_end
test-power-cycle:
	python3 tests/recovery.py Recovery.test_first_and_power_cycle Recovery.test_override_requires_continuous_hold
test-clock:
	python3 tests/clock.py Clock Trust
test-clock-trial: build/app.bin build/test-trial.bin
	python3 tests/hardware.py ClockTrial
test-wire: build/app.bin build/synthetic.bin
	python3 tests/guards.py Guards.test_wire Guards.test_exit
test-crc: build/app.bin build/synthetic.bin
	python3 tests/guards.py Guards.test_inner_crc
# Compile a program and check the reason for rejection. Arguments are source,
# label and optional diagnostic.
define reject_section
	@echo '$(1)' | $(CC) $(FLAGS) -x c -c - -o build/forbidden.program.o
	@if $(LD) $(LINK_FLAGS) -T src/mini.ld $(BASE) build/forbidden.program.o -o build/forbidden.elf 2>build/forbidden.log; then exit 1; fi
	@grep -Fq '$(or $(3),($(2)) is being placed)' build/forbidden.log || { cat build/forbidden.log; exit 1; }
	@echo 'PASS linker rejected $(2)'
endef
test-link: build/app.bin
	@echo 'int forbidden = 1;' | $(CC) $(FLAGS) -x c -c - -o build/forbidden.o
	@if $(LD) $(LINK_FLAGS) -T src/mini.ld $(BASE) build/app.program.o build/forbidden.o -o build/forbidden.elf 2>build/forbidden.log; then exit 1; fi
	@grep -q 'initialised data in recovery' build/forbidden.log && echo 'PASS linker rejected initialised recovery data'
	$(call reject_section,void program(void) {} __attribute__((constructor)) void init(void) { static volatile int x; x++; },.init_array)
	$(call reject_section,void program(void) {} __attribute__((section(".custom_rw"))) int value = 1;,.custom_rw)
	$(call reject_section,void program(void) {} __attribute__((section(".custom_ro"))) const int table[] = {1};,.custom_ro)
	$(call reject_section,void program(void) {} __attribute__((section(".entry"))) const unsigned char x=42;,.entry,reserved recovery section)
	$(call reject_section,void program(void) {} __attribute__((section(".handoff"))) const unsigned char x=42;,.handoff,reserved recovery section)
	# A parent project links the base as a submodule with its own script and flags.
	@mkdir -p build/parent/base/src build/parent/base/build build/parent/game build/parent/build/engine
	@cp src/mini.ld build/parent/base/src/
	@cp $(BASE) build/parent/base/build/
	@echo 'zone_start = _bss_end; ASSERT(zone_start < 0x29d00, "no room for zone")' >build/parent/game/zone.ld
	@echo 'void step(void); void program(void) { step(); }' | $(CC) $(FLAGS) -x c -c - -o build/parent/build/game.program.o
	@echo 'extern unsigned char zone_start[]; void step(void) { *zone_start = 42; }' | \
	    $(CC) $(FLAGS) -x c -c - -o build/parent/build/engine/step.program.o
	@cd build/parent && $(abspath $(LD)) -O0 --threads=1 -T base/src/mini.ld -T game/zone.ld \
	    $(addprefix base/,$(BASE)) build/game.program.o build/engine/step.program.o -o build/game.elf
	@$(COPY) -O binary build/parent/build/game.elf build/parent/build/game.bin
	@cmp -n 12288 build/app.bin build/parent/build/game.bin && echo 'PASS linker preserved parent build prefix'
.PHONY: mutants-art test-art-guards test-stage-power
test: test-art-guards test-stage-power
test-art-guards test-stage-power: build/app.bin build/synthetic.bin
test-art-guards:
	python3 tests/guards.py Guards.test_decoder_bounds Guards.test_stamp_bounds Guards.test_panel_failure Guards.test_redraw \
	    Guards.test_reset_waits Guards.test_rejected_progress
test-stage-power:
	python3 tests/guards.py Guards.test_stage_power
.PHONY: test-evidence test-readings test-quiet test-faults test-recheck test-p33 mutants-recheck mutants-trial
test: test-evidence test-recheck test-p33
test-evidence: test-readings test-quiet test-faults
test-readings test-quiet test-faults: build/app.bin build/test-trial.bin
test-readings:
	python3 tests/hardware.py Evidence
test-quiet:
	python3 tests/hardware.py Quiet
test-faults: build/trial-synthetic.bin
	python3 tests/hardware.py Faults
test-recheck test-p33: build/app.bin build/synthetic.bin
test-recheck:
	python3 tests/guards.py Guards.test_frozen Guards.test_frozen_install Guards.test_late_freeze Guards.test_accumulating \
	    Guards.test_total_install Guards.test_latch_barrier Guards.test_idle_9600 Guards.test_consent
test-p33:
	python3 tests/guards.py Guards.test_p33_session
.PHONY: mutants-trust mutants-gap mutants-gap-degraded mutants-trust-report
mutants: mutants-trust mutants-gap mutants-gap-degraded mutants-trust-report
.PHONY: mutants-clock mutants-exit mutants-clock-trial mutants-stopwatch mutants-screen mutants-report
mutants: mutants-clock mutants-exit mutants-clock-trial mutants-stopwatch mutants-screen mutants-report
.PHONY: mutants-erase mutants-receiver
mutants: mutants-erase mutants-receiver
mutants: mutants-uart mutants-flash mutants-entry mutants-art mutants-recheck mutants-trial
mutants-trial mutants-clock-trial mutants-stopwatch mutants-screen mutants-report mutants-gap mutants-gap-degraded mutants-trust-report: build/app.bin build/test-trial.bin
	python3 tests/mutants.py $(@:mutants-%=%) "$(CC)" "$(LD)" "$(COPY)" "$(FLAGS) -DTRIAL -Idemo" \
	    $(TRIAL_OBJECTS) build/trial.program.o
mutants-art: build/art-$(THEME).h
mutants-erase mutants-receiver mutants-uart mutants-flash mutants-entry mutants-art mutants-recheck mutants-clock mutants-exit mutants-trust: build/app.bin build/synthetic.bin
	python3 tests/mutants.py $(@:mutants-%=%) "$(CC)" "$(LD)" "$(COPY)" "$(FLAGS)" \
	    $(filter-out build/hash.o,$(BASE)) build/synthetic.o build/app.program.o

# Rebuild only the fallback shifter with real extra instructions per bit.
# Keep Timer 2, UART events and the CPU running on the same time base.
build/slow-lcd.o: src/lcd.c src/internal.h include/mini.h | build
	sed '/unsigned mask=128/a\        for (volatile unsigned pause=0; pause<6; pause++) {}' $< >build/slow-lcd.c
	$(CC) $(FLAGS) -c build/slow-lcd.c -o $@
build/screen-slow.elf: $(filter-out build/hash.o build/lcd.o,$(CORE)) build/slow-lcd.o build/synthetic.o build/art-mm9pdy.o build/app.program.o src/mini.ld
	$(LD) $(LINK_FLAGS) -T src/mini.ld -Map=build/screen-slow.map $(filter %.o,$^) -o $@
.PHONY: test-slow-panel
test-art: test-slow-panel test-art-guards
test-slow-panel: build/app.bin build/screen-slow.bin
	python3 tests/artwork.py SlowPanel

.PHONY: test-wiring
test: test-wiring
test-wiring: build/app.bin build/synthetic.bin
	python3 tests/guards.py Guards.test_select Guards.test_lock Guards.test_disable_fault

# One complete stock-rate exchange per process. Keep the independent
# consent, switch and diagnostic probes schedulable alongside them.
FAULT_CABLE := $(addprefix test-9600-,Ignored Stuck Slow Late)
.PHONY: $(FAULT_CABLE) test-degraded test-gap test-gap-degraded test-trust-report
test: $(FAULT_CABLE) test-degraded test-gap test-gap-degraded test-trust-report
$(FAULT_CABLE) test-degraded: build/app.bin build/synthetic.bin
$(FAULT_CABLE):
	python3 tests/clock.py $(@:test-9600-%=%).test_cable
test-degraded:
	python3 tests/clock.py $(foreach f,Ignored Stuck Slow Late,$(f).test_glitch $(f).test_consent)
test-gap test-gap-degraded test-trust-report: build/app.bin build/test-trial.bin
test-gap:
	python3 tests/hardware.py Companion.test_gap
test-gap-degraded:
	python3 tests/hardware.py Companion.test_ignored
test-trust-report:
	python3 tests/hardware.py Companion.test_late Companion.test_stuck Companion.test_slow

# Reuse the ordinary probes that need neither the private host nor stock fixtures.
.PHONY: test-public test-public-display test-public-board test-public-clock test-public-art
# Recheck the published demo at the end of the public suite.
.PHONY: test-prefix test-public-guards test-public-receiver
test: test-prefix test-public-receiver
.PHONY: test-public-drawing
test-public: test-public-drawing
test-public-drawing: build/app.bin
	python3 tests/drawing.py
	python3 tests/drawing_preview.py
.PHONY: test-public-input
test-public-input: build/app.bin
	python3 tests/input.py
	python3 tests/input_preview.py
.PHONY: test-modules
test-modules: build/app.bin
	python3 tests/modules.py
test-public: override export OWNER_TOOLS :=
test-public: test-public-input test-public-preview test-modules test-public-guards test-public-receiver test-link \
             test-public-display test-public-board test-public-clock test-public-art \
             test-clock-trial test-gap test-gap-degraded test-trust-report
test-prefix test-public: build/app.bin
	python3 tests/prefix.py $(THEME)
test-public-display: test-display
test-public-receiver: build/app.bin build/synthetic.bin
	python3 tests/receiver.py
test-public-guards: build/app.bin build/synthetic.bin
	python3 tests/linked.py Guards
test-public-board: build/app.bin build/test-trial.bin
	python3 tests/hardware.py Hardware.test_levels_watchdog_and_off Hardware.test_panel_reset_mux_mode_and_bytes \
	    Trial.test_silent_spi_manual_retry Evidence.test_probe_select Evidence.test_protection_and_dma \
	    Hardware.test_uart_setup_latch_while_panel_dead Trial.test_before_probe Trial.test_diagnostics_and_menu \
	    Quiet Faults.test_ping_during_fault_line
test-public-clock: build/app.bin build/synthetic.bin
	python3 tests/clock.py Clock.test_gaps Clock.test_rollover Clock.test_identical_lows Clock.test_fallback_origin \
	    Clock.test_short Clock.test_healthy_spi Trust $(foreach f,Ignored Stuck Slow Late,$(f).test_glitch)
test-public-art: build/app.bin build/screen-mm9pdy.bin build/screen-plain.bin
	python3 tests/artwork.py Branded.test_art_budget Branded.test_stall_at_last_pixel Plain.test_art_budget Plain.test_anonymous_default

# Check paths once, including when running an individual group.
ifneq ($(filter-out test-link test-prefix,$(checks))$(filter preview,$(build_goals)),)
$(call required,$(CPU_EMU)/pi32v2_emu/__init__.py,CPU_EMU)
$(call required,$(MINI_EMU)/uv5rmini_emu/__init__.py,MINI_EMU)
ifeq ($(shell command -v cc),)
$(error Missing host C compiler (cc) for the emulators)
endif
endif
public := test-modules test-link test-prefix test-display test-quiet test-public% test-clock-trial test-gap test-gap-degraded test-trust-report \
          mutants-erase mutants-receiver mutants-trial \
          mutants-trust mutants-gap mutants-gap-degraded mutants-trust-report \
          mutants-clock-trial mutants-stopwatch mutants-screen mutants-report
ifneq ($(filter-out $(public),$(checks)),)
private := br23_crypt.py br23_flash.py br23_loader.py br23_ufw.py guard.py base_builds.json \
           layout_facts.py layouts.json patches/patchbase.py kplug_update.py build.py version_name.py \
           emu/spi.py br23_synth.py
$(foreach file,$(private),$(call required,$(OWNER_TOOLS)/$(file),OWNER_TOOLS for private test support))
endif

.PHONY: test-public-cable
test-public: test-public-cable
test-public-cable: build/app.bin build/synthetic.bin build/test-trial.bin build/trial-synthetic.bin
	PI32V2_LLVM="$(PI32V2_LLVM)" OWNER_TOOLS= python3 tests/cable_tool.py
