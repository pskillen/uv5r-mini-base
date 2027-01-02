/* SPDX-License-Identifier: MIT */
ENTRY(_start)
slot_base = DEFINED(trial_base) ? trial_base : 0x1e00100;
slot_size = DEFINED(trial_size) ? trial_size : 0x77ac8;
slot_end = slot_base + slot_size;
ASSERT(slot_base >= 0x1e00100 && (slot_base & 3) == 0, "bad XIP base")
ASSERT(slot_end <= 0x1e77bc8 && slot_size > 0x3000, "bad XIP slot")
SECTIONS {
  .base slot_base : {
    KEEP(*(EXCLUDE_FILE (*program.o) .entry))
    . = ALIGN(4);
    _boot_chord = .;
    LONG(DEFINED(trial_direct) ? 0 : 1)
    *(EXCLUDE_FILE (*program.o *flash.o) .text .text.* .rodata .rodata.*)
    . = ALIGN(4);
  }
  .ramcode 0x2000100 : AT(ADDR(.base) + SIZEOF(.base)) {
    *(EXCLUDE_FILE (*program.o) .handoff)
    *flash.o(.text .text.* .rodata .rodata.*)
  }
  /* Refuse these inputs even when the parent link allows orphan sections. */
  .reserved 0 (NOLOAD) : { KEEP(*program.o(.entry .handoff .launch .program_text .program_names)) }
  ASSERT(SIZEOF(.reserved) == 0, "reserved recovery section in program")
  _ram_image = LOADADDR(.ramcode);
  _ram_end = 0x100 + SIZEOF(.ramcode);
  ASSERT(_ram_end <= 0x1000, "RAM driver too large")
  ASSERT(_ram_image + SIZEOF(.ramcode) <= (slot_base + 0x2c00), "recovery needs 1 KiB spare")
  .scratch 0x1000 (NOLOAD) : AT(0x1000) {
    _scratch = .;
    *(EXCLUDE_FILE (*program.o) .bss .bss.* COMMON)
    _scratch_end = .;
  }
  ASSERT(_scratch_end <= 0x6000, "recovery RAM full")
  .program (slot_base + 0x3000) : AT((slot_base + 0x3000)) {
    *(.launch)
    *(.program_text .program_names)
    *program.o(.text .text.* .rodata .rodata.*)
    . = ALIGN(4);
  }
  .data 0x6000 : AT(ADDR(.program) + SIZEOF(.program)) {
    _data = .;
    *program.o(.data .data.* .sdata .sdata.*)
    _program_data_end = .;
    *(.data .data.* .sdata .sdata.*)
    _data_end = .;
  }
  ASSERT(_program_data_end == _data_end, "initialised data in recovery")
  _image = LOADADDR(.data);
  /* Test-only last byte. Keep the ordinary application limit unchanged. */
  .fill (slot_end - 1) : AT((slot_end - 1)) { *(.fill) }
  ASSERT(DEFINED(full_slot_test) || SIZEOF(.fill) == 0, "reserved test section: .fill")
  ASSERT(SIZEOF(.fill) <= 1, "slot end marker overflow")
  .bss _data_end (NOLOAD) : {
    _bss = .;
    *(.bss .bss.* COMMON)
    _bss_end = .;
  }
  ASSERT(_image + SIZEOF(.data) <= slot_end, "NRF app slot full")
  ASSERT(_bss_end <= 0x29d00, "program overlaps stack")
  .symtab 0 : { *(.symtab) }
  .strtab 0 : { *(.strtab) }
  .shstrtab 0 : { *(.shstrtab) }
  /DISCARD/ : { *(.comment .note* .eh_frame* .llvm_addrsig) }
}
