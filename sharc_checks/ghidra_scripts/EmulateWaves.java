import ghidra.app.emulator.EmulatorHelper;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.*;
import ghidra.program.model.listing.*;

import java.io.*;

/*
 * Emulate all five LFO shape routines of a build, reached through its own jump
 * table, with the registers and memory the real LFO loop would provide.
 * Args: [0] = output file, [1] = where the control comes from:
 *   stock (stock random, no control), param (patch parameter),
 *   split (parameter fixed at 96, the rest as modulation), over (as split, times 3)
 *
 * Output: DATA shape control tick phase stored exit R1 F2bits R15 now prev steps clean
 * where exit is the address the routine returned to and clean = 1 if it left every
 * register it does not own untouched.
 */
public class EmulateWaves extends GhidraScript {
	private static final long TABLE = 0xb341e, WHEEL = 0xb624d, FRAME = 0xbd000;
	private static final long PHASE = 0xb330e, LEVEL = 0xb334e, NOW = 0xb3396, PREV = 0xb6800;
	private static final long PARAMS = 0xb6000, DEST = 0xb7000;
	private static final long BACK = 0x127a5f, BACK_LEVEL = 0x127a6b;
	private static final String[] KEEP = { "R3", "R5", "R6", "R7", "R9", "R10", "R11", "R13", "R14",
		"I0", "I1", "I4", "I12", "I14", "I15", "M0", "M1", "M5", "M6", "M7", "M13" };

	private AddressSpace dm;
	private AddressSpace sw;
	private EmulatorHelper e;
	private String source;

	/*
	 * Write one 32-bit data word.
	 * Data addresses count words; Ghidra offsets count bytes.
	 */
	private void poke(long word, long v) throws Exception {
		e.writeMemory(dm.getAddress(word * 4),
			new byte[] { (byte) (v >> 24), (byte) (v >> 16), (byte) (v >> 8), (byte) v });
	}

	/*
	 * Read one 32-bit data word as signed.
	 * LFO levels are bipolar.
	 */
	private int peek(long word) throws Exception {
		byte[] b = e.readMemory(dm.getAddress(word * 4), 4);
		return (b[0] & 255) << 24 | (b[1] & 255) << 16 | (b[2] & 255) << 8 | (b[3] & 255);
	}

	/*
	 * Put distinct values in every register the loop relies on.
	 * Real values where the routines read them, markers elsewhere so damage shows.
	 */
	private void setUp() throws Exception {
		long[] v = { 0x33, 0x96, 0xffffffe1L, 0x1f, 0x3, 0x7, 0x1c, 0xdd, 0x7ffffff,
			0xb3700, PHASE, NOW, 0xb3399, PARAMS + 0x20, 0x7ffffff, 0x100, 0x5, 0, 1, 0xffffffffL, 0 };
		for (int i = 0; i < KEEP.length; i++) {
			e.writeRegister(KEEP[i], v[i]);
		}
		e.writeRegister("I2", DEST);
		e.writeRegister("I3", LEVEL);
		e.writeRegister("I5", PARAMS + 0x46);
		e.writeRegister("I6", FRAME);
		e.writeRegister("R0", 0);
	}

	/*
	 * Put the control where the build looks for it: the parameter, or parameter plus modulation.
	 * The mod wheel value next to them is junk that must have no effect.
	 */
	private void setControl(int control) throws Exception {
		boolean fromParam = source.equals("param");
		float target = control == 0 ? 0 : (control - 64) / 63f;
		float rest = (target - 32 / 63f) / 2 * (source.equals("over") ? 3 : 1);
		boolean mixed = source.equals("split") || source.equals("over");
		poke(WHEEL, 99);
		poke(PARAMS + 0x46 + 134, fromParam ? control : mixed ? 96 : 17);
		poke(DEST + 34, mixed ? Float.floatToIntBits(rest) & 0xffffffffL : 0);
	}

