import ghidra.app.emulator.EmulatorHelper;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.*;

import java.io.*;
import java.util.*;

/*
 * Check the destination arrays of a build by running the SHARC's own code: the buffer
 * swap, the clear loop, and the routine that adds a modulation to a destination.
 * Exists because LFO Shape Mod moves and widens those arrays. Arg: output file.
 */
public class EmulateMatrix extends GhidraScript {
	private static final long WRITE = 0xb3684, READ = 0xb3694, FLAG = 0xb3443;
	private static final long LOW = 0xb3d00, HIGH = 0xb7400;
	private AddressSpace dm;
	private AddressSpace sw;
	private EmulatorHelper e;

	/*
	 * Write one 32-bit data word.
	 * Data addresses count words; Ghidra offsets count bytes.
	 */
	private void poke(long word, long v) throws Exception {
		e.writeMemory(dm.getAddress(word * 4),
			new byte[] { (byte) (v >> 24), (byte) (v >> 16), (byte) (v >> 8), (byte) v });
	}

	/*
	 * Read one 32-bit data word.
	 * Unsigned, because most of them are addresses here.
	 */
	private long peek(long word) throws Exception {
		byte[] b = e.readMemory(dm.getAddress(word * 4), 4);
		return ((b[0] & 255L) << 24) | (b[1] & 255) << 16 | (b[2] & 255) << 8 | (b[3] & 255);
	}

	/*
	 * Run from one program address to another.
	 * Gives up after a step limit so a wrong branch cannot hang the script.
	 */
	private void runTo(long from, long to) throws Exception {
		e.writeRegister(e.getPCRegister(), from);
		long pc = from;
		for (int n = 0; pc != to; n++) {
			if (n > 20000 || !e.step(monitor)) {
				throw new IOException("stuck at " + Long.toHexString(pc) + " " + e.getLastError());
			}
			pc = e.getExecutionAddress().getOffset() / 2;
		}
	}

	/*
	 * Registers with fixed meanings in the compiled code.
	 * M5 = 0, M6 = 1, M7 = -1 and their program-memory twins.
	 */
	private void setUp() throws Exception {
		String[] names = { "M5", "M6", "M7", "M13", "M14", "M15", "I6", "I7" };
		long[] values = { 0, 1, 0xffffffffL, 0, 1, 0xffffffffL, 0xbd000, 0xbcf00 };
		for (int i = 0; i < names.length; i++) {
			e.writeRegister(names[i], values[i]);
		}
	}

	@Override
	public void run() throws Exception {
		dm = currentProgram.getAddressFactory().getAddressSpace("dm");
		sw = currentProgram.getAddressFactory().getAddressSpace("sw");
		for (long a : new long[] { 0x126cf3, 0x12752b, 0x126d72, 0x12883e, 0x12886c, 0x12887d, 0x128889,
			0x1288a0, 0x1288af, 0x1288ec, 0x128902 }) {
			disassemble(sw.getAddress(a * 2));
		}
		e = new EmulatorHelper(currentProgram);
		try (PrintWriter pw = new PrintWriter(getScriptArgs()[0])) {
			for (int flag = 0; flag < 2; flag++) {
				setUp();
				poke(FLAG, flag);
				runTo(0x126cf3, 0x126d36);
				pw.print("FLAG " + flag + " -> " + peek(FLAG));
				for (long table : new long[] { WRITE, READ }) {
					pw.print(table == WRITE ? " write" : " read");
					for (int v = 0; v < 16; v++) {
						pw.print(" " + Long.toHexString(peek(table + v)));
					}
				}
				pw.println();
				for (long a = LOW; a < HIGH; a++) {
					if (a < 0xb4452 && a >= 0xb3d92 || a >= 0xb6840) {
						poke(a, 0xa5a5a5a5L);
					}
				}
				runTo(0x126d72, 0x126d88);
				long first = 0, last = 0, count = 0;
				for (long a = LOW; a < HIGH; a++) {
					if ((a < 0xb4452 && a >= 0xb3d92 || a >= 0xb6840) && peek(a) == 0) {
						first = first == 0 ? a : first;
						last = a;
						count++;
					}
				}
				pw.println("CLEARED " + count + " " + Long.toHexString(first) + " " + Long.toHexString(last));
				for (int voice = 0; voice < 16; voice++) {
					for (int dest : new int[] { 1, 15, 20, 23, 41, 49, 53, 54, 55, 56, 57 }) {
						setUp();
						poke(0xbceff, 0);
						poke(0xbcfff, 0x124353);
						e.writeRegister("R4", Float.floatToIntBits(0.25f));
						e.writeRegister("R8", dest);
						e.writeRegister("R12", voice);
						e.writeRegister("M3", 7);
						long cell = peek(WRITE + voice) + dest;
						long before = peek(cell);
						runTo(0x12883e, 0x128889);
						pw.println("ADD " + voice + " " + dest + " " + Long.toHexString(cell) + " " +
							before + " " + Float.intBitsToFloat((int) peek(cell)));
					}
				}
			}
		}
		e.dispose();
	}
}
