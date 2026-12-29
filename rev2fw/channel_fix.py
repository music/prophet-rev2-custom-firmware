"""
channel_fix.py -- fixes the layer B MIDI channel in Multi Mode.

In Multi Mode, layer B should listen one channel above the global channel, with 16 wrapping
to 1. Stock works that out as `channel % 15` instead of `channel % 16`, so global channel 15
puts layer B on 1 instead of 16, and global channel 16 puts it on 2 instead of 1. USB and DIN
have separate copies of the mistake.
"""

from .mips import V0, V1, ZERO, BEQ, i_type

ANDI = 12
USB_TEST = 0x9D0D1510           # inside "do I accept this channel?", 0x9d0d14c4
USB_OLD = (0x3C038888, 0x34638889)      # the division starts by loading its constant
# Never executed. The values are left over from an early theory about the update checksum and
# are kept only so that the output stays identical to the file that was tested on a synth.
UNREACHABLE = (0x2400E9FF, 0x240000FF, 0x240000FF, 0x24000061, 0x24000000, 0x24000000)
DIN_TEST = 0x9D0D1AD8           # last step of the same division in the DIN parser, 0x9d0d19a0
DIN_OLD = 0x00431023            # v0 = v0 - v1


def apply(image):
	"""
	Correct both copies in a mips.Image.

	USB: jump over the division and take channel & 15. DIN: one instruction is enough, because
	v0 still holds the channel there.
	"""
	image.replace(USB_TEST, USB_OLD, [i_type(BEQ, ZERO, ZERO, 7), i_type(ANDI, V1, V0, 15)])
	rest = USB_TEST + 8
	image.replace(rest, image.read("<6I", rest), UNREACHABLE)
	image.replace(DIN_TEST, [DIN_OLD], [i_type(ANDI, V0, V0, 15)])
