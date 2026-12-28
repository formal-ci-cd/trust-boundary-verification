"""Small, fixed, inert teaching inputs from the v577 cohort."""
import json
from pathlib import Path

SAMPLE = Path(__file__).resolve().parents[2] / 'examples' / 'validated-transfer'


def examples():
    source = (SAMPLE / 'source.yml').read_text()
    reader = (SAMPLE / 'reader.yml').read_text()
    cfg = json.loads((SAMPLE / 'settings.json').read_text())
    save = source[source.index('      - uses:'):]
    second = save.replace('path: note.txt', 'overwrite: true, path: note.txt')
    variants = [
        ('basic', '外部 PR からの復元', source, reader, True),
        ('read', '受信側を読み取り専用に', source, reader.replace('contents: write', 'contents: read'), True),
        ('deny', '取得権限なし', source, reader.replace('actions: read', 'actions: none'), True),
        ('skip', '取得ステップをスキップ', source, reader.replace('if: true', 'if: false'), True),
        ('internal', '同一リポジトリの PR', source, reader, False),
        ('replace', '同名の成果物を上書き', source + '      - run: echo beta > note.txt\n' + second, reader, True),
    ]
    result = []
    for key, title, a, b, fork in variants:
        scenario = dict(cfg, runs=[dict(cfg['runs'][0], fork=fork), cfg['runs'][1]])
        result.append({'id': key, 'title': title, 'scenario': scenario,
                       'files': [{'name': 'source.yml', 'text': a}, {'name': 'reader.yml', 'text': b}]})
    return result
