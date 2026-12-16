"""公式機能の仕様表について，入力の分類漏れと根拠・未対応理由の欠落を検出します．"""
import json
from pathlib import Path
import re


def validate(document, root):
    def require(condition, message):
        if not condition:
            raise ValueError(message)

    require(document['status'] == 'scope-defined-implementation-incomplete', '仕様表の状態が不正です')
    require(document['completion_check']['compiler_complete'] is False, '仕様整理を実装完了と混同しています')
    effects = dict(document['compatibility_only_effects'])
    pairs = set()
    input_count = 0
    handling = {'model', 'local-effects', 'external-binding', 'conditional-abstraction', 'version-specific-noop'}
    statuses = {'partial', 'conditional', 'not-modeled', 'not-implemented'}
    for action in document['action_metadata']:
        label = action['action']
        require(re.fullmatch(r'[0-9a-f]{40}', action['revision']), f'{label}: 固定SHAがありません')
        pair = (label, action['revision'])
        require(pair not in pairs, f'{label}: 定義が重複しています')
        pairs.add(pair)
        require(set(action['inputs']) == set(action['input_effects']), f'{label}: 入力と効果の分類が一致しません')
        contract = action.get('storage_contract', {})
        require(all(contract.get(key) for key in ('operations', 'timing', 'implicit_effects', 'outputs', 'evidence')),
                f'{label}: 暗黙の保存効果・時点・出力の契約がありません')
        input_count += len(action['inputs'])
        for name, effect in action['input_effects'].items():
            effects[label + '/' + name] = effect
    for name, effect in effects.items():
        require(effect.get('effect') and effect.get('model_fields'), f'{name}: モデルへの効果がありません')
        require(effect.get('handling') in handling, f'{name}: 扱いが未分類です')
        require(effect.get('reason', '').strip(), f'{name}: 抽象化または保持の理由がありません')
        require(effect.get('official_basis', '').startswith('https://'), f'{name}: 公式根拠がありません')
        implementation = effect.get('implementation', {})
        require(implementation.get('status') in statuses, f'{name}: 実装状態が未分類です')
        require(implementation.get('reason', '').strip(), f'{name}: 対応限界の理由がありません')
        require(implementation.get('files'), f'{name}: 実装照合先がありません')
        require(all((root / path).is_file() for path in implementation['files']), f'{name}: 実装照合先が存在しません')
    aliases = {}
    for profile in document['compatibility_profiles']:
        label = profile['action']
        require(re.fullmatch(r'[0-9a-f]{40}', profile['revision']), f'{label}: 互換版の固定SHAがありません')
        require(set(profile['inputs']) == set(profile['input_effect_refs']), f'{label}: 互換入力の分類漏れです')
        require(all(ref in effects for ref in profile['input_effect_refs'].values()), f'{label}: 効果参照が不明です')
        for alias in profile['aliases']:
            require(alias not in aliases, f'{alias}: 互換参照が重複しています')
            aliases[alias] = (label, profile['revision'])
    summary = document['metadata_summary']
    require(len(document['action_metadata']) == summary['action_declarations'], '主対象の定義数が違います')
    require(input_count == summary['input_declarations'], '主対象の入力数が違います')
    require(len(document['compatibility_profiles']) == summary['compatibility_declarations'], '互換版の定義数が違います')
    require(sum(len(profile['inputs']) for profile in document['compatibility_profiles']) == summary['compatibility_input_declarations'],
            '互換版の入力数が違います')
    require(len(aliases) == summary['registered_compatibility_references'], '互換参照数が違います')
    registered = {}
    for path in ['assets/action-references.json', 'assets/setup-node-references.json']:
        for alias, entry in json.loads((root / path).read_text())['references'].items():
            registered[alias] = (alias.split('@')[0], entry['revision'])
    # 互換版の集計後に登録されたmergeは，主対象の固定版で照合する．
    merge = 'actions/upload-artifact/merge'
    primary = [a for a in document['action_metadata'] if a['action'] == merge]
    require(len(primary) == 1, 'mergeの主対象が一意に決まりません')
    revision, tag = primary[0]['revision'], primary[0]['tag']
    added = {f'{merge}@{ref}': (merge, revision) for ref in (revision, tag, tag.split('.')[0])}
    require(registered == aliases | added, '登録済みの参照と仕様表のAction・版が一致しません')
    # 旧仕様表を固定したまま，追加した版と，入出力規則の参照先を個別に照合する．
    extra = {}
    for row in json.loads((root / 'assets/official-compatibility.json').read_text()):
        alias, revision = row['reference'], row['revision']
        name, ref = alias.split('@')
        require(re.fullmatch(r'[0-9a-f]{40}', revision), f'{name}: SHAが不正です')
        require(ref == revision or re.fullmatch(r'v[0-9]+(?:[.][0-9]+)*', ref), f'{name}: 版が不正です')
        require(registered.get(row['basis']) == (name, row['basis_revision']), f'{name}: 参照先が違います')
        if name.startswith('actions/setup-'):
            require(revision == row['basis_revision'], f'{name}: setupは同一版に限定します')
        require(all(re.fullmatch(r'[0-9a-f]{64}', row[k]) for k in ('metadata_sha256', 'ts_digest')),
                f'{name}: 原本のdigestが不正です')
        full = f'{name}@{revision}'
        require(row['add_revision'] == (alias != full and full not in registered), f'{name}: SHA登録が不正です')
        for key in [alias] + ([full] if row['add_revision'] else []):
            require(key not in registered and key not in extra, f'{key}: 互換参照が重複しています')
            extra[key] = (name, revision)
    require(len(document['scope_decisions']) == 5, '対象範囲の決定が欠けています')
    return {'primary_declarations': len(pairs), 'primary_inputs': input_count,
            'compatibility_profiles': len(document['compatibility_profiles']), 'registered_references': len(registered), 'additional_references': len(extra)}


def main():
    root = Path(__file__).resolve().parents[1]
    try:
        result = validate(json.loads((root / 'docs/official-feature-review.json').read_text()), root)
    except (KeyError, TypeError, ValueError) as error:
        raise SystemExit(f'仕様表エラー: {error}') from error
    print(json.dumps(result, ensure_ascii=False))
    print('分類の網羅性を確認しました．意味の正しさやコンパイラの全対応を証明する検査ではありません．')


if __name__ == '__main__':
    main()
