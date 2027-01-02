/* SPDX-License-Identifier: MIT */
/* Check the three protected entries and cap the erase range. On a VM mismatch,
 * try to restore the staged settings to the first erased sector before refusing. */
ENTRY(d20b_layout_check)
flash_read = 0x9320;
dir_head_check = 0xAC4E;
find_record = 0xAEB4;
update_type_check = 0xB9E8;
plain_read = 0xCEF2;
flash_write = 0xD13C;
SECTIONS {
  . = 0xD528;
  .text : { *(.text .text.*) }
  d20b_layout = ALIGN(4);
  /DISCARD/ : { *(.comment) *(.note*) *(.eh_frame*) *(.riscv.attributes) *(.data*) *(.bss*) *(.rodata*) }
}
