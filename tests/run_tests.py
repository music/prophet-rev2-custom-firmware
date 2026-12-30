#!/usr/bin/env python3
"""
run_tests.py -- run the main processor's side of a build in an emulator, without a synth.

Usage: python tests/run_tests.py <official.syx> [FOLDER]

Tests the build in FOLDER (default: out), which build.py must have made with all features.
Needs `pip install unicorn`. Takes about a minute. Not covered: most of the start-up, real
knobs, the screen, timing, and all sound; see sharc_checks/ for the SHARC side.
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")


def run(name, *args):
	"""
	Run one test in its own process; returns True if it passed.

	The output is shown only on failure, because most of it is progress detail.
	"""
	done = subprocess.run([sys.executable, "-B", os.path.join(HERE, name), *args], capture_output=True, text=True)
	print("%-4s %s" % ("FAIL" if done.returncode else "ok", name))
	if done.returncode:
		print(done.stdout + done.stderr)
	return not done.returncode


def main():
	"""
	Build the comparison files, then run every test even after a failure.

	They are the same source without one feature, for the tests of that feature.
	"""
	if len(sys.argv) < 2:
		sys.exit(__doc__)
	official = sys.argv[1]
	built = os.path.join(sys.argv[2] if len(sys.argv) > 2 else "out", "rev2_custom.syx")
	with tempfile.TemporaryDirectory() as folder:
		for name in ("recall", "number"):
			subprocess.run([sys.executable, "-B", os.path.join(ROOT, "build.py"), official, "--without", name,
				"-o", os.path.join(folder, name)], check=True, stdout=subprocess.DEVNULL)
		results = [
			run("test_format.py", official),
			run("test_boot.py", built, official),
			run("test_params.py", built, official),
			run("test_din_channel.py", built),
			run("test_recall.py", built, os.path.join(folder, "recall", "rev2_custom.syx")),
			run("test_program_number.py", built, os.path.join(folder, "number", "rev2_custom.syx")),
		]
	sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
	main()
