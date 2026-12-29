import ghidra.app.decompiler.DecompInterface;
import ghidra.app.decompiler.DecompileResults;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.listing.*;
import java.io.*;

/*
 * Write the analysed SHARC program out as plain text: a full instruction listing
 * and a decompilation of every function. Exists so the program can be searched
 * with ordinary text tools instead of through the Ghidra GUI.
 * Args: [0] = output directory, [1] = "listing" to skip the decompilation, which is slow.
 */
public class DumpSharc extends GhidraScript {
	@Override
	public void run() throws Exception {
		File dir = new File(getScriptArgs()[0]);
		Listing listing = currentProgram.getListing();
		int count = 0;
		try (PrintWriter pw = new PrintWriter(new File(dir, "listing.txt"))) {
			for (Instruction i : listing.getInstructions(true)) {
				Function f = listing.getFunctionAt(i.getAddress());
				if (f != null) {
					pw.println("\n; ==== " + f.getName() + " @ " + i.getAddress());
				}
				pw.println(i.getAddress() + "  " + i);
				count++;
			}
		}
		if (getScriptArgs().length > 1) {
			println("instructions=" + count);
			return;
		}
		DecompInterface di = new DecompInterface();
		di.openProgram(currentProgram);
		int ok = 0;
		int bad = 0;
		try (PrintWriter pw = new PrintWriter(new File(dir, "decompiled.c"))) {
			for (Function f : listing.getFunctions(true)) {
				DecompileResults r = di.decompileFunction(f, 60, monitor);
				pw.println("// ==== " + f.getName() + " @ " + f.getEntryPoint());
				if (r.decompileCompleted()) {
					pw.println(r.getDecompiledFunction().getC());
					ok++;
				}
				else {
					pw.println("// FAILED: " + r.getErrorMessage());
					bad++;
				}
			}
		}
		println("instructions=" + count + " functions ok=" + ok + " failed=" + bad);
	}
}
