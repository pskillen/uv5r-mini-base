# SPDX-License-Identifier: MIT
# Walk dependencies to check them, then use catalogue order for the link.
define resolve
$(if $(filter $(2),$(1)),$(error Module cycle: $(strip $(2) $(1))))
$(if $(filter $(available_modules),$(1)),,$(error Unknown module: $(strip $(2) $(1))))
$(1) $(foreach dep,$($(1)_requires),$(call resolve,$(dep),$(strip $(2) $(1))))
endef
requested := $(foreach m,$(MODULES),$(call resolve,$(m)))
selected := $(filter $(requested),$(available_modules))
reserved := $(filter program helpers padding used free,$(selected))
ifneq ($(reserved),)
$(error Module name reserved by sizes: $(reserved))
endif

# Number the objects, never deriving output paths from external source names.
# Recompile even if only a header, a flag or the order of files changed.
define add_source
$(if $(owner.$(realpath $(1))),$(error $(1) belongs to both $(owner.$(realpath $(1))) and $(2)))
$(if $(realpath $(1)),,$(error Missing $(2) source: $(1)))
owner.$(realpath $(1)) := $(2)
objects += $(3)
owners += $(3)=$(2)
$(3): $(1) FORCE | build
endef

objects :=
owners :=
ifeq ($(strip $(PROGRAM))|$(selected),demo/main.c|)
objects := build/app.program.o
owners := build/app.program.o=program
else
program_sources := $(PROGRAM)
$(foreach part,program $(selected),$(foreach src,$($(part)_sources),\
    $(eval $(call add_source,$(src),$(part),build/$(words $(objects)).program.o))))
ifneq ($(objects),)
$(objects):
	$(CC) $(FLAGS) -c $< -o $@
endif
endif

build/app.elf: $(BASE) $(objects) src/mini.ld FORCE
	$(LD) $(LINK_FLAGS) -T src/mini.ld -Map=build/app.map $(BASE) $(objects) -o $@
build/app.bin: build/app.elf
	$(COPY) -O binary $< $@.tmp
	python3 tests/prefix.py $(THEME) $@.tmp
	mv $@.tmp $@
