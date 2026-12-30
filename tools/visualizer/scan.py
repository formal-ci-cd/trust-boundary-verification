"""Discover workflow pairs locally. Only NuSMV decides reachability."""
import io
import json
import re
import stat
import tempfile
import time
import zipfile
from pathlib import Path, PurePosixPath

import yaml

from model import enrich

MAX_FILES = 256
MAX_TEXT = 4 * 1024 * 1024
MAX_ARCHIVE = 16 * 1024 * 1024
BOUNDARY = 'no_pr_artifact_boundary'
RESTORE = 'no_pr_object_restored'
QUERIES = {BOUNDARY: 'AG !pr_artifact_boundary', RESTORE: 'AG !pr_object_restored'}


def valid_name(name):
    return (isinstance(name, str) and 0 < len(name) <= 512
            and not re.search(r'[\\:\x00-\x1f\x7f]', name)
            and all(p not in ('', '.', '..') and len(p.encode()) <= 255 for p in name.split('/'))
            and len(name.split('/')) <= 32)


def unpack(data):
    # Read only YAML members, never extract ZIP paths on the filesystem.
    files, left = [], MAX_TEXT
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            members = z.infolist()
            if len(members) > 12000:
                raise ValueError('ZIP 内の項目は12,000件までです')
            for member in members:
                name = member.orig_filename
                if member.is_dir() or name.startswith('__MACOSX/') or not name.lower().endswith(('.yaml', '.yml')):
                    continue
                if (not valid_name(name) or stat.S_ISLNK(member.external_attr >> 16)
                        or member.flag_bits & 1 or member.compress_type not in (0, 8)):
                    raise ValueError('相対パスの通常の YAML だけを含む暗号化なしの ZIP を選択してください')
                if member.file_size > left or len(files) >= MAX_FILES:
                    raise ValueError('YAML は合計4 MiB・256ファイルまでです')
                with z.open(member) as stream:
                    content = stream.read(left + 1)
                left -= len(content)
                if left < 0 or len(content) != member.file_size:
                    raise ValueError('ZIP の展開サイズを確認してください')
                files.append({'name': name, 'text': content.decode('utf-8-sig')})
    except (RuntimeError, zipfile.BadZipFile, OSError, EOFError, UnicodeError) as e:
        raise ValueError('ZIP を開けません．UTF-8 の YAML を含む ZIP を選択してください') from e
    return files


def validate(files):
    if not isinstance(files, list) or not 1 <= len(files) <= MAX_FILES:
        raise ValueError('YAML を1〜256ファイル選択してください')
    seen, size = set(), 0
    for item in files:
        if not isinstance(item, dict) or not isinstance(item.get('text'), str):
            raise ValueError('ファイル名と本文が必要です')
        path = item.get('name')
        if not valid_name(path) or not path.lower().endswith(('.yaml', '.yml')) or path.casefold() in seen:
            raise ValueError('ファイル名が重複しているか，無効なパスです')
        seen.add(path.casefold())
        size += len(item['text'].encode())
        if size > MAX_TEXT:
            raise ValueError('YAML の合計は4 MiBまでです')


def workflow(text):
    # BaseLoader keeps "on" literal (YAML 1.1 would treat it as True).
    try:
        doc = yaml.compose(text, Loader=yaml.BaseLoader)
    except (yaml.YAMLError, RecursionError) as e:
        pos = getattr(e, 'problem_mark', None)
        raise ValueError(f'YAML を解析できません（{pos.line + 1}行目）' if pos else 'YAML を解析できません') from e

    def scalar(node):
        if not isinstance(node, yaml.ScalarNode):
            raise ValueError('イベント名またはワークフロー名を確認してください')
        return node.value

    def mapping(node):
        if not isinstance(node, yaml.MappingNode):
            raise ValueError('YAML のマッピングが必要です')
        out = {}
        for key, value in node.value:
            k = scalar(key)
            if k in out or k == '<<':
                raise ValueError('重複キーまたはマージキーのため自動判別できません')
            out[k] = value
        return out

    root = mapping(doc)
    event = root.get('on')
    if event is None:
        return None
    name = scalar(root['name']) if 'name' in root else ''
    if isinstance(event, yaml.MappingNode):
        events = mapping(event)
    else:
        events = {scalar(e): None for e in (event.value if isinstance(event, yaml.SequenceNode) else [event])}
    upstream = []
    if 'workflow_run' in events:
        config = events['workflow_run']
        names = mapping(config).get('workflows') if config else None
        if names:
            upstream = [scalar(n) for n in (names.value if isinstance(names, yaml.SequenceNode) else [names])]
    return name, set(events), list(dict.fromkeys(upstream))


