# Flashing and recovery

## Before you start

1. **Set up MIDI DIN.** You need a MIDI interface with its output connected to the synth's MIDI In. If a build does not
   start, this is the only way back: USB does not work in recovery mode.
2. **Keep the official `Rev2_Main_1.2.5.0.0.syx` at hand.** It is what you send to go back.
3. **Back up your programs.** An update does not touch the chip that stores them, but modified firmware could.

   ```
   pip install python-rtmidi
   python3 tools/backup_programs.py my_backup --port "Rev2"
   ```

   With a wrong port name it lists the available ones. It reads each program twice and compares. The synth's own
   "dump all banks" sends faster than its output can carry and lost most of the data when we tried it. Sending a
   backup back to the synth has not been tested.
4. **Run the tests** if `build.py` says the file has not been tested on a synth: see
   [making-changes.md](making-changes.md#test-it).

## Flash

Send `out/rev2_custom.syx` exactly like an official update, following the instructions in Sequential's download. SysEx
Librarian (Mac) works; we have not tried other programs. Do not switch off while the display says `Do Not Turn Off!`.

Sequential recommends calibrating after every update: GLOBAL, then Calibrate, then WRITE.

If the counter stops near the end, the synth has rejected a damaged transfer. Switch it off and on: it still has its
previous firmware. Send the file again, more slowly.

## Going back

If the synth works, send the official file the same way.

## If the synth does not start

This has happened to us: no display, no lights. It came back like this:

1. Switch the synth off.
2. Hold **Transpose Down, Transpose Up and Glide** while switching it on. This starts the bootloader.
3. Send a firmware file that is known to work **over MIDI DIN**.
4. Wait for `Done`, then switch off and on.

We did this with our own earlier build. Owners on Sequential's forum report doing it with official update files.

The bootloader can only help while it is intact. It lives in flash that updates never touch, but running code could
erase it. `build.py` therefore refuses builds that contain new flash-writing code. It is a scan, not a proof.

## Rules

* **Never add code that writes the PIC32's internal flash.** There is no way back without it, short of opening the synth
  and using a hardware programmer.
* **A correct checksum does not mean a working build.** The synth accepts any file that arrives intact.
* **Only erased flash (`0xff`) is free space.** Long runs of zeros belong to the FPGA images. Writing there is what
  left our synth dead.
* **Never write to the external flash chip** (functions `0x9d0c5044` and `0x9d0c50e0`) without a tested backup. It
  holds your programs, and an update does not restore it.
