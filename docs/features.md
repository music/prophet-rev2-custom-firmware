# Using the features

## LFO Shape Mod

Press MISC PARAMS and scroll past Split Point. After the stock `Layer A: B1 P1 A` screen come `LFO 1 Shape Mod` to
`LFO 4 Shape Mod`, from -63 to +63. 0 is the normal shape.

**On the `Layer A: B1 P1 A` screen, only scroll.** That is a stock function: changing its value loads a layer from
another program over your edits.

| Wave | Below 0 | Above 0 |
|---|---|---|
| Triangle, saw, reverse saw | Rounder | Clipped, up to 4 times the drive |
| Square | Narrower | Wider |
| Random | Glides between values on a curve | Glides in straight lines |

* Each layer has its own settings, saved with the program.
* `LFO1 Shape` to `LFO4 Shape` are at the end of the destination lists of the LFOs, Env 3, the mod matrix, the fixed
  sources and the sequencer. Modulation is per voice and is added to the menu setting. A full amount from a one-way source
  covers the whole range, so small amounts are the useful ones.
* At an LFO's highest speed, random stays as it is in stock.
* On official firmware, programs that use these settings should load with them reset to normal. This was read from the
  code, not tested.
* Sending these four parameters as NRPN is untested.

## Osc Slop

The knob and the detuning are unchanged. Each voice's drift now also moves its cutoff and the attack, decay and release of
its filter and amp envelopes. A sharp voice is brighter and faster. At full Slop the limits are 16 cutoff steps and 12
envelope steps, though it usually stays well below them. Slop at 0 adds nothing.

As in stock, the drift starts at zero when you switch the synth on and takes a few minutes to build up.

## Hall reverb (effect type Reverb)

* **Param 1:** length, from about 0.9 to 11.7 seconds.
* **Param 2:** tone, dark to bright.
* **Mix** and modulation of all three work as before.

The same settings give a longer tail than the stock reverb.

## Warm BBD delay (effect type BBD Delay)

Mono in, stereo repeats that drift apart. Repeats get darker each time and saturate softly.

* **Param 1:** time. Clock sync works as before.
* **Param 2:** feedback. **Above about 105 to 112 the repeats never die out**, by design. Keep the volume low at first.

## Patch Recall

Change a program as much as you like, then return to the saved version at once and for good.

* Hold MISC PARAMS and press COMPARE, or send **MIDI CC 80** with any value.
* Both layers come back, including the sequencer. BPM stays where you put it. There is no undo.
* Held notes and effect tails carry on, unless you had changed something that restarts them, such as the effect type or
  the arpeggiator.
* If COMPARE is lit, it is turned off first.
* CC 80 needs MIDI Control on and MIDI Param Rcv not set to Off. A button that sends one value when pressed and another when
  released triggers it twice.

## Multi Mode channel fix

In Multi Mode, layer B listens one channel above the global channel. Official 1.2.5 gets this wrong at the top of the range:

| Global channel | Layer B, official | Layer B, fixed |
|---|---|---|
| 15 | 1 | 16 |
| 16 | 2 | 1 |

Fixed for both USB and DIN.

## Program number in Multi Mode

With Multi Mode on, a MIDI program change loads one layer. Official firmware shows the new name but keeps the old number at
the top of the screen. Now each layer remembers its own number, and the screen shows the one of the layer you are viewing:
press EDIT LAYER B to see layer B's.

* The Write page and stepping through programs start from the number on the screen, so they now start from the right one.
* If you view both layers at once, you see layer A's number.
* With Multi Mode off, the screen works as before.
