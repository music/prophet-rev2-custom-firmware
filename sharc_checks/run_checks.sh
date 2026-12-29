#!/bin/bash
# run_checks.sh -- run the SHARC side of a build in Ghidra's emulator and judge the results.
#
# Usage: sharc_checks/run_checks.sh <official.syx> <build folder> <Ghidra folder> <empty work folder>
#
# The build folder is the output of build.py, made with all features. Ghidra needs the SHARC
# extension: see docs/sharc.md. Also needs Python 3 and a C compiler. Takes several minutes.
# The work folder will contain Sequential's code in several forms. Never share it.
set -u
OFFICIAL=${1:?official firmware file}; BUILD=${2:?build folder}; GHIDRA=${3:?Ghidra folder}; W=${4:?work folder}
HERE=$(cd "$(dirname "$0")" && pwd)
PROTO=$HERE/../prototypes/effects
CC=${CC:-cc}
export PYTHONDONTWRITEBYTECODE=1
mkdir -p "$W" && W=$(cd "$W" && pwd) || exit 1
if [ -n "$(ls -A "$W")" ]; then echo "The work folder must be empty: $W"; exit 1; fi
BAD=0

verdict() { # exit status, name
	if [ "$1" -eq 0 ]; then echo "PASS $2"; else echo "FAIL $2"; BAD=1; fi
}

emulate() { # output name, boot stream, script, extra arguments
	local name=$1 stream=$2 script=$3
	shift 3
	mkdir -p "$W/ghidra_$name"
	"$GHIDRA/support/analyzeHeadless" "$W/ghidra_$name" T -import "$stream" -noanalysis -scriptPath "$HERE/ghidra_scripts" \
		-postScript "$script" "$W/$name.txt" "$@" > "$W/$name.log" 2>&1
	if grep -qE "ERROR|No load spec" "$W/$name.log" || [ ! -s "$W/$name.txt" ]; then
		echo "FAIL $script did not finish: see $W/$name.log"
		BAD=1
	fi
}

NEW=$BUILD/rev2_custom.ldr
STOCK=$W/unpacked/sharc.ldr
python3 "$HERE/../tools/unpack.py" "$OFFICIAL" "$W/unpacked" > /dev/null || exit 1

echo "Disassembling the stock program..."
mkdir -p "$W/ghidra_listing"
"$GHIDRA/support/analyzeHeadless" "$W/ghidra_listing" T -import "$STOCK" -scriptPath "$HERE/ghidra_scripts" \
	-postScript SeedTables.java -postScript DumpSharc.java "$W" listing > "$W/listing.log" 2>&1
test "$(wc -l < "$W/listing.txt")" -gt 10000
verdict $? "disassembly of the stock program"

echo "Emulating the build..."
emulate waves_param "$NEW" EmulateWaves.java param &
emulate waves_split "$NEW" EmulateWaves.java split &
emulate waves_stock "$STOCK" EmulateWaves.java stock &
wait
emulate matrix "$NEW" EmulateMatrix.java &
emulate slop "$NEW" EmulateSlop.java &
wait
emulate hall "$NEW" EmulateHall.java 400 &
emulate bbd "$NEW" EmulateBbd.java 1600 &
wait

python3 "$HERE/judge_waves.py" "$W/waves_param.txt" "$W/waves_split.txt" "$W/waves_stock.txt"; verdict $? "LFO Shape Mod"
python3 "$HERE/judge_matrix.py" "$W/matrix.txt"; verdict $? "modulation destinations"
python3 "$HERE/judge_slop.py" "$W/slop.txt"; verdict $? "Osc Slop"

test "$(grep -c '^OUT' "$W/hall.txt")" -eq 800 && ! grep -qE '^(STRAY|REG)' "$W/hall.txt"
verdict $? "hall: runs on both layers and changes nothing else"
python3 "$HERE/check_listing.py" "$BUILD/hall.lst" "$W/hall.txt" "$W/listing.txt"; verdict $? "hall: disassembly equals source"
python3 "$HERE/compare_cost.py" "$W/hall.txt" "$W/listing.txt"; verdict $? "hall: cheaper than the stock reverb"
test "$(grep -c '^OUT' "$W/bbd.txt")" -eq 3200 && ! grep -qE '^(STRAY|REG)' "$W/bbd.txt"
verdict $? "BBD: runs on both layers and changes nothing else"
python3 "$HERE/check_listing.py" "$BUILD/bbd.lst" "$W/bbd.txt" "$W/listing.txt"; verdict $? "BBD: disassembly equals source"
awk '/^STEPS/ && $2 > m { m = $2 } END { print "most instructions in one block:", m, "(stock reverb: 4595)"; exit !(m > 0 && m < 3000) }' "$W/bbd.txt"
verdict $? "BBD: cheaper than the stock reverb"

echo "Comparing the sound with the prototypes..."
translate() { # everything needed to hear and measure the build's own instructions
	python3 "$HERE/translate_stock.py" "$W/listing.txt" "$W/unpacked/sharc_program.bin" "$W/stock_effects.c" &&
		python3 "$HERE/translate_hall.py" "$NEW" "$W/hall.txt" "$W/hall_synth.c" &&
		python3 "$HERE/translate_bbd.py" "$NEW" "$W/bbd.txt" "$W/bbd_synth.c" &&
		$CC -O2 -w -I"$PROTO" -o "$W/render" "$PROTO/render.c" "$PROTO/new_effects.c" "$W/stock_effects.c" -lm || return 1
	for e in hall bbd; do
		$CC -O2 -w -I"$PROTO" -o "$W/check_$e" "$HERE/check_$e.c" "$W/${e}_synth.c" -lm &&
			$CC -O2 -w -I"$PROTO" -o "$W/measure_$e" "$HERE/measure_$e.c" "$W/${e}_synth.c" "$W/stock_effects.c" -lm || return 1
	done
}
translate
verdict $? "translation to C"
for s in pad pluck bass; do "$W/render" make $s "$W/$s.raw"; done
"$W/check_hall"; verdict $? "hall: same sound as the prototype"
"$W/check_bbd" 1.346; verdict $? "BBD: same sound as the prototype"
"$W/measure_hall" "$W/pad.raw" "$W/pluck.raw" "$W/bass.raw"; verdict $? "hall: level, stability, clicks, drift"
"$W/measure_bbd" "$W/pad.raw" "$W/pluck.raw" "$W/bass.raw"; verdict $? "BBD: level, clock sync, stability, clicks"
if [ $BAD -eq 0 ]; then echo "All SHARC checks passed."; else echo "SOMETHING FAILED."; fi
exit $BAD
