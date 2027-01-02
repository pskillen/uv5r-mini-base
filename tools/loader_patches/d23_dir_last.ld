/* SPDX-License-Identifier: MIT */
/* Write the directory page last so an interrupted rewrite can restart.
 * A power cut during that page itself can still defeat cable recovery. */
ENTRY(d23_dir_last)
flash_write = 0xD13C;
SECTIONS {
  . = 0xD680;
  .text : { *(.text .text.*) }
  /DISCARD/ : { *(.comment) *(.note*) *(.eh_frame*) *(.riscv.attributes) *(.data*) *(.bss*) *(.rodata*) }
}
