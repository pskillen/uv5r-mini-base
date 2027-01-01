/* SPDX-License-Identifier: MIT */
#include "mini.h"
void program(void) { mini_fault(); }
__attribute__((section(".fill"))) const unsigned char last=0xa5;
