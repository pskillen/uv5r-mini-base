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
# Reject quotes before the shell check, and patterns before Make expands them.
define add_source
$(if $(or $(findstring ',$(1)),$(shell printf '%s\n' '$(1)' | LC_ALL=C grep -E '[^a-zA-Z0-9._+/-]|(^|/)-')),\
    $(error Unsupported source path: $(1)))
$(if $(realpath $(1)),,$(error Missing $(2) source: $(1)))
$(foreach obj,$(objects),$(if $(findstring |$(realpath $(1))|,|$(path.$(obj))|),\
    $(error $(1) belongs to both $(owner.$(obj)) and $(2))))
path.$(3) := $$(realpath $(1))
owner.$(3) := $(2)
objects += $(3)
owners += $(3)=$(2)
$(3): $(1) FORCE | build
	$(CC) $(FLAGS) -c $$< -o $$@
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
endif

build/app.elf: $(BASE) $(objects) src/mini.ld FORCE
	$(LD) $(LINK_FLAGS) -T src/mini.ld -Map=build/app.map $(BASE) $(objects) -o $@
build/app.bin: build/app.elf
	$(COPY) -O binary $< $@.tmp && python3 tests/prefix.py $(THEME) $@.tmp && mv $@.tmp $@
