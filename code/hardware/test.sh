#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
out=$(realpath -m "${OUT_DIR:-../outputs/rtl}")
mkdir -p "$out"
eda="${ELAR_EDA_ROOT:-../.eda}"
if [[ -f "$eda/tool-env.sh" ]]; then
  source "$eda/tool-env.sh"
fi
compiler=(iverilog)
if [[ -n "${IVERILOG_BASE:-}" ]]; then compiler+=(-B "$IVERILOG_BASE"); fi
run_test() {
  local name=$1
  shift
  "${compiler[@]}" -g2012 -o "$out/$name" "$@"
  (cd "$out" && vvp "./$name")
}
run_test gates rtl/admission.sv rtl/test_gate.sv
run_test zones rtl/promote.sv rtl/tb.sv
run_test front rtl/admission.sv rtl/kv_front.sv rtl/tb_front.sv
if [[ "${1:-}" == replay ]]; then
  "${compiler[@]}" -g2012 -o "$out/replay" rtl/admission.sv rtl/kv_front.sv rtl/tb_replay.sv
  for trace in conversation toolagent; do
    mkdir -p "$out/$trace"
    python3 capture.py .. "$trace" "$out/$trace" > "$out/$trace.log" 2>&1 || {
      tail -n 20 "$out/$trace.log" >&2
      exit 1
    }
    # Icarus Verilog 11 cannot open a non-ASCII absolute path via $fopen.
    (cd "$out/$trace" && vvp ../replay "+file=$trace.vec")
  done
fi
