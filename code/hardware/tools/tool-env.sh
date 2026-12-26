#!/usr/bin/env bash
toolroot="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/tools/usr"
export PATH="$toolroot/bin:$PATH"
export LD_LIBRARY_PATH="$toolroot/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export TCL_LIBRARY="$toolroot/share/tcltk/tcl8.6"
export IVERILOG_BASE="$toolroot/lib/x86_64-linux-gnu/ivl"
