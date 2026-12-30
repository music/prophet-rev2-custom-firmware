"""
layout.py -- who owns which memory. Look here first when adding something.

Everything we add lives in one of the areas below; nothing may overlap. The build stops if
two pieces of SHARC code or data collide, or if flash runs out.
"""

# ---- PIC32 flash, as CPU addresses. Free space is ONLY the erased (0xff) flash from
# 0x9d0e79ec up. The long runs of zeros elsewhere belong to the FPGA images: writing there
# leaves the synth dead at power-on.
FLASH = 0x9D000000
SHARC_STREAM = 0x9D0E8000       # our repacked SHARC program, moved here so that it can grow
NEW_DATA = 0x9D0FC000           # our PIC32 code and tables. Move this up to give the SHARC more room
FLASH_END = 0x9D100000

# ---- PIC32 RAM. The start-up table of variables (0x9d0dea9c) ends at 0x80014d84, there is no heap,
# and the stack comes down from 0x80080000. Nothing in stock refers to the space between.
LAYER_NUMBERS = 0x80014D84      # u16 bank, u16 program for layer A, then for layer B
LAYER_NUMBERS_END = LAYER_NUMBERS + 8

# ---- SHARC program memory, in 16-bit words. The stock program ends at 0x12bff5.
LFO_CODE = 0x12C000             # to about 0x12c200
SLOP_CODE = 0x12C400            # to 0x12c466
HALL_CODE = 0x12C480            # to 0x12cb0a
BBD_CODE = 0x12CB40             # to 0x12cf90; free after that
SHARC_CODE_END = 0x12FE00       # the boot unpacker runs above this while it stores our code

# ---- SHARC data memory, in 32-bit words. 0xb626a-0xbbfff is not referenced by the stock
# program (from reading it, not from measuring). The stack starts at 0xbc000.
LFO_RAM = 0xB6800               # previous random levels, then the enlarged destination arrays
HALL_RAM = 0xB6F80              # to 0xb7121
BBD_RAM = 0xB7140               # to 0xb7246; free after that
SHARC_RAM_END = 0xBBF00
