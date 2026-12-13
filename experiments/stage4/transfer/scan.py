"""Compare alerts in frozen synthetic cases. No scenario input to scanners."""
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys

from fixtures import HERE, MODES, sha
sys.path.insert(0, str(HERE.parent/'holdout'))
from compare import checked_run, locations, read, require


def scan(out, case, files):
    dest = out/'zizmor'/case
    cmd = [HERE.parents[2]/'.tools/bin/zizmor', '--offline', '--no-config', '--no-exit-codes',
           '--no-progress', '--persona', 'regular', '--format', 'sarif', *files]
    with dest.with_suffix('.sarif').open('x') as data, dest.with_suffix('.log').open('x') as log:
        subprocess.run(cmd, stdout=data, stderr=log, timeout=90, check=True)


def targets(files, ac):
    path, = [p for p in files if p.name == '02-forward.yml']
    lines = path.read_text().splitlines()

    def line(fragment):
        i, = [n for n, text in enumerate(lines, 1) if fragment in text]
        return i

    save = line('uses: actions/cache/save@' if ac else 'uses: actions/upload-artifact@')
    return path.name, dict(store=save, a=line('run: cat '+('kit' if ac else 'shelf')+'/a/index.txt'),
                           b=line('run: cat '+('kit' if ac else 'shelf')+'/b/index.txt'))


def alerts(result, files, workflow, lines):
    rows = []
    for item in result['results']:
        spans = list(locations(item, result.get('artifacts', [])))
        require(spans and all(p in [f.name for f in files] for p, _, _ in spans), item)
        hits = [k for k, line in lines.items()
                if any(p == workflow and i <= line <= j for p, i, j in spans)]
        rows.append(dict(rule=item['ruleId'], locations=spans, covers=hits))
    return rows


def main(out):
    root = out/'inputs'
    lock = read(HERE/'inputs.json')
    require({str(p.relative_to(root)): sha(p) for p in root.rglob('*') if p.is_file()} == lock, root)
    models = read(HERE/'results/models.json')
    rows = {}
    dest = out/'zizmor'
    dest.mkdir()
    totals = {}
    for ac in (True, False):
        prefix = 'ac-' if ac else 'ca-'
        ref = prefix+'plain'
        for mode in MODES:
            case = prefix+mode
            files = sorted((root/case/'.github/workflows').glob('*.yml'))
            require(len(files) == 1+int(ac) and models[case]['status'] == 'agree', case)
            workflow, lines = targets(files, ac)
            scan(out, case, files)
            require(all(sha(p) == lock[str(p.relative_to(root))] for p in files), case)
            row = rows[case] = dict(privileged=models[case]['actual'][5], lines=lines)
            for suite in ('default', 'broad', 'zizmor'):
                counts = totals.setdefault(suite, Counter())
                found = alerts(checked_run(out, case, files, suite), files, workflow, lines)
                rules = Counter(f['rule'] for f in found)
                row[suite] = dict(rules=rules, alerts=found)
                counts['runs'] += 1
                counts['alerts'] += len(found)
                counts['cases_flagged'] += bool(found)
                counts['store_and_read'] += sum('store' in f['covers'] and len(f['covers']) > 1
                                                for f in found)
                if mode != 'plain':
                    counts['pairs'] += 1
                    same = rows[ref][suite]['rules'] == rules
                    changed = row['privileged'] != rows[ref]['privileged']
                    counts['same_rules'] += same
                    counts['same_rules_changed_reach'] += same and changed
                    counts['changed_reach'] += changed
    require(set(models) == set(rows) and len(rows) == 20, 'cases')
    print(totals)
    with (out/'scans.json').open('x') as f:
        json.dump(dict(totals=totals, cases=rows), f, indent=2)
        f.write('\n')


if __name__ == '__main__':
    main(Path(sys.argv[1]).resolve())
