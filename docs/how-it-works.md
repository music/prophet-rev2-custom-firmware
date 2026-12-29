# How the Rev2 works

What we know about the hardware and the update file. "Read from the code" means nobody measured it.

## The chips

| Chip | Job |
|---|---|
| PIC32 (MIPS32) | Panel, screen, MIDI, program storage, voice allocation, sequencer. Starts everything else |
| ADSP-21479 (SHARC) | LFOs, envelopes, modulation matrix, effects, Osc Slop |
| Spartan-6 FPGA | 32 oscillator timers (16 voices x 2), a relay to the converters, clocks. Nothing musical to change here |
| Winbond 25Q32 | 4 MB external flash: your programs. Not part of an update |

The PIC32 tells the SHARC about every parameter change over a serial link (SPI1), as `number << 16 | value`.

## The update file

`Rev2_Main_1.2.5.0.0.syx` is a single SysEx message holding the PIC32's entire 1 MB flash:

```
F0 01 2F 7C | 1024 records of 1171 bytes | 2 checksum bytes | F7
```

Each record unpacks to 1024 bytes. There is no encryption and no signature. The only check is the low 14 bits of the sum
of all 16-bit words. `rev2fw/syx.py` reads and writes the format; the official file survives a round trip unchanged.

The FPGA images and the SHARC program are inside, because the PIC32 sends them to those chips at every power-on. That is
why one file can change the LFOs and effects too.

## PIC32 flash, `0x9d000000` to `0x9d0fffff`

| Address | Contents |
|---|---|
| `0x9d001480` - `0x9d04bf73` | FPGA image A (for the LX9 version of the chip) |
| `0x9d04bf74` - `0x9d08c8cb` | FPGA image B (LX4; the one our synth uses) |
| `0x9d08c8cc` - `0x9d09f773` | SHARC boot stream, compressed. Our build uses a copy elsewhere; we have not tried reusing this space |
| `0x9d09f774` - `0x9d0e79eb` | PIC32 code, tables and texts |
| `0x9d0e79ec` - `0x9d0fffff` | Erased, about 98 KB: **the only free space** |

Our build uses the free part like this:

| Address | Contents |
|---|---|
| `0x9d0e8000` - `0x9d0fbc1b` | The new SHARC stream. 996 bytes are left before the next area |
| `0x9d0fc000` - `0x9d0fc593` | Our PIC32 code and tables |
| `0x9d0fc594` - `0x9d0fffff` | Free, about 14 KB |

To give the SHARC more room, raise `NEW_DATA` in `rev2fw/layout.py`. Both areas share the same 14 KB.

## Starting up

The PIC32 loads the FPGA first, then the SHARC, then starts the panel. If the FPGA rejects its image, the PIC32 tries again
forever and nothing else ever starts. `tests/test_boot.py` runs this part.

If the running firmware hits an unhandled error, it stops in an endless loop (`0x9d0bc5f4`) until you switch it off.
