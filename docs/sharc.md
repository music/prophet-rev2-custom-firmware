# SHARC reference

The ADSP-21479 runs everything that shapes the sound digitally. Program addresses (`0x12....`) count 16-bit words; data
addresses (`0xb....`) count 32-bit words. Almost all of this was read from the code.

## Seeing the program

1. Install [Ghidra](https://ghidra-sre.org) and the [ghidra-sharc extension](https://github.com/aleph-void/AV-Ghidra-SLEIGH-AnalogDevices-SHARC/releases)
   in the matching version. We used Ghidra 12.2.
2. `python3 tools/unpack.py Rev2_Main_1.2.5.0.0.syx work` writes `work/sharc.ldr`. Import that file; the extension
   recognises it.
3. Let Ghidra analyse it, then run `SeedTables.java` from `sharc_checks/ghidra_scripts`. Without it, everything reached
   through jump tables stays hidden, including the LFO shapes. `DumpSharc.java` writes a text listing you can search.

`sharc_checks/run_checks.sh` does all of this by itself and leaves the listing in its work folder. Trust the listing over
the decompiler.

## Timing

Audio runs at 44,100 Hz in blocks of 16 samples. LFOs, envelopes and modulation run once per block: 2756 times a second.
How much processing time is left has never been measured.

## LFOs and modulation

| Address | Contents |
|---|---|
| `0x1278b7` | LFO loop: 16 voices x 4 LFOs |
| `0xb341e` | Jump table: triangle, saw, reverse saw, square, random |
| `0xb330e`, `0xb334e` | Phase (0 to 2^27 - 1) and output of each LFO |
| `0x127304` | Modulation matrix loop: 16 voices x 8 slots |
| `0xb3423` | Jump table of modulation sources 1-22 |
| `0x12883e` | Add a value to a destination: `F4` value, `R8` destination, `R12` voice |
| `0xb3684`, `0xb3694` | Pointers to each voice's destination values: being built, and in use |
| `0xb6028 + layer * 256 + id` | Program parameters as received |
| `0x12a07d` | Handles a changed parameter |

Our build gives every voice 58 destinations instead of 54. A new destination needs a value that some code reads, a larger
array and a name on the PIC32: `rev2fw/lfo_shape.py` shows all three.

## Osc Slop

32 independent drifts, one per voice and oscillator, at `0xb2eac`, in semitones. Each moves slowly towards a random target
within 4 semitones, with a new target about every 48 seconds. The knob scales the result by (value / 128) squared.

## Effects

All 13 effects are ordinary routines, and all can be replaced.

* The table at `0xb2f0c` has 39 entries: 13 parameter handlers, 13 audio routines for layer A, 13 for layer B.
* An audio routine gets `R4` = layer, `R8` = input, `R12` = output. A block is 16 left samples, then 16 right, as
  floats. The output is the effect alone; stock does the mixing.
* Each layer has 32,768 words of delay memory, at `0xc0000` and `0xe0000`. Stock clears it when the effect type changes.
* The effect level, smoothed and modulated, is at `0xb3b28` per layer. Apply it to your output.

| Effect | Audio routine | Notes |
|---|---|---|
| Reverb | `0x128264` | 4595 instructions per block. The plate from Jon Dattorro, *Effect Design Part 1* (JAES, 1997) |
| BBD Delay | `0x124e0b` | Time for each layer at `0xb2f00`, sync included; feedback at `0xb2926` |

Two stock reverbs at once are normal use, so an effect that needs no more than 4595 instructions per block should fit. Our
hall needs 3887 and our delay at most 1987.

## Rules for new code

Use `rev2fw/sharc_asm.py`. It enforces three rules of the chip. **Ghidra's emulator does not notice when they are broken, so
code that breaks them passes every check and may fail on the synth:**

1. The last four instructions of a hardware loop must be in the long 48-bit form.
2. No jump in the last three instructions of a loop.
3. An outer loop must end at least two instructions after an inner one.

Compiled code also relies on these conventions:

* `M5` = 0, `M6` = 1, `M7` = -1, and the same for `M13`, `M14`, `M15`. Never change them.
* `I6` is the frame pointer and `I7` the stack pointer.
* Free to use in a function, as far as we have seen: `R0`, `R1`, `R2`, `R4`, `R8`, `R12`, `I4`, `I12`, `M4`. Save and restore others, as
  `Hall.SAVED` does.

Free memory after our build: program `0x12cf90` to `0x12fdff`, data `0xb7246` to about `0xbbf00`. The stack starts at
`0xbc000`, and no stock code refers to that data area.

## Emulator traps

Ghidra's SHARC emulator ignores `SCALB`. It also mishandles some instructions after a delayed jump or call. The scripts here
stop before the function's return for that reason.