	/*
	 * Run one routine once and print the result line.
	 * Stops at either place where the stock loop resumes.
	 */
	private void tick(PrintWriter pw, long entry, int shape, int control, int n, long phase, long r15)
			throws Exception {
		setUp();
		e.writeRegister("R15", r15);
		poke(PHASE, phase);
		setControl(control);
		poke(LEVEL, 0x12345678);
		long[] before = new long[KEEP.length];
		for (int i = 0; i < KEEP.length; i++) {
			before[i] = e.readRegister(KEEP[i]).longValue();
		}
		e.writeRegister(e.getPCRegister(), entry);
		int steps = 0;
		long pc = entry;
		while (pc != BACK && pc != BACK_LEVEL) {
			if (steps++ > 400 || !e.step(monitor)) {
				pw.println("ERROR " + shape + " " + e.getLastError() + " pc " + Long.toHexString(pc));
				throw new IOException("emulation failed");
			}
			pc = e.getExecutionAddress().getOffset() / 2;
		}
		int clean = 1;
		for (int i = 0; i < KEEP.length; i++) {
			if (e.readRegister(KEEP[i]).longValue() != before[i]) {
				clean = 0;
				pw.println("CHANGED " + KEEP[i] + " shape " + shape);
			}
		}
		pw.println("DATA " + shape + " " + control + " " + n + " " + phase + " " + peek(LEVEL) + " " +
			Long.toHexString(pc) + " " + e.readRegister("R1").intValue() + " " +
			e.readRegister("R2").intValue() + " " + e.readRegister("R15").longValue() + " " + peek(NOW) +
			" " + peek(PREV) + " " + steps + " " + clean);
	}

	@Override
	public void run() throws Exception {
		dm = currentProgram.getAddressFactory().getAddressSpace("dm");
		sw = currentProgram.getAddressFactory().getAddressSpace("sw");
		source = getScriptArgs()[1];
		boolean stock = source.equals("stock");
		try (PrintWriter pw = new PrintWriter(getScriptArgs()[0])) {
			for (long a = 0x12c000; !stock && a < 0x12c200; a++) {
				Instruction i = getInstructionAt(sw.getAddress(a * 2));
				if (i == null && getInstructionContaining(sw.getAddress(a * 2)) == null &&
					getShort(sw.getAddress(a * 2)) != 0 && disassemble(sw.getAddress(a * 2))) {
					i = getInstructionAt(sw.getAddress(a * 2));
				}
				if (i != null) {
					pw.println("  " + i.getAddress() + "  " + i);
				}
			}
			int[] controls = { 0, 1, 16, 32, 48, 63, 64, 65, 80, 96, 112, 127 };
			for (int shape = stock ? 4 : 0; shape < 5; shape++) {
				long entry = stock ? 0x12822c : getInt(dm.getAddress((TABLE + shape) * 4)) & 0xffffffffL;
				pw.println("SHAPE " + shape + " ENTRY " + Long.toHexString(entry));
				disassemble(sw.getAddress(entry * 2));
				e = new EmulatorHelper(currentProgram);
				for (int control : controls) {
					poke(FRAME - 0x1a, 0xfe000000L);
					poke(FRAME - 0x1e, 0x0bb38435L);
					poke(FRAME - 0x1f, 0x3619636bL);
					poke(FRAME - 0x26, 0x0bb38435L);
					poke(FRAME - 0x28, 0x3619636bL);
					poke(PARAMS + 0x46 - 0x11, 100);
					poke(PARAMS + 0x46 - 9, 77);
					poke(DEST, 0x3e000000L);
					poke(NOW, 123456789);
					poke(PREV, -200000000);
					long r15 = 0x12345678;
					int ticks = shape == 4 ? 16 * 32 : 256;
					for (int n = 0; n < ticks; n++) {
						long phase = shape == 4 ? (long) (n % 32) << 22 : ((long) n << 19) + (n * 7919L & 0xffff);
						tick(pw, entry, shape, control, n, phase, r15);
						r15 = e.readRegister("R15").longValue();
					}
				}
				if (shape == 4) {
					poke(PARAMS + 0x46 - 0x11, 150);
					long r15 = 0x12345678;
					for (int n = 0; n < 32; n++) {
						tick(pw, entry, 5, 127, n, (long) n << 20, r15);
						r15 = e.readRegister("R15").longValue();
					}
				}
				e.dispose();
			}
		}
	}
}
