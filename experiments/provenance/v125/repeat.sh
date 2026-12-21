#!/bin/sh
# Repository root. Input: compiler, expected compiler hash, study 122 and 124 parent, fresh destination.
set -eu
export PYTHONDONTWRITEBYTECODE=1
v=experiments/provenance
test "$(sha256sum "$1" | cut -d' ' -f1)" = "$2"
mkdir "$4"
for family in 122 124; do
  case "$family" in
    122) pin=35b5c2c950a15b17844c1bf2a75b3a2fe86fefee568973c8fca5fb6e7a9efb3a ;;
    124) pin=af6fea04bdda4c56e91f1e2a4ab9d9b143151bab18ef9e777a9e89b10d6061f1 ;;
  esac
  d="$4/$family"
  for mode in --freeze '' --audit; do
    python3 "$v/v123/probe123.py" "$1" "$3/$family" "$d" --binary-pin "$2" --pin "$pin" $mode
  done
  python3 "$v/v123/score.py" "$d" "$3/$family"
done
