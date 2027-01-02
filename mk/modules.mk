# SPDX-License-Identifier: MIT
# List modules in link order. For each name, set name_sources, name_requires
# (other module names, if any) and name_help. See tests/modules/modules.mk.
# Avoid the report labels program, helpers, padding, used and free.
available_modules :=

available_modules += input
input_sources := lib/input/input.c
input_help := Debounced key presses, releases and repeats
