"""Replay both compilers and both query definitions. Never overwrite the first evaluation."""
from collections import Counter
from pathlib import Path
import sys

import check
import diagnose
from inputs import HERE, expectations, generate, sha
from probes import decode, read, save


def verify(d, row):
    assert sha(d / 'model.smv') == row['model']
    assert sha(d / 'queries.json') == row['queries']
    log = '\n'.join((d / ('probe.' + ext)).read_text() for ext in ('out', 'err'))
    answers = decode(log, read(d / 'queries.json'))
    if answers is None:
        assert row['status'] == 'unknown' and 'undefined identifier' in log
        return
    assert row['actual'] == ''.join(str(int(answers[k])) for k in check.STAGES)
    assert row['extra'] == {k: v for k, v in answers.items() if k not in check.STAGES}


def summarize(out):
    fixed = expectations()
    baseline = read(HERE / 'results/models.json')
    variants = {}
    for name in ['original', 'query', 'compiler', 'both']:
        d = out / name
        rows = read(d / 'models.json')
        assert rows.keys() == fixed.keys()
        counts = Counter()
        mismatches = {}
        for case, expected in fixed.items():
            row = rows[case]
            verify(d / 'models' / case, row)
            assert row['expected'] == expected
            counts[row['status']] += 1
            actual = row.get('actual', '?' * len(check.STAGES))
            for a, b in zip(actual, expected, strict=True):
                counts['missing' if a == '?' else 'equal' if a == b else 'different'] += 1
            if row['status'] != 'agree':
                mismatches[case] = row.get('differences', 'unknown')
        variants[name] = dict(counts=counts, exceptions=mismatches)
    assert read(out / 'original/models.json') == baseline
    rows = read(out / 'both/models.json')
    changed = [c for c in fixed if baseline[c]['model'] != rows[c]['model']]
    assert set(changed) == {'ac-sibling', 'ca-sibling'}
    compiler = read(out / 'compiler/models.json')
    query = read(out / 'query/models.json')
    for case, row in rows.items():
        assert baseline[case]['model'] == query[case]['model']
        assert row['model'] == compiler[case]['model']
        assert row['actual'] == fixed[case] and row['status'] == 'agree'
        assert row['extra']['joint']
        assert row['extra']['any_privileged'] == (fixed[case][-1] == '1')
        if case.endswith('-rebuild'):
            assert row['extra']['retained_any'] and not row['extra']['new_untrusted']
            assert row['extra']['new_trusted']
    observations = read(out / 'both/diagnosis.json')
    for kind in ['ac', 'ca']:
        retained = observations[kind + '-rebuild']['answers']
        assert retained['retained'] and retained['offered_success']
        assert not any(retained[k] for k in ('retained_success', 'retained_without_skip',
                                            'stored_after_retained', 'retained_clean'))
        for flag in ['original', 'caption', 'target']:
            record = observations[f'{kind}-sibling-{flag}']
            q = record['answers']
            assert record['relay_variable'] and record['member_source']
            assert all(q[k] for k in ('object', 'member', 'target_read', 'privileged'))
            if flag != 'original':
                assert q['skipped'] and not q['executed']
    local = read(HERE / 'results/local.json')
    assert local.keys() == fixed.keys()
    physical = {}
    for name, models in [('original', baseline), ('both', rows)]:
        counts = Counter()
        for case, row in models.items():
            actual = row.get('actual', '?' * len(check.STAGES))
            for i, observed in zip((1, 4, 5, 6), local[case]['physical'], strict=True):
                assert isinstance(observed, bool)
                counts['missing' if actual[i] == '?' else
                       'equal' if int(actual[i]) == observed else 'different'] += 1
        physical[name] = counts
    assert physical['both'] == {'equal': 4 * len(fixed)}
    return dict(matrix=variants, changed_models=changed, physical=physical,
                fixed=rows, controls=observations)


def main(before, after, out):
    if not __debug__:
        raise SystemExit('Do not use -O')
    out.mkdir()
    for name, binary, legacy in [('original', before, True), ('query', before, False),
                                 ('compiler', after, True), ('both', after, False)]:
        d = out / name
        d.mkdir()
        generate(d / 'inputs')
        check.main(binary, d, legacy=legacy)
    diagnose.main(after, out / 'both')
    result = summarize(out)
    save(out / 'regression.json', result)
    print(result['matrix'])


if __name__ == '__main__':
    main(*(Path(x).resolve() for x in sys.argv[1:]))
