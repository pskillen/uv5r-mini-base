/* SPDX-License-Identifier: MIT */
.section .entry,"ax"
.global _start
_start:
 cli
 r0 = icfg
 r1 = -769
 r0 = r0 & r1
 icfg = r0
 r0 = 0x2bd00
 sp = r0
 ssp = sp
 goto boot

.global mini_update
mini_update:
 cli
 r0 = icfg
 r1 = -769
 r0 = r0 & r1
 icfg = r0
 r0 = 0x2bd00
 sp = r0
 ssp = sp
 goto recovery

.section .handoff,"ax"
.global rom_exit
rom_exit:
 cli
 r0 = 0x10c20
 sp = r0
 ssp = sp
 r0 = 0x11020
 usp = r0
 goto clock_exit

.global rom_jump
rom_jump:
 r0 = 0x10c20
 sp = r0
 ssp = sp
 r0 = 0x110000
 reti = r0
 r0 = 0
 r1 = 0
 r2 = 0
 r3 = 0
 r4 = 0
 r5 = 0
 r6 = 0
 r7 = 0
 r8 = 0
 r9 = 0
 r10 = 0
 r11 = 0
 r12 = 0
 r13 = 0
 r14 = 0
 r15 = 0
 rets = r0
 rete = r0
 retx = r0
 psr = r0
 rti
