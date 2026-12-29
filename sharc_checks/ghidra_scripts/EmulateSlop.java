import ghidra.app.emulator.EmulatorHelper;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.*;
import ghidra.program.model.listing.*;

import java.io.*;
import java.util.*;

/*
 * Run the Osc Slop routine of rev2fw/osc_slop.py, then the stock code that uses its results.
 * Exists to check the routine independently of the assembler that produced it.
 * Arg: output file. Lines written:
 *   CODE    address, disassembled instruction
 *   CASE    case, voice, layer, knob, slop modulation, drift, then the voice's 58 values
 *   STRAY   any data word changed outside the values being built
 *   REG     any register changed that must survive
 *   STEPS   instructions executed from the hook to the return
 *   ENV     stage, setting, modulation, resulting table index
 *   CUTOFF  modulation, change of the converter value (positive = lower voltage number)
 */
public class EmulateSlop extends GhidraScript {
	private static final long WRITE = 0xb3684, READ = 0xb3694, FLAG = 0xb3443;
	private static final long KNOB = 0xb2ece, DRIFT = 0xb2eac, MODE = 0xb2ee1, MAP = 0xb4452;
	private static final long HOOK = 0x126d88, BACK = 0x126d8f, CODE = 0x12c400;
	private static final long LOW = 0xb2000, HIGH = 0xb7800;
	private static final String[] KEEP = { "R3", "R5", "R6", "R7", "R9", "R10", "R11", "R13", "R14", "R15",
		"I0", "I1", "I2", "I3", "I6", "I7", "I8", "I9", "I10", "I11", "I14", "I15",
		"M0", "M1", "M2", "M3", "M5", "M6", "M7", "M8", "M9", "M10", "M11", "M13", "M14", "M15" };
	private AddressSpace dm;
	private AddressSpace sw;
	private EmulatorHelper e;
	private int steps;

	/*
	 * Write one 32-bit data word.
	 * Data addresses count words; Ghidra offsets count bytes.
	 */
	private void poke(long word, long v) throws Exception {
		e.writeMemory(dm.getAddress(word * 4),
			new byte[] { (byte) (v >> 24), (byte) (v >> 16), (byte) (v >> 8), (byte) v });
	}

