"""Compare the mapped controller with the two configurations on slide 18."""
import csv
import sys
from pathlib import Path


def load(path):
    with path.open(encoding="utf8") as f:
        return {r["case"]: (int(r["standard_cells"]), int(r["dff_bits"]),
                            float(r["cell_area_um2"])) for r in csv.DictReader(f)}


ref = load(Path(__file__).resolve().parents[1] / "results/controller_area.csv")
got = load(Path(sys.argv[1]))
assert ref.keys() == got.keys()
for name, values in ref.items():
    assert got[name][:2] == values[:2] and abs(got[name][2] - values[2]) < 1e-5, name
parent = got["parent_with_table"]
hit = got["hit_hint_with_table"]
print(f"PASS: additional state {hit[1]-parent[1]} bits, "
      f"additional area {hit[2]-parent[2]:.2f} um^2 ({100*(hit[2]/parent[2]-1):.2f}%)")
