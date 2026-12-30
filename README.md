# Rev'd Up: A Prophet Rev2 custom firmware

Build modified firmware for the Sequential Prophet Rev2 from your own copy of the official OS 1.2.5, and use the same
tools and notes to make your own changes.

**This repository contains no firmware.** You download the official update from Sequential; the scripts here patch it on
your computer. Unofficial project, not affiliated with or supported by Sequential.

> **Flashing modified firmware is at your own risk.** All of this has been tested on exactly one synth: a 16-voice Rev2
> desktop. It has not been tried on a keyboard or an 8-voice model. Read [docs/flashing.md](docs/flashing.md) before
> you flash anything, and have a MIDI DIN connection ready, because recovery does not work over USB.

## What the build adds

| Feature | What it does |
|---|---|
| LFO Shape Mod | A continuous shape control for each LFO, in Misc Params and as a per-voice modulation destination |
| Osc Slop | Also drifts each voice's filter cutoff and envelope times, not just its tuning |
| Hall reverb | Replaces the stock Reverb |
| Warm BBD delay | Replaces the stock BBD Delay |
| Patch Recall | MISC PARAMS + COMPARE (or MIDI CC 80) returns to the saved program without cutting notes |
| Multi Mode fix | Layer B now listens on the right MIDI channel when the global channel is 15 or 16 |
| Program number fix | In Multi Mode, the Program number and bank at the top of the screen now follows MIDI program changes, per layer |

How to use each one: [docs/features.md](docs/features.md). Some existing programs will sound different: those that use
Osc Slop, Reverb or BBD Delay.

### LFO Shape Mod at a glance

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/lfo_shape_mod_dark.svg">
  <img src="docs/images/lfo_shape_mod_light.svg" alt="Triangle, saw, reverse saw, square and random LFO waves at five Shape Mod settings from -63 to +63, drawn over the stock wave. Negative settings round the triangle and saws, narrow the square and make random glide on a curve. Positive settings clip, widen and glide in straight lines.">
</picture>

## Build it

You need Python 3.9 or later and nothing else.

1. Download OS 1.2.5 from [Sequential's Rev2 page](https://sequential.com/support/download/prophet-rev2-operating-system/)
   and unzip it. You need `Rev2_Main_1.2.5.0.0.syx`. Any other version is refused.
2. Run:

   ```
   python3 build.py path/to/Rev2_Main_1.2.5.0.0.syx
   ```

3. The result is `out/rev2_custom.syx`. The script says whether that exact file has been tested on a real synth.
4. Follow [docs/flashing.md](docs/flashing.md).

To leave something out, use `--without` with any of `slop`, `hall`, `bbd`, `recall` and `number`:

```
python3 build.py path/to/Rev2_Main_1.2.5.0.0.syx --without hall bbd
```

## Change it

Start with [docs/making-changes.md](docs/making-changes.md). It has a five-minute first edit, then explains how to add
code to either processor.

| Read | For |
|---|---|
| [docs/how-it-works.md](docs/how-it-works.md) | The chips, the update file, the memory map and where there is free space |
| [docs/pic32.md](docs/pic32.md) | Menus, buttons, MIDI, parameters: tables and function addresses |
| [docs/sharc.md](docs/sharc.md) | LFOs, modulation, effects: addresses, rules for new code, setting up Ghidra |

| Folder | Contents |
|---|---|
| `rev2fw/` | The features, one file each, and the patching code they share. `layout.py` shows who owns which memory |
| `tests/` | Runs the menu, MIDI and start-up code of a build in an emulator |
| `sharc_checks/` | Runs the sound code of a build in Ghidra's emulator |
| `tools/` | Disassembler and search tool, unpacker, program backup |
| `prototypes/effects/` | The two effects as plain C, to listen to and change on a computer first |

## Contributing

Never commit firmware, in whole or in part: no `.syx` files, no extracted images, no disassembly or decompiler output,
no translated stock code. `.gitignore` blocks the usual names. Before you push, also run:

```
python3 tools/check_no_firmware.py path/to/Rev2_Main_1.2.5.0.0.syx
```

Say what you measured, what you only emulated and what you inferred. Several wrong ideas in this project's history
survived because that was left out.

## License

Copyright (C) 2026 the contributors to this project.

The code and documentation here are free software: you can redistribute and modify them under the terms of the
[GNU General Public License](LICENSE), version 3 or, at your option, any later version. They come with no warranty.

This covers only what is in this repository. The official firmware belongs to Sequential, and so does most of any file you
build with it, so do not share built firmware. Share your changes to the source instead.
