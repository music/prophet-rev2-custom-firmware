#!/usr/bin/env python3
"""
judge_slop.py -- compare the output of ghidra_scripts/EmulateSlop.java with the agreed design.

The expected values are worked out here from the design, not taken from osc_slop.py,
so a wrong constant or destination number there shows up as a failure.

Usage: python3 -I judge_slop.py <emulator output>      exit status 0 = all correct
"""

import math
import sys

CUTOFF_PER_SEMITONE = 4 * 205 / 32768       # 4 knob steps of 205 converter counts
ENVELOPE_PER_SEMITONE = 3 / 128             # 3 knob steps
EXPECTED = {10: CUTOFF_PER_SEMITONE, **{d: ENVELOPE_PER_SEMITONE for d in (29, 30, 33, 34, 37, 38)}}


def main():
	"""
	Check every line of the emulator output and print one verdict per topic.

	Fails if any topic is missing too, so an emulator run that stopped early cannot pass.
	"""
	worst, wrong, cases, off = 0.0, 0, 0, 0
	largest = {"cutoff": 0.0, "envelope": 0.0}
	damage, envelope_bad, envelopes, cutoffs = [], 0, 0, []
	with open(sys.argv[1]) as fh:
		for line in fh:
			p = line.split()
			if p[0] in ("STRAY", "REG"):
				damage.append(line.strip())
			elif p[0] == "CASE":
				cases += 1
				knob, mod, drift = (float(x) for x in p[4:7])
				values = [float(x) for x in p[7:]]
				amount = max(-0.999, min(0.999, knob + mod))
				for destination, value in enumerate(values):
					want = drift * amount * EXPECTED.get(destination, 0)
					worst = max(worst, abs(value - want))
					wrong += abs(value - want) > 1e-6
				off += p[1] == "0" and any(values)
				largest["cutoff"] = max(largest["cutoff"], abs(values[10]) * 32768 / 205)
				largest["envelope"] = max(largest["envelope"], abs(values[29]) * 128)
			elif p[0] == "ENV":
				envelopes += 1
				setting, value, got = int(p[2]), float(p[3]), int(p[4])
				envelope_bad += got != max(0, min(127, setting - math.floor(value * 128)))
			elif p[0] == "CUTOFF":
				cutoffs.append(abs(int(p[2]) - float(p[1]) * 32768) <= 1)
	checks = (
		("%d voice cases match the design (worst error %.1e)" % (cases, worst), cases == 192 and not wrong),
		("Slop at 0 adds exactly nothing", cases and not off),
		("largest movement seen: cutoff %.1f steps, envelopes %.1f steps" % (largest["cutoff"], largest["envelope"]),
			10 < largest["cutoff"] <= 16 and 8 < largest["envelope"] <= 12),
		("no other memory or register changed %s" % damage[:3], not damage),
		("%d stock envelope results as predicted" % envelopes, envelopes == 96 and not envelope_bad),
		("%d stock cutoff results as predicted" % len(cutoffs), len(cutoffs) == 6 and all(cutoffs)),
	)
	for name, ok in checks:
		print("%-4s %s" % ("ok" if ok else "FAIL", name))
	return 0 if all(ok for _, ok in checks) else 1


if __name__ == "__main__":
	sys.exit(main())