def plan(files):
    validate(files)
    # Keep relative paths for local reusable definitions and composite actions.
    rows, senders, receivers, pairs = [], {}, [], []
    # A repository ZIP may contain unrelated YAML. Never connect two repositories.
    prefixes = {f['name'].split('.github/workflows/')[0] for f in files
                if re.search(r'(?:^|/)\.github/workflows/', f['name'])}
    if len(prefixes) > 1:
        raise ValueError('複数のリポジトリが見つかりました．1リポジトリずつ検査してください')
    layout = bool(prefixes)
    for f in files:
        path = f['name']
        row = {'path': path, 'role': 'other', 'reason': '対象イベントなし'}
        rows.append(row)
        if layout and '/' in path and not re.search(r'(?:^|/)\.github/workflows/[^/]+$', path):
            row.update(role='support', reason='参照用の定義')
            continue
        try:
            result = workflow(f['text'])
        except ValueError as e:
            row.update(role='unknown', reason=str(e))
            continue
        if result is None:
            if PurePosixPath(path).name in ('action.yaml', 'action.yml'):
                row.update(role='support', reason='Action の定義')
            else:
                row.update(reason='on の記述なし')
            continue
        name, events, upstream = result
        row['title'] = name
        if 'pull_request' in events:
            row.update(role='source', reason='PR で起動')
            if name:
                senders.setdefault(name, []).append(path)
            else:
                row.update(role='unknown', reason='送信側に name がないため自動対応できません')
        if 'workflow_run' in events:
            row.update(role='both' if 'pull_request' in events else 'reader', reason='先行実行の完了を監視')
            receivers.append((row, upstream))
        elif 'workflow_call' in events and 'pull_request' not in events:
            row.update(role='support', reason='再利用ワークフロー')
    for row, names in receivers:
        issues = []
        if not names:
            issues.append('workflow_run.workflows の指定がありません')
        for name in names:
            matches = senders.get(name, [])
            if len(matches) != 1 or matches[0] == row['path']:
                issues.append(f'「{name}」の送信側が' + ('一意に決まりません' if matches else 'ありません（pull_request が必要です）'))
            else:
                pairs.append([matches[0], row['path']])
        if issues:
            row.update(role='unknown', reason='／'.join(issues)[:600])
    if len(pairs) > 128:
        raise ValueError('対象が128組を超えます．関連するワークフローを選択してください')
    paired = {a for a, _ in pairs}
    for row in rows:
        if row['role'] == 'source' and row['path'] not in paired:
            row['reason'] = '対応する workflow_run がありません'
    return {'rows': rows, 'pairs': pairs}


def scenario(options):
    if not isinstance(options, dict):
        raise ValueError('検査条件を確認してください')
    branch = options.get('branch', 'main')
    if not isinstance(branch, str) or not re.fullmatch(r'[\w./-]{1,128}', branch):
        raise ValueError('既定ブランチ名を確認してください')
    def flag(k, default=False):
        x = options.get(k, default)
        if type(x) is not bool:
            raise ValueError('検査条件を確認してください')
        return x
    return {
        'repository_default_write': flag('write'), 'send_write_tokens': flag('tokens'),
        'repository_visibility': 'private' if flag('private') else 'public',
        'cache_inventory_complete': True, 'disable_cancel_input': True,
        'require_successful_ancestors': False, 'operation_outcome': True,
        'classify_completions': False, 'classify_receipts': False,
        'require_artifact_selection': True, 'split_artifact_overwrite': True,
        'assume_overwrite_delete': flag('delete', True),
        'trace_pr_placement': 'boundary', 'trace_run_pair': [0, 1],
        'trace_write_scopes': ['contents'],
        'runs': [
            {'run': 'run0', 'event': 'pull_request', 'fork': True, 'runner_os': 'Linux',
             'head_branch': 'feature', 'base_branch': branch, 'default_branch': branch},
            {'run': 'run1', 'event': 'workflow_run', 'workflow_present': True,
             'head_branch': 'feature', 'base_branch': branch, 'default_branch': branch, 'runner_os': 'Linux'}]}


