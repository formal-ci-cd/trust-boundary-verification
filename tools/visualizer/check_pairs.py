"""Run the 192 external-fork conditions against the product scan path."""
import collections
import json
import os
from pathlib import Path
import sys
import tempfile
import threading

from server import Service
import scan

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'experiments/provenance/v539'))
import design539


def check():
    registered = design539.validate()
    counts = collections.Counter()
    issues = []
    with tempfile.TemporaryDirectory() as tmp:
        service = Service(os.environ['VIZ_COMPILER'], os.environ['VIZ_NUSMV'], tmp)
        for spec in design539.cases():
            if not spec[-1]:
                continue
            key = design539.key(*spec)
            expected = registered[key]['expected']
            data = design539.inputs(*spec)
            opts = {'private': True}
            if scan.scenario(opts) != json.loads(data.pop('settings.json')):
                raise ValueError('scenario drift')
            files = [{'name': name, 'text': raw.decode()} for name,raw in data.items()]
            pairs = scan.plan(files)['pairs']
            if pairs != [['source.yml', 'reader.yml']]:
                raise ValueError((key, pairs))
            job = {'directory': Path(tmp), 'id': key, 'cancel': threading.Event()}
            result = scan.scan(service, job, {'files':files, 'pair':pairs[0], 'options':opts})
            counts[result['verdict'], result.get('restored')] += 1
            if (result['verdict'] != ('violation' if expected['boundary'] else 'clear')
                    or result.get('restored') != expected['restored']):
                issues.append((key, result['reason']))
        if any(Path(tmp).iterdir()):
            raise ValueError('temporary files left')
        service.pool.shutdown()
    print(counts, 'differences', len(issues), issues[:3])
    if issues or sum(counts.values()) != 192:
        raise SystemExit(1)


if __name__ == '__main__':
    check()
