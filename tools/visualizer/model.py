"""Rustが出した遷移規則・位置・経路の表示用変換．Actionsの意味は解釈しない．"""
import re
from pathlib import Path
import yaml
from yaml import events as ye


def ranges(text):
    events = iter(yaml.parse(text))
    current = next(events)
    while isinstance(current, (ye.StreamStartEvent, ye.DocumentStartEvent)):
        current = next(events)
    found = {}

    def visit(event, path):
        start = event.start_mark
        last_end = None
        if isinstance(event, ye.MappingStartEvent):
            key = next(events)
            while not isinstance(key, ye.MappingEndEvent):
                if not isinstance(key, ye.ScalarEvent):
                    raise ValueError('mappingのキーはscalarのみ対応します')
                last_end = visit(next(events), path + (key.value,))
                key = next(events)
            end = key.end_mark if event.flow_style or last_end is None else last_end
        elif isinstance(event, ye.SequenceStartEvent):
            item, index = next(events), 0
            while not isinstance(item, ye.SequenceEndEvent):
                last_end = visit(item, path + (index,))
                index += 1
                item = next(events)
            end = item.end_mark if event.flow_style or last_end is None else last_end
        else:
            end = event.end_mark
        found[path] = {'start': start.line + 1,
                       'end': max(start.line + 1, end.line + (1 if end.column else 0))}
        return end
    visit(current, ())
    return found


def source_location(source, files, indices):
    if ':jobs.' not in source:
        return None
    filename, logical = source.split(':jobs.', 1)
    if filename not in files:
        return None
    step = re.search(r'\.steps\[(\d+)\]$', logical)
    name = logical.split('（caller ', 1)[0].split(':', 1)[0]
    if step:
        name = name[:name.rfind('.steps[')] if '.steps[' in name else name
    path = ('jobs', name)
    if step:
        path += ('steps', int(step.group(1)))
    span = indices[filename].get(path)
    if not span:
        return None
    return {'file': files[filename]['name'], **span, 'logical': source}


def build_view(manifest, rules, files):
    indices = {p: ranges(value['text']) for p, value in files.items()}
    jobs, edges, unmapped = [], [], []
    for j, job in enumerate(manifest['ir']['jobs']):
        symbol = f'pc_j{j}'
        domain = manifest['variables'][symbol]['domain'].strip('{} ').replace(' ', '').split(',')
        source = rules['job_sources'][j]
        nodes = []
        for state in domain:
            match = re.fullmatch(r's(\d+)', state)
            source_for_state = source
            label = state
            if match:
                step = job['steps'][int(match.group(1))]
                source_for_state = step['source']
                ops = ', '.join(op['kind'] for op in step['operations'])
                label = f'{step["id"]} · {ops}'
            elif state.startswith('post'):
                # 実際のpost規則が保存するobjectから，元のuses stepを選ぶ．
                candidates = sorted({o['step'] for o in manifest['objects'] if o['job'] == j and o['post']}, reverse=True)
                n = int(state[4:])
                if n < len(candidates):
                    source_for_state = job['steps'][candidates[n]]['source']
                label = '終了時保存 ' + state
            location = source_location(source_for_state, files, indices)
            nodes.append({'id': f'{j}:{state}', 'state': state, 'label': label,
                          'source': source_for_state, 'location': location})
        for priority, (guard, value) in enumerate(rules['updates'].get(symbol, [])):
            origins = re.findall(rf'\b{symbol}\s*=\s*(\w+)', guard)
            targets = ([value] if value in domain else
                       re.findall(r':\s*(' + '|'.join(map(re.escape, domain)) + r')\s*;', value))
            if not origins or not targets:
                unmapped.append({'job': j, 'guard': guard, 'value': value})
            for origin in sorted(set(origins) & set(domain)):
                for target in sorted(set(targets)):
                    edges.append({'from': f'{j}:{origin}', 'to': f'{j}:{target}',
                                  'guard': guard, 'value': value, 'priority': priority})
        for state in domain:
            edges.append({'from': f'{j}:{state}', 'to': f'{j}:{state}', 'guard': '自己保持（選択なし等）', 'self': True})
        jobs.append({'index': j, 'id': job['id'], 'original_id': job['original_id'],
                     'run': job['run'], 'matrix': job['matrix'], 'nodes': nodes,
                     'needs': job['needs'], 'location': source_location(source, files, indices)})
    return {'jobs': jobs, 'edges': edges, 'unprojected_rules': unmapped,
            'files': list(files.values()), 'manifest': manifest,
            'projection': '制御位置の候補規則図．矢印の到達可能性は未検査です'}


def enrich(witnesses, view):
    """Stateの後に付くInputは，そのStateから次への遷移を選ぶ入力である．"""
    for witness in witnesses:
        states = witness['states']
        for i, state in enumerate(states):
            state['event'] = None
            if not i:
                continue
            previous = states[i - 1]
            try:
                actor = int(previous['inputs'].get('actor', '0')) - 1
            except ValueError:
                actor = -1
            if actor < 0 or actor >= len(view['jobs']):
                state['event'] = {'kind': 'idle', 'location': None, 'label': 'idle・自己保持'}
                continue
            job = view['jobs'][actor]
            before = previous['values'].get(f'pc_j{actor}')
            after = state['values'].get(f'pc_j{actor}')
            node = next((n for n in job['nodes'] if n['state'] == before), None)
            outcome = ''
            if before and re.fullmatch(r's\d+', before):
                outcome = state['values'].get(f'outcome_j{actor}_{before}', '')
                if outcome.startswith('v'):
                    try: outcome = bytes.fromhex(outcome[1:]).decode()
                    except (ValueError, UnicodeError): pass
            state['event'] = {'job': actor, 'from': f'{actor}:{before}', 'to': f'{actor}:{after}',
                              'kind': outcome or ('post' if str(before).startswith('post') else 'control'),
                              'location': node['location'] if node else job['location'],
                              'label': f'{job["id"]}: {before} → {after}' + (f' ({outcome})' if outcome else '')}
    return witnesses