	/*
	 * Write one float as a data word.
	 * Every slop quantity is a float.
	 */
	private void pokeFloat(long word, float v) throws Exception {
		poke(word, Float.floatToIntBits(v));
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
	 * Run from one program address to another.
	 * Gives up after a step limit so a wrong branch cannot hang the script.
	 */
	private void runTo(long from, long to) throws Exception {
		e.writeRegister(e.getPCRegister(), from);
		long pc = from;
		for (steps = 0; pc != to; steps++) {
			if (steps > 20000 || !e.step(monitor)) {
				throw new IOException("stuck at " + Long.toHexString(pc) + " " + e.getLastError());
			}
			pc = e.getExecutionAddress().getOffset() / 2;
		}
	}

	/*
	 * Registers with fixed meanings in the compiled code, and recognisable junk elsewhere.
	 * The junk shows whether the routine relies on or damages anything it should not.
	 */
	private void setUp() throws Exception {
		for (int i = 0; i < KEEP.length; i++) {
			e.writeRegister(KEEP[i], 0x01010101L * (i + 1));
		}
		String[] names = { "M5", "M6", "M7", "M13", "M14", "M15", "I6", "I7" };
		long[] values = { 0, 1, 0xffffffffL, 0, 1, 0xffffffffL, 0xbd000, 0xbcf00 };
		for (int i = 0; i < names.length; i++) {
			e.writeRegister(names[i], values[i]);
		}
	}

	/*
	 * One full pass of the routine for one buffer half and one voice-to-layer list.
	 * Random but repeatable knobs, drifts and modulation; case 0 has Slop fully off.
	 */
	private void runCase(PrintWriter pw, int number, Random random) throws Exception {
		setUp();
		poke(FLAG, number & 1);
		runTo(0x126cf3, 0x126d36);
		int mode = number % 3 * 16;
		poke(MODE, mode);
		float[] knob = new float[2], drift = new float[32], mod = new float[16];
		int[] layer = new int[16];
		for (int l = 0; l < 2; l++) {
			int value = number == 0 ? 0 : number == 1 ? 127 : random.nextInt(128);
			knob[l] = (value / 128f) * (value / 128f);
			pokeFloat(KNOB + l, knob[l]);
		}
		for (int i = 0; i < 32; i++) {
			drift[i] = random.nextFloat() * 8 - 4;
			pokeFloat(DRIFT + i, drift[i]);
		}
		for (int v = 0; v < 16; v++) {
			layer[v] = random.nextInt(2);
			poke(MAP + mode + v, layer[v]);
			mod[v] = number < 2 ? 0 : random.nextFloat() * 3 - 1.5f;
			pokeFloat((peek(READ + v, 1)[0] & 0xffffffffL) + 49, mod[v]);
		}
		runTo(0x126d72, HOOK);
		setUp();
		int[] before = peek(LOW, (int) (HIGH - LOW));
		Map<String, Long> kept = new HashMap<>();
		for (String r : KEEP) {
			kept.put(r, e.readRegister(r).longValue());
		}
		runTo(HOOK, BACK);
		pw.println("STEPS " + steps);
		for (String r : KEEP) {
			if (e.readRegister(r).longValue() != kept.get(r)) {
				pw.println("REG " + r);
			}
		}
		if (e.readRegister("R2").longValue() != 0 || e.readRegister("R1").longValue() != 16 ||
			e.readRegister("I5").longValue() != 0xb623c) {
			pw.println("REG R1, R2 or I5 wrong on return");
		}
		int[] after = peek(LOW, (int) (HIGH - LOW));
		long start = peek(WRITE, 1)[0] & 0xffffffffL;
		for (int i = 0; i < after.length; i++) {
			if (after[i] != before[i] && (LOW + i < start || LOW + i >= start + 16 * 58)) {
				pw.println("STRAY " + Long.toHexString(LOW + i));
			}
		}
		for (int v = 0; v < 16; v++) {
			StringBuilder line = new StringBuilder("CASE " + number + " " + v + " " + layer[v] + " " +
				knob[layer[v]] + " " + mod[v] + " " + drift[2 * v]);
			for (int x : peek(peek(WRITE + v, 1)[0] & 0xffffffffL, 58)) {
				line.append(" ").append(Float.intBitsToFloat(x));
			}
			pw.println(line);
		}
	}

	/*
	 * Feed modulation values to the stock instructions that turn them into envelope speeds.
	 * Attack, decay and release each have their own copy of that code.
	 */
	private void runEnvelopes(PrintWriter pw) throws Exception {
		float[] values = { 0f, -0f, 0.0234375f, -0.0234375f, 0.05f, -0.05f, 0.09365625f, -0.09365625f };
		for (int setting : new int[] { 0, 5, 64, 127 }) {
			for (float value : values) {
				for (int stage = 0; stage < 3; stage++) {
					setUp();
					e.writeRegister("I4", 0xb7000);
					e.writeRegister("M4", 0);
					pokeFloat(0xb7000, value);
					e.writeRegister("R7", 31);
					e.writeRegister("R2", setting);
					e.writeRegister("R8", 0);
					e.writeRegister("R4", 127);
					e.writeRegister("I10", 0xb7001);
					poke(0xbd000 - 0x1c, 0xb4780);
					poke(0xbd000 - 0x2a, 127);
					e.writeRegister("R12", 127);
					long from = stage == 0 ? 0x12796b : stage == 1 ? 0x1279ad : 0x127a28;
					long to = stage == 0 ? 0x12797f : stage == 1 ? 0x1279c5 : 0x127a39;
					if (stage == 2) {
						e.writeRegister("R4", 0);
					}
					runTo(from, to);
					pw.println("ENV " + stage + " " + setting + " " + value + " " + e.readRegister("M4").intValue());
				}
			}
		}
	}

	/*
	 * Feed modulation values to the stock cutoff sum, with every other contribution at zero.
	 * The result is how far the converter value moves from the unmodulated one.
	 */
	private void runCutoff(PrintWriter pw) throws Exception {
		for (float value : new float[] { 0f, -0f, 0.0250244140625f, -0.0250244140625f, 0.1f, -0.1f }) {
			setUp();
			e.writeRegister("I0", 0xb7000);
			pokeFloat(0xb7000 + 10, value);
			poke(0xbd000 - 0x14, 0);
			for (String r : new String[] { "R3", "R8", "R12", "R6" }) {
				e.writeRegister(r, 0);
			}
			e.writeRegister("I5", 0xb7100);
			e.writeRegister("M3", 0);
			poke(0xb7100, 0);
			e.writeRegister("R5", 0x3f7fff58L);
			e.writeRegister("R7", 31);
			e.writeRegister("R9", 40000);
			runTo(0x127f99, 0x127fae);
			pw.println("CUTOFF " + value + " " + (40000 - e.readRegister("R9").intValue()));
		}
	}

	@Override
	public void run() throws Exception {
		dm = currentProgram.getAddressFactory().getAddressSpace("dm");
		sw = currentProgram.getAddressFactory().getAddressSpace("sw");
		for (long a : new long[] { 0x126cf3, 0x12752b, 0x126d72, HOOK, CODE, 0x12796b, 0x1279ad, 0x127a28, 0x127f99 }) {
			disassemble(sw.getAddress(a * 2));
		}
		e = new EmulatorHelper(currentProgram);
		try (PrintWriter pw = new PrintWriter(getScriptArgs()[0])) {
			InstructionIterator it = currentProgram.getListing().getInstructions(sw.getAddress(CODE * 2), true);
			while (it.hasNext()) {
				Instruction i = it.next();
				pw.println("CODE " + Long.toHexString(i.getAddress().getOffset() / 2) + " " + i);
			}
			Random random = new Random(2026);
			for (int number = 0; number < 12; number++) {
				runCase(pw, number, random);
			}
			runEnvelopes(pw);
			runCutoff(pw);
		} catch (Exception x) {
			println("ERROR " + x);
			throw x;
		}
		e.dispose();
	}
}
