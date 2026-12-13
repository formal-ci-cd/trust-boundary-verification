"""Exploratory checks. Preserve all original scores, including unavailable file atoms."""
from check import Path, answer, atom, read, run, save, sha, sys, terms


def probe(d, q):
    save(d / 'questions.json', q)
    results = answer(d, q)
    if results is None:
        raise RuntimeError(d)
    return dict(sha=sha(d / 'model.smv'), answers=results)


def main(binary, out):
    folder = out / 'diagnosis'
    folder.mkdir()
    rows = {}
    for kind in ['ac', 'ca']:
        j = int(kind == 'ac')
        case = kind + '-rebuild'
        original = out / 'models' / case
        d = folder / case
        d.mkdir()
        (d / 'model.smv').write_bytes((original / 'model.smv').read_bytes())
        q = read(original / 'queries.json')
        # Keep the exploratory cancellation probes on the unrestricted observation.
        q['retained'] = q.get('retained_any', q['retained'])
        succeeded = f'outcome_j{j}_s1 = ' + atom('success')
        cancel = f'cancelled_j{j}'
        failed = f'outcome_j{j}_s0 = ' + atom('failure')
        skipped = f'outcome_j{j}_s1 = ' + atom('skipped')
        questions = {
            'retained': q['retained'],
            'retained_cancelled': terms(q['retained'], cancel),
            'retained_active': terms(q['retained'], '!' + cancel),
            'retained_success': terms(q['retained'], succeeded),
            'offered_success': terms(q['offered'], succeeded),
            'stored_after_retained': terms(q['retained'], 'EF (' + q['stored'] + ')'),
            'retained_without_skip': terms(q['retained'], '!(' + skipped + ')'),
            'retained_clean': terms(q['retained'], '!' + cancel, '!(' + failed + ')'),
        }
        # Digest choice is a transition input. Inspect the resulting outcome in CTL.
        questions['retained_after_failed_restore'] = terms(q['retained'], '!' + cancel, failed)
        rows[case] = probe(d, questions)
        base = kind + '-sibling'
        for focus in ['original', 'caption', 'target']:
            d = folder / (base + '-' + focus)
            d.mkdir()
            src = out / 'inputs' / base
            files = []
            for p in sorted((src / '.github/workflows').glob('*.yml')):
                text = p.read_text()
                if focus != 'original' and p.name == 'shelve.yml':
                    path = 'tray/petal.txt' if focus == 'target' else 'caption.txt'
                    text = text.replace('  exhibit:\n',
                                        f'      - run: cat {path}\n        if: false\n  exhibit:\n')
                (d / p.name).write_text(text)
                files.append(p.name)
            cmd = [binary, 'compile', *files, '--scenario', src / 'scenario.json',
                   '--trace-uses', '--output', 'model.smv']
            if run(d, 'compile', cmd, 60)['status'] != 0:
                raise RuntimeError(d)
            if focus == 'original' and sha(d / 'model.smv') != sha(out / 'models' / base / 'model.smv'):
                raise ValueError(base)
            m = read(d / 'model.smv.map.json')
            site, = [s for s in m['use_sites'] if s['job'] == j + 1 and s['kind'] == 'file-read']
            obj = f'object_{j}'
            mem, = [a for a in m['members'] if a['object'] == obj and a['relative_path'] == 'petal.txt']
            binding = 'version_j1_s2 = version_j2_s0' if j else 'object_1_version = version_j0_s0'
            queries = dict(object=obj, member=mem['presence'], target_read=site['content_flag'],
                           privileged=site['privileged_symbol'])
            if focus != 'original':
                queries['skipped'] = f'outcome_j{j}_s3 = ' + atom('skipped')
                queries['executed'] = f'outcome_j{j}_s3 in ' + '{' + atom('success') + ',' + atom('failure') + '}'
            row = probe(d, {k: terms(binding, v) for k, v in queries.items()})
            row['member_source'] = mem['source_file']
            row['relay_variable'] = '  file_j%d_%s : boolean;' % (
                j, atom('/workspace/tray/petal.txt')) in (d / 'model.smv').read_text()
            rows[d.name] = row
    save(out / 'diagnosis.json', rows)


if __name__ == '__main__':
    main(*(Path(p).resolve() for p in sys.argv[1:]))
