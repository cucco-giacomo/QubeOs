"""Mappa del progetto: per ogni modulo, docstring breve, classi e funzioni con numero di riga."""
import ast, sys
from pathlib import Path
root = Path(__file__).resolve().parent.parent / "src"
out = []
for f in sorted(root.glob("*.py")):
    src = f.read_text(encoding="utf-8")
    try:
        t = ast.parse(src)
    except SyntaxError as e:
        out.append(f"## {f.name}  !! {e}"); continue
    doc = (ast.get_docstring(t) or "").strip().splitlines()
    out.append(f"## {f.name} ({src.count(chr(10))} righe) — {doc[0] if doc else ''}")
    for n in t.body:
        if isinstance(n, ast.ClassDef):
            meths = [f"{m.name}:{m.lineno}" for m in n.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))]
            out.append(f"  class {n.name}:{n.lineno}  " + " ".join(meths))
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out.append(f"  def {n.name}:{n.lineno}")
Path(sys.argv[1] if len(sys.argv) > 1 else "MAP.txt").write_text("\n".join(out) + "\n", encoding="utf-8")
