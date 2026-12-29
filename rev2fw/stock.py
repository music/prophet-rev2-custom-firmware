"""
stock.py -- loads the official firmware, which this project does not include.

Every address in this package belongs to one exact version, so any other file is refused.
"""

import hashlib

from . import syx

VERSION = "1.2.5"
FILE_NAME = "Rev2_Main_1.2.5.0.0.syx"
SHA256 = "4d6f05d61139ccae87e48c9fa189af9740daf5a8501e211a306ed4075d30d8c0"
DOWNLOAD = "https://sequential.com/support/download/prophet-rev2-operating-system/"


def load(path):
	"""
	Read the official update file and return its 1 MB image.

	Compares the file's fingerprint first: patching another version would produce a file the
	synth accepts and then fails to run.
	"""
	with open(path, "rb") as fh:
		data = fh.read()
	if hashlib.sha256(data).hexdigest() != SHA256:
		raise SystemExit("%s is not the unmodified official %s (OS %s).\nDownload it from %s" % (
			path, FILE_NAME, VERSION, DOWNLOAD))
	return syx.decode(data)
