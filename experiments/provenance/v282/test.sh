#!/bin/sh
set -eu
test "$#" = 3
mkdir "$1"
v=experiments/provenance
s=$1/sample
ulimit -s 49152
python3 -B "$v/v163/pack.py" "$s"
python3 -B "$v/v163/pack.py" "$s" --audit
build_panel() {
    python3 -B "$v/v165/panel.py" "$s" "$1" "$2"
    python3 -B "$v/v165/score.py" "$s" "$1" --publish
    python3 -B "$v/v165/score.py" "$s" "$1"
    python3 -B "$v/v165/negative.py" "$s" "$1"
    python3 -B "$v/v165/details.py" "$s" "$1"
}
build_panel "$1/before" "$2"
python3 -B "$v/v229/recount229.py" "$1/before" --hashes
build_panel "$1/after" "$3"
