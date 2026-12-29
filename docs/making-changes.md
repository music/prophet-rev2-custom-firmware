# Making your own changes

Read the rules in [flashing.md](flashing.md#rules) first.

## A first edit

Change how much Osc Slop moves the filter. In `rev2fw/osc_slop.py`:

```python
CUTOFF_STEPS = 4.0              # cutoff knob steps
```

Set it to `8.0` and build. `build.py` now says the firmware has not been tested, because it is new. Other easy ones:

| What | Where |
|---|---|
| Envelope drift | `ENVELOPE_STEPS` in `osc_slop.py` |
| The CC for Patch Recall | `CC` in `patch_recall.py` (free ones: [pic32.md](pic32.md#midi)) |
| Reverb pre-delay, reflections, drift | `PREDELAY_MS`, `EARLY_MS`, `EARLY_GAIN`, `DEPTH` in `hall_reverb.py` |
| Delay drift and saturation level | `SINE_DEPTH`, `WANDER_DEPTH`, `LEVEL` in `bbd_delay.py` |

The checks compare the build with the original design, so some of them fail after such an edit. That is expected: make
sure the failure is the one you caused, and update the check.

## Test it

```
pip install unicorn
python3 tests/run_tests.py path/to/Rev2_Main_1.2.5.0.0.syx
```

This runs the real start-up, menu, MIDI and recall code of `out/rev2_custom.syx` in an emulator, in under a minute. **Run it
before every flash.** The build that left our synth dead had passed every check we had; `test_boot.py` exists since then.

If you changed SHARC code, run this too. It needs Ghidra ([setup](sharc.md#seeing-the-program)) and a C compiler, and it
takes a while:

```
sharc_checks/run_checks.sh path/to/Rev2_Main_1.2.5.0.0.syx out path/to/ghidra work
```

Both expect a build with all optional features. No emulator covers the sound, the screen, or how much processing time is
left. Test that on the synth: 16 held voices, all LFOs fast, effects on both layers, Slop up. Listen for clicks and
sluggish envelopes.

## Add a PIC32 feature

`rev2fw/patch_recall.py` is the best example, and `rev2fw/channel_fix.py` the smallest.

1. Find the place with `tools/explore.py`. Before overwriting code, run `jumps` on every address in it: a jump into the
   middle of your patch will crash.
2. Write a module with an `apply(image)` function. `image.replace(address, old, new)` stops the build if the old
   instructions are not there. `image.add_words(code)` puts new code in free flash and returns its address.
3. Call it at the end of `Build.__init__` in `rev2fw/firmware.py`, and add it to `OPTIONAL`.

`mips.Code` handles labels and calls. The instruction after every jump or branch runs before the jump: write it out.

## Add or replace an effect

1. **Prototype in C.** `prototypes/effects/new_effects.c` runs at the synth's block size and memory limits.
   `make_examples.sh <folder>` renders files to listen to (needs `ffmpeg`). Getting the sound right is much easier here.
2. **Write the SHARC version** with `sharc_asm.py`, following `bbd_delay.py`. Take unused addresses from `rev2fw/layout.py`
   and add your own there.
3. **Redirect the stock routine:** replace its first instruction with a jump, as `apply()` does in both effects.
4. **Compare** the two, as `sharc_checks/check_bbd.c` does. Then flash.

You will run out of flash first: 996 bytes are left for the SHARC. Raise `NEW_DATA` in `layout.py`, for example to
`0x9D0FE000`. The build tells you if anything no longer fits.

## Ideas we did not build

* Ping-pong delay.
* Patch Recall for one layer, on CC 81 and 82.
* Saving the arpeggiator's HOLD in programs. State at `0x80014394` (A) and `0x80014396` (B), setter `0x9d0a7418`, button
  handler `0x9d0ac738`, cleared on load at `0x9d0a7a6c` and `0x9d0a6c5c`.
* Osc Slop as a modulation source.
