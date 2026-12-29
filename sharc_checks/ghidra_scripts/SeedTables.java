import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.symbol.*;

/*
 * Disassemble every target of the SHARC program's jump tables and record the
 * jump references. Exists because Ghidra does not resolve this compiler's
 * "load from table, JUMP (M13,I12)" idiom, which hid the SPI register handlers,
 * the parameter handlers and all five LFO shape routines.
 * Table rows: {data address, entry count, address of the indirect jump}.
 */
public class SeedTables extends GhidraScript {
	private static final long[][] TABLES = {
		{ 0xb32e4, 9, 0x124371 }, { 0xb2ee7, 10, 0 }, { 0xb2f0c, 45, 0 },
		{ 0xb32fe, 16, 0 }, { 0xb341e, 5, 0x1278d8 }, { 0xb3423, 32, 0 },
		{ 0xb5eec, 184, 0x129bae }, { 0xb5fa4, 132, 0x12a0b5 },
	};

	@Override
	public void run() throws Exception {
		AddressSpace dm = currentProgram.getAddressFactory().getAddressSpace("dm");
		AddressSpace sw = currentProgram.getAddressFactory().getAddressSpace("sw");
		int seeded = 0;
		for (long[] t : TABLES) {
			for (int i = 0; i < t[1]; i++) {
				long target = getInt(dm.getAddress((t[0] + i) * 4)) & 0xffffffffL;
				Address a = sw.getAddress(target * 2);
				if (getInstructionAt(a) == null && disassemble(a)) {
					seeded++;
				}
				if (t[2] != 0) {
					Instruction jump = getInstructionAt(sw.getAddress(t[2] * 2));
					if (jump != null) {
						jump.addMnemonicReference(a, RefType.COMPUTED_JUMP, SourceType.USER_DEFINED);
					}
				}
			}
		}
		println("seeded " + seeded);
		analyzeChanges(currentProgram);
	}
}
