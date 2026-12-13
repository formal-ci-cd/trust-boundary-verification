"""Recount from raw answers, physical events and alert locations. No score edits."""
from collections import Counter
import re

from check import STAGES, HERE, Path, read, save, sha, sys, expectations
from probes import decode


def audit(out):
    if not __debug__:
        raise SystemExit('Run without -O')
    models, local, scans, extra = [read(out / (s + '.json'))
                                   for s in ['models', 'local', 'scans', 'diagnosis']]
    locked = expectations()
    assert len(locked) == 16 and set(locked) == models.keys() == local.keys() == scans.keys()
    raw, final, files, totals = Counter(), Counter(), Counter(), Counter()
    by_case = {}
    for case, expected in locked.items():
        row = models[case]
        assert row['expected'] == expected
        folder = out / 'models' / case
        assert sha(folder / 'model.smv') == row['model']
        assert sha(folder / 'queries.json') == row['queries']
        logs = '\n'.join((folder / ('probe.' + ext)).read_text() for ext in ['out', 'err'])
        answers = decode(logs, read(folder / 'queries.json'))
        if answers is None:
            assert row['status'] == 'unknown' and 'undefined identifier' in logs
            actual = '?' * len(STAGES)
        else:
            actual = ''.join(str(int(answers[k])) for k in STAGES)
            assert actual == row['actual'] and answers['source']
            assert row['extra'] == {k: v for k, v in answers.items() if k not in STAGES}
            assert row['differences'] == [k for k, a, b in zip(STAGES, expected, actual, strict=True)
                                          if a != b]
            assert (row['status'] == 'agree') == (expected == actual and answers['joint']
                                                   and answers['any_privileged'] == answers['privileged'])
            totals['joint'] += answers['joint']
        status = lambda i: 'unknown' if actual[i] == '?' else ('match' if actual[i] == expected[i] else 'mismatch')
        raw.update(status(i) for i in range(len(STAGES)))
        final[status(-1)] += 1
        totals[row['status']] += 1
        events = local[case]['events']
        measured = [('unpack', 'relay/'), ('archive', 'relay/'), ('unpack', 'last/'), ('read', 'last/')]
        flags = [any(e['event'] == action and e.get('path', '').startswith(prefix) for e in events)
                 for action, prefix in measured]
        assert flags == local[case]['physical']
        assert all(e['sha256'] == events[0]['sha256'] for e in events if 'sha256' in e)
        for i, value in zip([1, 4, 5, 6], flags, strict=True):
            assert expected[i] == str(int(value))
            files[status(i)] += 1
        by_case[case] = dict(observed=actual, file_events=''.join(str(int(v)) for v in flags))
        if case.endswith('-split'):
            orig = case[:2] + '-pass'
            assert scans[case] == {'reuse': orig}
            assert row['model'] == models[orig]['model']
    for name, row in extra.items():
        folder = out / 'diagnosis' / name
        log = '\n'.join((folder / ('probe.' + ext)).read_text() for ext in ['out', 'err'])
        assert sha(folder / 'model.smv') == row['sha']
        assert decode(log, read(folder / 'questions.json')) == row['answers']
    tools = {}
    for suite in ['default', 'broad', 'zizmor']:
        block = [r[suite] for r in scans.values() if 'reuse' not in r]
        assert len(block) == 14
        tools[suite] = dict(rules=Counter(a['rule'] for b in block for a in b['alerts']),
                            both=sum(a['both'] for b in block for a in b['alerts']),
                            changed=sum(not b['same_rules'] for b in block))
    result = dict(cases=totals, stages=raw, privileged=final, local_vs_model=files,
                  by_case=by_case, scans=tools)
    save(out / 'audit.json', result)
    print(totals, raw, final, files, tools)


if __name__ == '__main__':
    audit(Path(sys.argv[1]).resolve())
