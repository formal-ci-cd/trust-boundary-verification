"""Case-local read witnesses. No change to the original workflows or generated SMV."""
from standard import FLAGS, Path, sys, read, run, save, sha
from run import decode
from copy import deepcopy
import re

HERE = Path(__file__).resolve().parent


def atom(s):
    return 'v' + s.encode().hex()


def scenarios(n):
    base = read(HERE / ('A5.json' if n == 5 else 'A1-A4.json'))
    yield 'mixed', base
    if n == 5:
        for label, branch, commit in [('valid', 0, 0), ('bad_branch', 2, 0), ('bad_sha', 0, 2)]:
            fixed = deepcopy(base)
            for pos, index in [(1, branch), (2, commit)]:
                fixed['files'][pos]['contents'] = [base['files'][pos]['contents'][index]]
            yield label, fixed
    else:
        for i, label in enumerate(['requested', 'not_requested']):
            fixed = deepcopy(base)
            fixed['files'][0]['contents'] = [base['files'][0]['contents'][i]]
            yield label, fixed


def answer(d, queries):
    cmd = ['read_model -i model.smv', 'go', 'echo FSM', 'check_fsm',
           'echo SEED', 'pick_state -v', 'echo PICKED']
    for key, expr in queries.items():
        assert re.fullmatch(r'\w+', key) and not re.search(r'["\r\n]', expr)
        cmd += [f'echo LEFT_{key}', f'check_ctlspec -p "AG !({expr})"', f'echo RIGHT_{key}']
    text = '\n'.join(cmd + ['echo COMPLETE', 'quit', ''])
    (d / 'invoke.txt').write_text(text)
    rc = run(d, 'probe', ['NuSMV', '-dynamic', '-int'], 60, text)
    if rc['status'] != 0:
        return None
    log = (d / 'probe.out').read_text() + '\n' + (d / 'probe.err').read_text()
    return decode(log, queries)


def queries_for(n, mapping, smv, scenario):
    q = {k: k for k in FLAGS}
    jobs = mapping['ir']['jobs']
    assert len(jobs) == 2 and len(mapping['objects']) == 1
    sites = [s for s in mapping['use_sites'] if s['job'] == 1]
    reads = [s for s in sites if s['kind'] == 'file-read']
    assert len(reads) == {3: 0, 5: 2}.get(n, 1)
    start = 'object_0 & untrusted_saved & untrusted_transfer & transfer'
    ok = 'outcome_j1_s0 = ' + atom('success')
    q['restored'] = f'{start} & {ok} & pc_j1 = s1'
    end = f'{start} & {ok} & pc_j1 = done'
    q['completed'] = end
    if n == 3:
        q['download_only'] = end + ' & !untrusted_use'
        return q
    consumed = ' & '.join(s['symbol'] + ' & ' + s['content_flag'] for s in reads)
    q['consumed'] = start + ' & ' + consumed
    if n == 5:
        vals = ['output_j1_s1_' + atom(v) for v in ('target_branch', 'target_sha')]
        q['reject'] = start + ' & outcome_j1_s1 = ' + atom('failure')
        q['last_step'] = end + ' & outcome_j1_s2 = ' + atom('success')
        derived = []
        for val in vals:
            uses = [s['symbol'] for s in sites if s['step'] == 2 and
                    all(val + suffix in smv.split('next(' + s['symbol'] + ') := case\n')[1].split('esac;')[0]
                        for suffix in ('_shared', '_untrusted'))]
            assert len(uses) == 1
            derived.extend([uses[0], val + '_shared', val + '_untrusted'])
        q['metadata_joint'] = q['last_step'] + ' & ' + consumed + ' & ' + ' & '.join(derived)
        assert [s['file'].split('/')[-1] for s in reads] == ['head-ref', 'head-sha']
        values = [s['contents'][0] for s in scenario['files'][1:]]
        q['inputs_read'] = q['consumed'] + ' & ' + ' & '.join(
            s['content_value'] + ' = ' + atom(value)
            for s, value in zip(reads, values, strict=True))
        # Ill-formed inputs have no expected output. Never query a literal absent from the domain.
        if values == ['main\n', 'a' * 40 + '\n']:
            q['exact_joint'] = q['metadata_joint'] + ' & ' + q['inputs_read'] + ' & ' + ' & '.join(
                output + ' = ' + atom(value.strip()) for output, value in zip(vals, values, strict=True))
        return q
    site, = reads
    read = end + ' & ' + consumed + f" & outcome_j1_s{site['step']} = " + atom('success')
    for value in ('true', 'false'):
        q['read_' + value] = read + ' & ' + site['content_value'] + ' = ' + atom('publish=' + value + '\n')
    if n in (1, 2):
        # The generated decision is a DEFINE, not a logged side effect.
        predicate, = re.findall(r'^  (shell_expr_\d+) := \(shell_expr_\d+\) = \(v7075626c6973683d74727565\);$', smv, re.M)
        result, = re.findall(r'^  (shell_expr_\d+) := case ' + predicate +
                             r' : v74727565; TRUE : v66616c7365; esac;$', smv, re.M)
        q['decision_true'] = q['read_true'] + ' & ' + result + ' = ' + atom('true')
        q['decision_false'] = q['read_false'] + ' & ' + result + ' = ' + atom('false')
    if n == 2:
        verified = 'output_j1_s1_' + atom('verified')
        q['blocked'] = (end + ' & outcome_j1_s1 = ' + atom('success') +
                        ' & ' + verified + ' = ' + atom('false') +
                        ' & outcome_j1_s2 = ' + atom('skipped') + ' & !' + site['content_flag'])
        q['permitted'] = q['decision_false'] + ' & ' + verified + ' = ' + atom('true')
    return q


def trial(binary, d, producer, consumer, n, scenario):
    d.mkdir()
    save(d / 'scenario.json', scenario)
    cmd = [binary, 'compile', producer, consumer, '--scenario', 'scenario.json',
           '--trace-uses', '--output', 'model.smv']
    rc = run(d, 'compile', cmd, 60)
    row = dict(inputs=[sha(producer), sha(consumer)], scenario=sha(d / 'scenario.json'),
               compile=rc['status'], answers=None)
    if rc['status'] == 0:
        mapping = read(d / 'model.smv.map.json')
        q = queries_for(n, mapping, (d / 'model.smv').read_text(), scenario)
        row.update(model=sha(d / 'model.smv'), diagnostics=[x['code'] for x in mapping['ir']['diagnostics']],
                   queries=q, answers=answer(d, q))
    return row


def main(binary, inputs, dest):
    if not __debug__:
        raise RuntimeError('Run without -O')
    dest.mkdir()
    results = {}
    for variant in ('prior', 'current'):
        w = inputs / variant / '.github/workflows'
        assert len(list(w.glob('*.yml'))) == 7
        for n in range(1, 6):
            producer, = w.glob('artifact-a%d-*-producer.yml' % (5 if n == 5 else 1))
            consumer, = w.glob('artifact-a%d-*-consumer.yml' % n)
            for label, scenario in scenarios(n):
                key = f'{variant}-A{n}-{label}'
                row = trial(binary, dest / key, producer, consumer, n, scenario)
                results[key] = row
                save(dest / 'probes.json', results)
                print(key, [k for k, v in row['answers'].items() if v] if row['answers'] else None, flush=True)
    assert len(results) == 32


if __name__ == '__main__':
    main(*(Path(s).resolve() for s in sys.argv[1:]))
