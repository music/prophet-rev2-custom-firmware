import ghidra.app.emulator.EmulatorHelper;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.*;
import ghidra.program.model.listing.*;

import java.io.*;
import java.util.*;

/*
 * Run the hall reverb of rev2fw/hall_reverb.py in Ghidra's SHARC emulator, entered through the stock address.
 * Exists to check the built program independently of the assembler and of the C translation.
 * Args: output file, blocks per layer. Lines written:
 *   CODE    address, disassembled instruction
 *   KNOB    base, modulation, stored tone value (stock tone handler with its shortened ending)
 *   STEPS   instructions executed for one block
 *   OUT     layer, block, 32 samples
 *   STRAY / REG   anything changed that must not be
 */
public class EmulateHall extends GhidraScript {
	private static final long ENTRY = 0x128264, CODE = 0x12c480, IN = 0xb3bb2, OUT = 0xb3bf2;
	private static final long STOCK = 0xb2be2, LEVEL = 0xb3b28, LOW = 0xb2000, HIGH = 0xbe000;
	private static final long FRAME = 0xbd000, STACK = 0xbcf00;
	private static final String[] KEEP = { "R3", "R5", "R6", "R7", "R9", "R10", "R11", "R13", "R14", "R15",
		"I0", "I1", "I2", "I3", "I5", "I8", "I9", "I10", "I11", "I14", "I15",
		"M0", "M1", "M2", "M3", "M5", "M6", "M7", "M8", "M9", "M10", "M11", "M13", "M14", "M15" };
	private AddressSpace dm;
	private AddressSpace sw;
	private EmulatorHelper e;
	private int seed = 12345;
	private int steps;

	/*
	 * Write one 32-bit data word.
	 * Data addresses count words; Ghidra offsets count bytes.
	 */
	private void poke(long word, int v) throws Exception {
		e.writeMemory(dm.getAddress(word * 4), new byte[] { (byte) (v >> 24), (byte) (v >> 16), (byte) (v >> 8), (byte) v });
	}

	/*
	 * Read a block of 32-bit data words.
	 * One bulk read keeps the before/after comparison fast.
	 */
	private int[] peek(long word, int count) throws Exception {
		byte[] b = e.readMemory(dm.getAddress(word * 4), count * 4);
		int[] out = new int[count];
		for (int i = 0; i < count; i++) {
			out[i] = (b[4 * i] & 255) << 24 | (b[4 * i + 1] & 255) << 16 | (b[4 * i + 2] & 255) << 8 | b[4 * i + 3] & 255;
		}
		return out;
	}

	/*
	 * Run from an address up to, not including, the function's return instruction.
	 * Registers hold what compiled code expects, and recognisable junk elsewhere.
	 */
	private void run(PrintWriter pw, long from, int layer, int r8, int r12) throws Exception {
		Map<String, Long> kept = new HashMap<>();
		for (int i = 0; i < KEEP.length; i++) {
			long v = 0x01010101L * (i + 1);
			switch (KEEP[i]) {
				case "M5": case "M13": v = 0; break;
				case "M6": case "M14": v = 1; break;
				case "M7": case "M15": v = 0xffffffffL; break;
			}
			e.writeRegister(KEEP[i], v);
			kept.put(KEEP[i], v);
		}
		e.writeRegister("I6", FRAME);
		e.writeRegister("I7", STACK);
		e.writeRegister("R4", layer);
		e.writeRegister("R8", r8 & 0xffffffffL);
		e.writeRegister("R12", r12 & 0xffffffffL);
		poke(FRAME - 1, 0x124353);
		e.writeRegister(e.getPCRegister(), from);
		long pc = from;
		for (steps = 0; !getInstructionAt(sw.getAddress(pc * 2)).toString().startsWith("JUMP (M14,I12)"); steps++) {
			if (steps > 200000 || !e.step(monitor)) {
				throw new IOException("stuck at " + Long.toHexString(pc) + " " + e.getLastError());
			}
			pc = e.getExecutionAddress().getOffset() / 2;
			if (getInstructionAt(sw.getAddress(pc * 2)) == null) {
				disassemble(sw.getAddress(pc * 2));
			}
		}
		for (String r : KEEP) {
			if (e.readRegister(r).longValue() != kept.get(r)) {
				pw.println("REG " + r + " " + Long.toHexString(from));
			}
		}
		if (e.readRegister("I6").longValue() != FRAME || e.readRegister("I12").longValue() != 0x124353) {
			pw.println("REG frame or return address");
		}
	}

