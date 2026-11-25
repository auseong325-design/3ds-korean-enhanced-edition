// 주소가 속한 함수를 디컴파일해 파일로 쓴다. 인자: <출력 파일> <주소(16진)>...
// 주소 앞에 "x:"를 붙이면 디컴파일 대신 그 주소를 참조하는 곳 목록을 쓴다.
import java.io.PrintWriter;

import ghidra.app.decompiler.DecompInterface;
import ghidra.app.decompiler.DecompileResults;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.Function;
import ghidra.program.model.symbol.Reference;
import ghidra.program.model.symbol.ReferenceIterator;

public class K3Decomp extends GhidraScript {
    @Override
    public void run() throws Exception {
        String[] args = getScriptArgs();
        PrintWriter out = new PrintWriter(args[0], "UTF-8");
        DecompInterface ifc = new DecompInterface();
        ifc.openProgram(currentProgram);
        for (int i = 1; i < args.length; i++) {
            String a = args[i];
            if (a.startsWith("x:")) {
                Address addr = toAddr(Long.parseLong(a.substring(2), 16));
                out.println("== xrefs to " + addr);
                ReferenceIterator it = currentProgram.getReferenceManager().getReferencesTo(addr);
                while (it.hasNext()) {
                    Reference r = it.next();
                    Function f = getFunctionContaining(r.getFromAddress());
                    out.println("  " + r.getFromAddress() + " " + r.getReferenceType()
                            + (f != null ? "  in " + f.getName() + "@" + f.getEntryPoint() : ""));
                }
                continue;
            }
            Address addr = toAddr(Long.parseLong(a, 16));
            Function f = getFunctionContaining(addr);
            if (f == null) {
                disassemble(addr);
                f = createFunction(addr, null);
            }
            if (f == null) {
                out.println("== " + a + ": 함수를 만들 수 없다");
                continue;
            }
            DecompileResults res = ifc.decompileFunction(f, 120, monitor);
            out.println("== " + f.getName() + " @ " + f.getEntryPoint() + " (요청 " + a + ", 크기 "
                    + f.getBody().getNumAddresses() + ")");
            out.println(res.decompileCompleted() ? res.getDecompiledFunction().getC() : "디컴파일 실패: " + res.getErrorMessage());
        }
        out.close();
    }
}
