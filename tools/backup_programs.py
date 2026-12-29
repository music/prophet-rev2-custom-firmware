#!/usr/bin/env python3
"""
Back up the Rev2's programs one at a time, checking every one.

The synth's own bulk dump drops bytes in the middle of messages (one attempt gave
235 messages, only 2 complete). Its transmit path is known to lose
data once more than 3982 bytes are queued, and one program is 2346, so this script
never has more than one program in flight. It reads each program twice and only
accepts it when both copies are complete and identical.

It only sends dump requests (F0 01 2F 05 bank prog F7); nothing is written to the synth.

Usage: python3 tools/backup_programs.py OUTDIR --port "PORT NAME" [--banks 0-7] [--progs 0-127]
Run it with a wrong port name to see the available ones. Needs `pip install python-rtmidi`.
Sending a program back to the synth has not been tested.
Writes one bank_N.syx per bank. Exits 0 only if every requested program was verified.
"""
import argparse
import os
import sys
import time

import rtmidi

SIZE = 2346
TRIES = 6


def parse_range(text):
	"""
	Turn "3" or "0-7" into a list of integers.
	Exists so a single bank or program can be retried without redoing everything.
	"""
	first, _, last = text.partition('-')
	return list(range(int(first), int(last or first) + 1))


def find_port(midi, name):
	"""
	Return the index of the one port whose name matches exactly.
	Exists so the wrong synth is never asked, and a missing port fails clearly.
	"""
	ports = midi.get_ports()
	if name not in ports:
		raise SystemExit(f"port {name!r} not found; available: {ports}")
	return ports.index(name)


def fetch(out, inp, bank, prog, timeout=3.0):
	"""
	Request one program and return its message, or None if it did not arrive intact.
	Checks length, header, bank/program echo and that all data bytes are 7-bit,
	because the old backup failed by silently losing bytes mid-message.
	"""
	while inp.get_message() is not None:
		pass
	out.send_message([0xF0, 0x01, 0x2F, 0x05, bank, prog, 0xF7])
	end = time.monotonic() + timeout
	while time.monotonic() < end:
		got = inp.get_message()
		if got is None:
			time.sleep(0.001)
			continue
		data = bytes(got[0])
		if data[:4] != b'\xf0\x01\x2f\x02':
			continue
		good = (len(data) == SIZE and data[4] == bank and data[5] == prog
			and data[-1] == 0xF7 and max(data[1:-1]) < 0x80)
		return data if good else None
	return None


def fetch_verified(out, inp, bank, prog):
	"""
	Return a program once two reads in a row agree, or None after TRIES reads.
	Exists because a program dump carries no checksum of its own.
	"""
	previous = None
	for _ in range(TRIES):
		data = fetch(out, inp, bank, prog)
		if data is not None and data == previous:
			return data
		previous = data
		time.sleep(0.02)
	return None


def main():
	"""
	Read the requested programs, write one file per bank and report failures.
	A bank with any failure is saved as .INCOMPLETE.syx so it cannot be mistaken
	for a good backup, and existing files are never overwritten.
	"""
	ap = argparse.ArgumentParser()
	ap.add_argument('outdir')
	ap.add_argument('--banks', type=parse_range, default=parse_range('0-7'))
	ap.add_argument('--progs', type=parse_range, default=parse_range('0-127'))
	ap.add_argument('--port', required=True)
	args = ap.parse_args()
	if not all(0 <= b <= 7 for b in args.banks) or not all(0 <= p <= 127 for p in args.progs):
		raise SystemExit("banks must be 0-7 and programs 0-127")

	out, inp = rtmidi.MidiOut(), rtmidi.MidiIn()
	inp.ignore_types(sysex=False, timing=True, active_sense=True)
	out.open_port(find_port(out, args.port))
	inp.open_port(find_port(inp, args.port))
	time.sleep(0.2)
	os.makedirs(args.outdir, exist_ok=True)

	failed = []
	for bank in args.banks:
		start, good, missing = time.monotonic(), [], []
		for prog in args.progs:
			data = fetch_verified(out, inp, bank, prog)
			if data is None:
				missing.append(prog)
				if not good and len(missing) == 3:
					raise SystemExit(f"bank {bank}: no intact reply to the first 3 programs; stopping")
			else:
				good.append(data)
		span = '' if len(args.progs) == 128 else f"_p{args.progs[0]}-{args.progs[-1]}"
		path = os.path.join(args.outdir, f"bank_{bank}{span}{'.INCOMPLETE' if missing else ''}.syx")
		with open(path, 'xb') as f:
			f.write(b''.join(good))
		print(f"bank {bank}: {len(good)}/{len(args.progs)} verified, "
			f"{time.monotonic() - start:.1f} s -> {path}", flush=True)
		if missing:
			print(f"  MISSING programs: {missing}", flush=True)
			failed.append(bank)
	return 1 if failed else 0


if __name__ == '__main__':
	sys.exit(main())
