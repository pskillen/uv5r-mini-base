# SPDX-License-Identifier: MIT
available_modules := colour left right
colour_sources := tests/modules/colour.c
colour_help := Pixel value
left_sources := tests/modules/left.c
left_requires := colour
left_help := Initialised pixel
right_sources := tests/modules/right.c
right_requires := colour
right_help := Empty buffer
