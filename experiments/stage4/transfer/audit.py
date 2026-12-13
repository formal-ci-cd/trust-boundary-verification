"""Re-read answers and compare a concrete NuSMV witness with the filesystem log."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import re
import sys

from measure import HERE, MODES, FIELDS, read, save, decode, sha, queries


def states(log):
    block = log.split('LEFT_joint ', 1)[1].split('RIGHT_joint ', 1)[0]
    trace = {}
    current = None
    for line in block.splitlines():
        marker = re.fullmatch(r'\s*-> (Input|State): (\d+\.\d+) <-\s*', line)
        if marker:
            if marker[1] == 'Input':
                current = None
            else:
                assert marker[2] not in trace
                current = dict(list(trace.values())[-1]) if trace else {}
                trace[marker[2]] = current
        m = re.fullmatch(r'\s+(\w+) = (\w+)\s*', line)
        if current is not None and m:
            current[m[1]] = m[2]
    return trace


def digest(encoded):
    assert encoded.startswith('v')
    return sha256(bytes.fromhex(encoded[1:])).hexdigest()


def trace_check(log, m, local):
    trace = states(log)
    points = iter(trace.items())
    timeline = {}
    for name in ('forward', 'inspect'):
        j, = [i for i, job in enumerate(m['ir']['jobs']) if job['id'] == name]
        for pc in ('s1', 's2', 's3', 'done'):
            label, state = next((k, st) for k, st in points if st['pc_j'+str(j)] == pc)
            timeline[name+'_'+pc] = label
    checked = 0
    origins = []
    for side in 'ab':
        rel = side+'/index.txt'
        def event(kind, job):
            result, = [e for e in local['events'] if e['kind'] == kind
                       and e['path'].startswith(job+'/') and e['path'].endswith('/'+rel)]
            return result['sha256']

        def at(where):
            return trace[timeline[where]]

        obj, = [o for o in m['objects'] if o['name'] == 'second-pair']
        member, = [x for x in m['members'] if x['object'] == obj['id'] and x['relative_path'] == rel]
        site, = [s for s in m['use_sites'] if s['kind'] == 'file-read' and s['file'].endswith('/'+rel)]
        src = member['source_file']
        dst = 'file_j%d_v%s' % (site['job'], site['file'].encode().hex())
        # Three transfers and the read. Hash the bytes decoded from the trace,
        # without consulting the truth table or using its marker values.
        comparisons = [
            ('forward_s1', src+'_content', event('restore', 'forward')),
            ('forward_s3', member['presence']+'_content', event('save', 'forward')),
            ('inspect_s1', dst+'_content', event('restore', 'inspect')),
            ('inspect_done', site['content_value'], event('read', 'inspect'))]
        for where, symbol, expected in comparisons:
            assert digest(at(where)[symbol]) == expected, (where, symbol)
            checked += 1
        assert at('inspect_done')[site['content_flag']] == 'TRUE'
        origins.append(''.join({'TRUE': '1', 'FALSE': '0'}[at(where)[symbol]] for where, symbol in [
            ('forward_s3', member['origin']), ('inspect_s1', dst+'_untrusted'),
            ('inspect_done', site['symbol']), ('inspect_done', site['privileged_symbol'])]))
    return dict(timeline=timeline, hashes_matched=checked, origins=origins)


def main(out):
    models, local = (read(out/f) for f in ('models.json', 'local.json'))
    expected = read(HERE/'expected.json')
    assert models.keys() == local.keys() == {k+'-'+v for k in ('ac', 'ca') for v in MODES}
    counts, scored, physical = Counter(), Counter(), Counter()
    positives = Counter({k: 0 for k in FIELDS})
    traces = {}
    for case, row in models.items():
        d = out/'models'/case
        wanted = expected[case.split('-', 1)[1]]
        assert wanted == row['expected']
        counts[row['status']] += 1
        if row['status'] == 'unknown':
            scored['unknown'] += 12
            physical['unknown'] += 4
            continue
        assert row['model'] == sha(d/'model.smv') and row['queries'] == sha(d/'queries.json')
        m = read(d/'model.smv.map.json')
        q = read(d/'queries.json')
        assert q == queries(m, case, wanted)
        assert [line for line in (d/'invoke.txt').read_text().splitlines()
                if line.startswith('check_ctlspec ')] == [f'check_ctlspec -p "AG !({v})"' for v in q.values()]
        log = (d/'probe.out').read_text()+'\n'+(d/'probe.err').read_text()
        answers = decode(log, q)
        assert answers and answers['seed'] and answers['joint'] == row['joint']
        diffs = []
        for i, field in enumerate(FIELDS):
            for j, side in enumerate('ab'):
                key = field+'_'+side
                actual = str(int(answers[key]))
                assert actual == row['actual'][i][j]
                positives[field] += answers[key]
                if actual != wanted[i][j]:
                    diffs.append(key)
                scored['match' if actual == wanted[i][j] else 'different'] += 1
                if i in (2, 3):
                    physical['match' if actual == local[case]['actual'][i-2][j] else 'different'] += 1
        assert diffs == row['differences']
        assert (row['status'] == 'agree') == (not diffs and answers['joint'])
        if answers['joint']:
            trace = trace_check(log, m, local[case])
            assert trace['origins'] == [''.join(wanted[i][j] for i in (0, 1, 4, 5)) for j in range(2)]
            traces[case] = trace
    assert scored.total() == 240 and physical.total() == 80
    result = dict(conditions=counts, observations=scored, positives=positives,
                  local_read_predicates=physical, joint=len(traces),
                  matched_hashes=sum(t['hashes_matched'] for t in traces.values()))
    print(result)
    save(out/'audit.json', dict(result, traces=traces))


if __name__ == '__main__':
    if not __debug__:
        sys.exit('No -O')
    main(Path(sys.argv[1]).resolve())
