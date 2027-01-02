# SPDX-License-Identifier: MIT
# List modules in link order. For each name, set name_sources, name_requires
# (other module names, if any) and name_help. See tests/modules/modules.mk.
# Avoid the report labels program, helpers, padding, used and free.
available_modules :=

available_modules += input
input_sources := lib/input/input.c
input_help := Debounced key presses, releases and repeats

available_modules += draw text font sprites
draw_sources := lib/draw/draw.c
draw_help := Clipped shapes, masks and eight-row screen updates
text_sources := lib/text/text.c
text_requires := draw
text_help := Measure and draw proportional text at one or two times size
font_sources := lib/font/font.c
font_requires := text
font_help := Seven-row Poster capitals, digits and marks
sprites_sources := lib/sprites/sprites.c
sprites_requires := draw
sprites_help := Packed four-bit pictures with a clear colour
