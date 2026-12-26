#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
root=$PWD
out=$(realpath -m "${1:-../outputs/area}")
mkdir -p "$out"
eda=$(realpath "${ELAR_EDA_ROOT:-../.eda}")
source "$eda/tool-env.sh"
work=$(mktemp -d)
cp "$root"/rtl/{admission,kv_front,tb_front}.sv "$work/"
cd "$work"
sha256sum *.sv > "$out/inputs.sha256"
iverilog -B "$IVERILOG_BASE" -g2012 -s tb_front -o tb admission.sv kv_front.sv tb_front.sv
vvp tb > "$out/front.log"
tail -1 "$out/front.log"
lib="$eda/asap7-lib/source"
ln -s "$lib"/*SIMPLE_RVT_TT*.lib comb.lib
ln -s "$lib"/*INVBUF_RVT_TT*.lib inv.lib
ln -s "$lib"/*SEQ_RVT_TT*.lib seq.lib
python3 "$eda/merge-probe-lib.py" comb.lib inv.lib cells.lib
sha256sum cells.lib seq.lib >> "$out/inputs.sha256"
# Same front-end, FIFO and handshake. Suppress unused policy-specific outputs only.
sed -e 's/\.KIND(4)/.KIND(0)/' -e "s/assign parent_query=pid;/assign parent_query=32'd0;/" -e "s/assign hint_latched=request_hint;/assign hint_latched=1'b0;/" kv_front.sv > always_front.sv
sed -e 's/\.KIND(4)/.KIND(2)/' -e "s/assign hint_latched=request_hint;/assign hint_latched=1'b0;/" kv_front.sv > dual_front.sv
printf 'case,standard_cells,dff_bits,cell_area_um2\n' > "$out/area.csv"
run_synth() {
 local label=$1 src=$2 opts=$3
 yosys -p "read_verilog -sv admission.sv $src; $opts synth -top kv_front -flatten -noabc; check; dfflibmap -liberty seq.lib; abc -exe berkeley-abc -liberty cells.lib; stat -liberty cells.lib -liberty seq.lib" > "$label.log"
 tail -n 65 "$label.log" > "$out/$label.log"
 python3 - "$label" >> "$out/area.csv" <<'PY'
import re,sys
name=sys.argv[1]
s=open(name+'.log').read().split('Printing statistics.')[-1]
n=int(re.search(r'Number of cells:\s+(\d+)',s)[1])
bb=int('slot_meta is unknown' in s)
assert bb==int(name.endswith('no_table'))
assert s.count('Area for cell type')==bb
dff=sum(map(int,re.findall(r'^\s+DFF\S+\s+(\d+)\s*$',s,re.M)))
print(name,n-bb,dff,re.search(r'Chip area for module .*?:\s+(\S+)',s)[1],sep=',')
PY
 tail -1 "$out/area.csv"
}
run_synth hit_hint_no_table kv_front.sv 'blackbox slot_meta;'
run_synth always always_front.sv ''
run_synth hit_hint_with_table kv_front.sv ''
run_synth parent_with_table dual_front.sv ''

python3 "$root/check_area.py" "$out/area.csv"