def summarize(view, result, code):
    m = view['manifest']
    diagnostics = m['ir']['diagnostics']
    status = result.get('status')
    info = dict(status=status, diagnostics=diagnostics, sha=view['model_sha256'],
                jobs=len(view['jobs']), conditions=view['conditions'])
    def unknown(reason):
        return dict(info, verdict='unknown', reason=reason)
    if (code != 0 or status not in ('completed-within-finite-model','completed-with-unknown-coverage')
            or result.get('initial_states_nonempty') is not True
            or result.get('ctl_initial_states_nonempty') is not True):
        return unknown('検査が確定しませんでした（' + str(status) + '）')
    props = result.get('properties', [])
    answers = {q['expression']: q['value'] for q in props}
    if (len(props) != len(QUERIES) or set(answers) != set(QUERIES.values())
            or any(type(v) is not bool for v in answers.values())):
        return unknown('NuSMV の回答が不足または重複しています')
    violation = not answers[QUERIES[BOUNDARY]]
    restored = not answers[QUERIES[RESTORE]]
    info.update(restored=restored, answers=answers)
    if violation and not restored:
        return unknown('復元と権限差の回答が一致しません')
    if not (m.get('run_pair') or {}).get('object_restorations'):
        return unknown('保存と復元を対応付けられません．Action の版，成果物名，run-id を確認してください')
    limited = any(d['code'] not in {'cache-inventory-closed', 'artifact-read-permission'}
                  for d in diagnostics)
    info['limited'] = limited
    if not violation and limited:
        return unknown('モデル上では不達ですが，未対応の記述または追加の前提があります')
    if not (violation or restored):
        return dict(info, verdict='clear', reason='この条件では，外部 PR 由来の成果物は復元されません')
    expr = QUERIES[BOUNDARY if violation else RESTORE]
    witness = next((x for x in result.get('witnesses', []) if x.get('property') == expr), None)
    if not witness or not witness.get('states'):
        return unknown('反例の状態列を取得できませんでした')
    enrich([witness], view)
    states = witness['states']
    steps = []
    for s in states:
        event = s.get('event') or {}
        loc = event.get('location') or {}
        steps.append({'label': event.get('label', '初期状態'), 'file': loc.get('file'),
                      'line': loc.get('start')})
    info['steps'] = steps
    histories = m['run_pair']['object_restorations']
    objects = {obj['id']:obj for obj in m['objects']}
    receipts = []
    for receipt in m['object_receipts']:
        flag = histories.get(receipt['received'])
        if not flag or states[-1]['values'].get(flag) != 'TRUE':
            continue
        obj = objects[receipt['object']]
        def site(op):
            job = view['jobs'][op['job']]
            loc = next((n['location'] for n in job['nodes'] if n['state'] == 's'+str(op['step'])), None) or {}
            return {'job': job['id'], 'file':loc.get('file'), 'line':loc.get('start')}
        receipts.append({'name': obj['name'], 'generation': obj['id'],
                         'source':site(obj), 'reader':site(receipt), 'path':receipt['destination']})
    info['receipts'] = receipts
    if violation:
        return dict(info, verdict='violation', reason='送信側にない contents: write を持つジョブへの復元が可能です')
    return dict(info, verdict='clear', reason='復元されますが，検査対象の権限差はありません')


def scan(service, job, payload):
    """A short-lived pair run. No uploads, solver logs or models retained."""
    files = payload.get('files')
    pair = payload.get('pair')
    if pair not in plan(files)['pairs']:
        raise ValueError('指定された組は自動対応の候補にありません')
    seconds = payload.get('seconds', 60)
    if type(seconds) is not int or not 1 <= seconds <= 3600:
        raise ValueError('制限時間は1〜3600秒で指定してください')
    cfg = scenario(payload.get('options', {}))
    start = time.monotonic()
    with tempfile.TemporaryDirectory(dir=job['directory']) as folder:
        d = Path(folder)
        setup = {'files':files, 'scenario':cfg}
        try:
            view = service.compile(job, setup, roots=pair, directory=d)
        except ValueError as exc:
            message = str(exc).replace(str(d/'input')+'/', '').strip()
            if 'no-object-candidate' in message:
                message = '対象の保存・復元を対応付けられません．公式 Action，成果物名，取得元の run-id を確認してください．'
            return {'verdict':'unknown', 'reason':message or 'モデルの生成に失敗しました',
                    'status':'compile-error', 'seconds':round(time.monotonic()-start, 3)}
        model = d/'model.smv'
        meta = view['manifest']
        lines = model.read_text().splitlines()
        specs = [f'CTLSPEC NAME {name} := {expr};' for name,expr in QUERIES.items()]
        if any(lines.count(line) != 1 for line in specs):
            raise ValueError('この組では権限差と復元の検査式を生成できません')
        query = d/'check.smv'
        query.write_text('\n'.join([*(s for s in lines if not s.startswith('CTLSPEC')), *specs, '']))
        query.with_suffix('.smv.map.json').write_text(json.dumps(dict(meta, properties=QUERIES)))
        args = [service.compiler, 'verify', query, '--log', d/'nusmv.log', '--timeout', str(seconds)]
        code = service.run(job, args, seconds+10, 'solver', directory=d)
        try:
            result = json.loads((d/'solver.stdout').read_text())
        except ValueError:
            raise ValueError('NuSMV の出力を確認できません．時間またはメモリの制限を確認してください')
        out = summarize(view, result, code)
        out['seconds'] = round(time.monotonic() - start, 3)
        return out
