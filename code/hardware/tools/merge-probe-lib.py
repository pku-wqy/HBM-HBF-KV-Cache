"""Group the SIMPLE and INVBUF cells for the Ubuntu ABC mapper's single library input."""
from pathlib import Path
import re
import sys

simple, invbuf, output = map(Path, sys.argv[1:])
base = simple.read_text().rstrip()
extra = invbuf.read_text().rstrip()
cells = re.search(r"^\s*cell\s*\(", extra, re.M)
assert cells and base.endswith("}") and extra.endswith("}")
output.write_text(base[:-1] + "\n" + extra[cells.start():] + "\n")
