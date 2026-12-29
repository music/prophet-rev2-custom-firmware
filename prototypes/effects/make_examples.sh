#!/bin/bash
# make_examples.sh -- build the effect prototypes and render files to listen to.
# Usage: make_examples.sh <output folder> [dry recording ...]
# Without recordings it uses three built-in synth sounds. Any audio file ffmpeg reads will do.
# Set STOCK_EFFECTS=<work folder>/stock_effects.c, made by sharc_checks/run_checks.sh, to render
# the stock effects beside the new ones. Needs a C compiler and ffmpeg.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
OUT=${1:?output folder}
shift
STOCK=${STOCK_EFFECTS:-}
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$OUT"
"${CC:-cc}" -O2 -w -I"$HERE" -o "$WORK/render" "$HERE/render.c" "$HERE/new_effects.c" "${STOCK:-$HERE/no_stock.c}" -lm

raw_to_wav() { # raw file, wav file
	ffmpeg -v error -y -f f32le -ar 44100 -ac 2 -i "$1" -c:a pcm_s24le "$2"
}

render() { # sound, number and label, then the arguments of render.c after the file names
	local sound=$1 label=$2 kind=$3
	shift 3
	case $kind in stock-*) [ -n "$STOCK" ] || return 0 ;; esac
	"$WORK/render" "$kind" "$WORK/$sound.raw" "$WORK/out.raw" "$@"
	raw_to_wav "$WORK/out.raw" "$OUT/${sound}_$label.wav"
}

SOUNDS=""
if [ $# -eq 0 ]; then
	for s in pad pluck bass; do
		"$WORK/render" make $s "$WORK/$s.raw"
		SOUNDS="$SOUNDS $s"
	done
else
	n=0
	for f in "$@"; do
		n=$((n + 1))
		ffmpeg -v error -y -i "$f" -f f32le -ar 44100 -ac 2 "$WORK/rec$n.raw"
		SOUNDS="$SOUNDS rec$n"
	done
fi

for s in $SOUNDS; do
	render $s 0_dry dry 0 0 0 1
	# Same knob positions on both, as an existing program would have
	render $s 1a_reverb_stock stock-reverb 170 63 0.35 6
	render $s 1b_reverb_hall hall 170 64 0.35 6
	# Similar decay times, so only the character differs (measured: stock 1.5 s, hall 1.5 s)
	render $s 2a_reverb_stock_same_length stock-reverb 170 63 0.35 6
	render $s 2b_reverb_hall_same_length hall 52 64 0.35 6
	render $s 3a_delay_stock stock-bbd 380 70 0.35 6
	render $s 3b_delay_warm bbd2 380 70 0.35 6
	render $s 4a_long_delay_stock stock-bbd 750 95 0.35 9
	render $s 4b_long_delay_warm bbd2 750 95 0.35 9
done
ls "$OUT"
