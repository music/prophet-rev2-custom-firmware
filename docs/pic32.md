# PIC32 reference

Addresses in official OS 1.2.5. To look around, use:

```
pip install capstone
python3 tools/explore.py Rev2_Main_1.2.5.0.0.syx disasm 0x9d0cbd6c 60
python3 tools/explore.py Rev2_Main_1.2.5.0.0.syx callers 0x9d0cbd6c
python3 tools/explore.py Rev2_Main_1.2.5.0.0.syx names params
```

Run it without arguments for all commands. For bigger jobs, `tools/unpack.py` writes the raw image: load it in Ghidra as
MIPS 32-bit little-endian at `0x9d000000`.

## Parameters

A parameter is a 16-bit number with an id. Ids 0-1023 exist per layer, including the sequencer's steps. Loading a
program sends 0-209 to the SHARC.

| Address | Contents |
|---|---|
| `0x8000236c` | Edit buffer: layer A, then layer B at `+0x800`. Two bytes per id |
| `0x8000336c` | Clean copy, made when a program is loaded |
| `0x8000494c` | The copy that COMPARE swaps in |
| `0x9d0ce4b4` | Names: 378 string pointers |
| `0x9d0d69a4` | Limits: 16-bit maximum and default per id. A stored value above the maximum becomes the default on load |
| `0x9d0bf2a4` | Jump table: how to display each id |

Signed parameters are stored with an offset, usually 127. Ids 204-207 were free in stock and are now LFO Shape Mod.
Id 210 looks free, but loading a program does not send it to the SHARC.

| Function | Purpose |
|---|---|
| `0x9d0cbd6c(from_midi, layer, id, value)` | Set a parameter everywhere. For Split Point it cuts all notes before comparing, so compare first yourself |
| `0x9d0cacac(layer, id)` | Read a parameter |
| `0x9d0caf48(id)` | Read a global setting. 2 = MIDI channel, 21 = Multi Mode |
| `0x9d0cc714(...)` | All value changes from menus and knobs |
| `0x9d0caeb0()` | Apply the limits after loading |
| `0x9d0a7a20(menu state, bank, program, force)` | Load a program |
| `0x9d0a6bfc(menu state, bank, program, from layer, to layer, force)` | Load one layer |
| `0x9d0a4ad4(menu state, ?, ?, layer)` | View layer A, B or (2) both |

## Panel and screen

| Address | Contents |
|---|---|
| `0x80014340` | Menu state. `+0x0e` COMPARE lit, `+0x2c` Misc Params position, `+0x36` layer (2 = both), `+0x38` bank, `+0x3a` program |
| `0x9d0abcc4` | Event handler of the normal screen. Event 4 = button, 11 = MIDI |
| `0x9d0abdb0` | Its button table, 35 entries. COMPARE is 31, MISC PARAMS is 32 |
| `0x9d0a0850`, `0x9d0a0908` | The same while MISC PARAMS is held |
| `0x9d0ce974` | Parameter ids on the Misc Params page |
| `0x9d0d0260(row, column, text)` | Draw text |
| `0x9d0e0b54(led, state)` | Switch an LED |

Redirecting a table entry that stock ignores, as Patch Recall does, is the safest way to add a function.

## MIDI

USB and DIN have separate receiving code. The DIN parser is `0x9d0d19a0`. Test changes on both.

CCs go through the table at `0x9d0b0888`, one entry per CC. Those that lead to `0x9d0b0e58` are then looked up in
`0x9d0dfcf0`, 16 bits each, which gives a parameter id or `0xff` for none. Truly unused in stock: 41-63, 66-73, 79-84 and
91-94. We use 80.

## Messages to the SHARC

`0x9d0da644(number << 16 | value)` sends one. `0x9d0e74d8(microseconds)` waits; stock pauses between messages when it
sends a whole program, longer after effect parameters.

| Number | Meaning |
|---|---|
| `id` (0-209) | Parameter, layer A |
| `0x200 + id` | Parameter, layer B |
| `0x402`, `0x415` | Tempo, layers A and B |
| `0x403` - `0x409` | Mod wheel, pitch bend, pressure, CC 74, foot, breath, expression |
| `0x40e` - `0x411` | Restart LFO 1-4 |
| `0x416` | Layer mode |
| `0x419 + voice` | Note |
| `0x429 + voice` | Velocity |
| `0x439 + voice` | Note off |
| `0x449 + voice` | Polyphonic pressure |

Reading back is possible for registers 0 to 7 only. **Reading 8 or above hangs the synth** until you switch it off.
Voice numbers are physical: convert them with `0x9d0e4108`.

## Memory for new variables

Start-up clears or fills every variable listed in the table at `0x9d0dea9c` (address, length, 0 = clear or 1 = copy). The
last one ends at `0x80014d84`, and the stack comes down from `0x80080000`. To add variables, reserve them in
`rev2fw/layout.py` and lengthen that last entry, as `rev2fw/program_number.py` does.