	/*
	 * Next noise sample, from a generator that is trivial to repeat in C.
	 */
	private float noise() {
		seed = seed * 1103515245 + 12345;
		return (seed >> 16) / 65536f;
	}

	@Override
	public void run() throws Exception {
		dm = currentProgram.getAddressFactory().getAddressSpace("dm");
		sw = currentProgram.getAddressFactory().getAddressSpace("sw");
		int blocks = Integer.parseInt(getScriptArgs()[1]);
		for (long a : new long[] { ENTRY, CODE, 0x128748 }) {
			disassemble(sw.getAddress(a * 2));
		}
		e = new EmulatorHelper(currentProgram);
		try (PrintWriter pw = new PrintWriter(getScriptArgs()[0])) {
			pw.println("ENTRY " + getInstructionAt(sw.getAddress(ENTRY * 2)));
			InstructionIterator it = currentProgram.getListing().getInstructions(sw.getAddress(CODE * 2), true);
			while (it.hasNext()) {
				Instruction i = it.next();
				pw.println("CODE " + Long.toHexString(i.getAddress().getOffset() / 2) + " " + i);
			}
			for (float base : new float[] { 0f, 6400f, 12700f }) {
				for (float mod : new float[] { -9000f, 0f, 3000f }) {
					for (int layer = 0; layer < 2; layer++) {
						poke(STOCK + 63 * layer + 0x10, Float.floatToIntBits(mod));
						run(pw, 0x128748, layer, Float.floatToIntBits(base), 0);
						pw.println("KNOB " + base + " " + mod + " " + Float.intBitsToFloat(peek(STOCK + 63 * layer + 0x11, 1)[0]));
					}
				}
			}
			for (int layer = 0; layer < 2; layer++) {
				poke(STOCK + 63 * layer + 0x19, 0);
				poke(LEVEL + layer, Float.floatToIntBits(1f));
				for (int b = 0; b < blocks; b++) {
					// both knobs move, so every coefficient path is exercised
					poke(STOCK + 63 * layer + 0x8, Float.floatToIntBits(b % 7 * 0.14f));
					poke(STOCK + 63 * layer + 0x11, Float.floatToIntBits(b % 5 * 3175f));
					for (int i = 0; i < 32; i++) {
						poke(IN + i, Float.floatToIntBits(noise()));
					}
					int[] before = peek(LOW, (int) (HIGH - LOW));
					run(pw, ENTRY, layer, (int) IN, (int) OUT);
					int[] after = peek(LOW, (int) (HIGH - LOW));
					for (int i = 0; i < after.length; i++) {
						long a = LOW + i;
						boolean ours = a >= 0xb6f80 && a < 0xb7040 && (a < 0xb6f80 || a >= 0xb6fc0 || (a - 0xb6f80) / 32 == layer);
						boolean fine = ours || a >= OUT && a < OUT + 32 || a == STOCK + 63 * layer + 0x19 || a >= FRAME - 64 && a < FRAME;
						if (after[i] != before[i] && !fine) {
							pw.println("STRAY " + Long.toHexString(a));
						}
					}
					pw.println("STEPS " + steps);
					StringBuilder line = new StringBuilder("OUT " + layer + " " + b);
					for (int x : peek(OUT, 32)) {
						line.append(" ").append(Float.intBitsToFloat(x));
					}
					pw.println(line);
				}
				for (int a : peek(layer == 0 ? 0xc8000 : 0xe8000, 64)) {
					if (a != 0) {
						pw.println("STRAY past the delay memory");
					}
				}
			}
		} catch (Exception x) {
			println("ERROR " + x);
			throw x;
		}
		e.dispose();
	}
}
