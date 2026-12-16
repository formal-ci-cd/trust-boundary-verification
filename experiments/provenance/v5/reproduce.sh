#!/bin/sh
set -eu
export PYTHONDONTWRITEBYTECODE=1
S=experiments/provenance/v5
B=$1
R=$2
mkdir "$R"
python3 "$S/single.py" "$R/single"
python3 "$S/regions.py" "$R/regions"
python3 "$S/paths.py" "$R/paths"
python3 "$S/operands.py" "$R/operands"
python3 "$S/operands.py" "$R/aligned" aligned
for method in bdd sat;do
    for suite in operands aligned paths single regions;do
        runner=$suite
        if [ "$suite" = aligned ];then runner=operands; fi
        if [ "$suite" = regions ];then
           python3 "$S/regions.py" "$B" "$R/regions" "$R/regions-original-$method" "$method" original
           python3 "$S/regions.py" "$B" "$R/regions" "$R/regions-$method" "$method" completed
        else
           python3 "$S/$runner.py" "$B" "$R/$suite" "$R/$suite-$method" "$method"
        fi
    done
done
python3 "$S/audit.py" "$R"
python3 "$S/crosscheck.py" "$R"
