"""表示の同期と実CLI・HTTP経路の対照．入力workflowの実行はしない．"""
import json
import gzip
import hashlib
import os
import re
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from model import build_view, ranges, source_location, enrich
from server import Service, Handler, ThreadingHTTPServer, PREVIEW_BYTES

PRODUCER = '''name: Producer
on: pull_request
permissions:
  contents: read
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: echo payload > result.txt
      - uses: actions/upload-artifact@v4
        with:
          name: result
          path: result.txt
'''
CONSUMER = '''name: Consumer
on:
  workflow_run:
    workflows: [Producer]
    types: [completed]
permissions:
  actions: read
  contents: write
jobs:
  consume:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/download-artifact@v4
        with:
          name: result
          path: payload
          run-id: ${{ github.event.workflow_run.id }}
          github-token: ${{ github.token }}
      - run: cat payload/result.txt
'''


class PositionTests(unittest.TestCase):
    def test_step_range_does_not_include_next_step(self):
        index = ranges(PRODUCER)
        self.assertEqual(index[('jobs', 'build', 'steps', 0)], {'start': 9, 'end': 9})
        self.assertEqual(index[('jobs', 'build', 'steps', 1)], {'start': 10, 'end': 13})
        files = {'/p.yml': {'name': 'p.yml'}}
        self.assertEqual(source_location('/p.yml:jobs.build（caller outer）.steps[1]', files, {'/p.yml': index})['start'], 10)

    def test_alias_occurrence_gets_its_own_line(self):
        source = 'jobs:\n  a:\n    steps:\n      - &base {run: echo a}\n      - *base\n'
        index = ranges(source)
        self.assertEqual(index[('jobs','a','steps',1)], {'start':5,'end':5})

    def test_transition_uses_previous_pc_and_actor(self):
        view = {'jobs': [{'id':'a','nodes':[{'state':'s0','location':{'file':'p.yml','start':9,'end':9}}], 'location':None}]}
        trace = [{'states':[{'values':{'pc_j0':'s0'},'inputs':{'actor':'1'}},
                            {'values':{'pc_j0':'s1','outcome_j0_s0':'v73756363657373'},'inputs':{}}]}]
        event = enrich(trace,view)[0]['states'][1]['event']
        self.assertEqual(event['from'],'0:s0')
        self.assertEqual(event['to'],'0:s1')
        self.assertEqual(event['location']['start'],9)
        self.assertEqual(event['kind'],'success')


class ParallelTests(unittest.TestCase):
    def setUp(self):
        text = '''jobs:
  build:
    steps:
      - run: echo start
      - parallel:
          - uses: actions/upload-artifact@v4
            with: {name: one, path: a}
          - uses: actions/upload-artifact@v4
            with: {name: two, path: b}
      - parallel:
          - uses: actions/upload-artifact@v4
            with: {name: three, path: c}
      - {if: 'always()', run: echo end}
'''
        source = '/p.yml:jobs.build（caller outer）'
        steps = []
        for index, width in enumerate([0, 2, 1, 0]):
            first = len(steps)
            for offset in range(width or 1):
                step = {'id': str(len(steps)), 'source': f'{source}.steps[{index}]',
                        'operations': [{'kind': 'Upload' if width else 'Run'}]}
                if width:
                    step['source'] += f'.parallel[{offset}]'
                    step['parallel'] = {'first': first, 'count': width}
                steps.append(step)
        job = {'id': 'build', 'original_id': 'build', 'run': 0, 'matrix': {}, 'needs': [], 'steps': steps}
        manifest = {'ir': {'jobs': [job]}, 'variables': {'pc_j0': {'domain': '{s0,s1,s2,s3,s4,done}'}}}
        self.view = build_view(manifest, {'updates': {}, 'job_sources': [source]},
                               {'/p.yml': {'name': 'p.yml', 'text': text}})

    def frame(self, pc, outcomes, choice=None, actor='1'):
        values = {'pc_j0': pc}
        for index, outcome in enumerate(outcomes, 1):
            values[f'outcome_j0_s{index}'] = 'v' + outcome.encode().hex()
        inputs = {'actor': actor}
        if choice is not None:
            inputs['parallel_choice_j0_s1'] = choice
        return {'values': values, 'inputs': inputs}

    def test_out_of_order_join_singleton_and_next_step(self):
        states = [
            self.frame('s1', ['pending', 'pending', 'pending'], '1'),
            self.frame('s1', ['pending', 'failure', 'pending'], '0'),
            self.frame('s3', ['success', 'failure', 'pending']),
            self.frame('s4', ['success', 'failure', 'skipped']),
            self.frame('done', ['success', 'failure', 'skipped'], actor='0'),
        ]
        states[-1]['values']['outcome_j0_s4'] = 'success'
        enrich([{'states': states}], self.view)
        first, join, single, ordinary = [s['event'] for s in states[1:]]
        self.assertEqual((first['from'], first['to'], first['acted']), ('0:s1', '0:s1', '0:s2'))
        self.assertEqual((join['from'], join['to'], join['acted']), ('0:s1', '0:s3', '0:s1'))
        self.assertIn('parallel[1]', first['label'])
        self.assertEqual(single['acted'], '0:s3')
        for event, kind, start, end in [(first, 'failure', 8, 9), (join, 'success', 6, 7),
                                        (single, 'skipped', 11, 12), (ordinary, 'success', 13, 13)]:
            self.assertEqual(event['kind'], kind)
            self.assertEqual((event['location']['start'], event['location']['end']), (start, end))

    def test_join_uses_last_child_instead_of_stale_first_result(self):
        states = [self.frame('s1', ['success', 'pending'], '1'),
                  self.frame('s3', ['success', 'failure'], actor='0')]
        event = enrich([{'states': states}], self.view)[0]['states'][1]['event']
        self.assertEqual((event['from'], event['to'], event['acted']), ('0:s1', '0:s3', '0:s2'))
        self.assertEqual(event['kind'], 'failure')
        self.assertEqual(event['location']['start'], 8)

    def test_inconsistent_choice_or_outcome_never_points_to_first_child(self):
        pending = ['pending', 'pending']
        done = ['pending', 'success']
        for choice, before, after in [(None, pending, done), ('0', pending, done), ('2', pending, done),
                                      ('-1', pending, done), ('0', ['pending'], ['success']),
                                      ('1', done, done), ('1', [], done), ('1', pending, ['success', 'success'])]:
            with self.subTest(choice=choice, before=before, after=after):
                states = [self.frame('s1', before, choice), self.frame('s1', after)]
                event = enrich([{'states': states}], self.view)[0]['states'][1]['event']
                self.assertIsNone(event['acted'])
                self.assertIsNone(event['location'])
                self.assertEqual(event['kind'], 'unresolved')
        idle = [self.frame('s1', pending, '1', '0'), self.frame('s1', done)]
        self.assertEqual(enrich([{'states': idle}], self.view)[0]['states'][1]['event']['kind'], 'idle')


@unittest.skipUnless(os.environ.get('VIZ_COMPILER') and os.environ.get('VIZ_NUSMV'), 'XeonのCLIを指定して実行')
class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.service = Service(os.environ['VIZ_COMPILER'],os.environ['VIZ_NUSMV'],cls.temp.name)
        cls.server = ThreadingHTTPServer(('127.0.0.1',0), Handler)
        cls.server.service = cls.service
        cls.thread = threading.Thread(target=cls.server.serve_forever,daemon=True)
        cls.thread.start()
        cls.base = f'http://127.0.0.1:{cls.server.server_port}'

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.service.pool.shutdown(wait=True)
        cls.server.server_close()
        cls.temp.cleanup()

    def request(self,path,data=None,headers=None):
        content = None if data is None else json.dumps(data).encode()
        req=urllib.request.Request(self.base+path,data=content,headers={'Content-Type':'application/json',**(headers or {})})
        with urllib.request.urlopen(req,timeout=10) as response:
            return json.load(response)

    def wait(self,identifier):
        limit=time.monotonic()+65
        while time.monotonic()<limit:
            job=self.request('/api/jobs/'+identifier)
            if job['status'] in ('completed','failed','cancelled'):
                self.assertEqual(job['status'],'completed',job)
                return job['result']
            time.sleep(.1)
        self.fail('API completion timeout')

    def model(self):
        return self.wait(self.request('/api/compile',{'files':[{'name':'producer.yml','text':PRODUCER},{'name':'consumer.yml','text':CONSUMER}],
          'scenario':{'runs':[{'run':'run0','event':'pull_request','fork':True},{'run':'run1','workflow_present':True}], 'operation_outcome':True,'repository_default_write':False,'send_write_tokens':False}})['id'])

    def test_compile_verify_and_simulate(self):
        view=self.model()
        self.assertEqual(len(view['jobs']),2)
        self.assertEqual(len(view['manifest']['objects']),1)
        self.assertFalse(view['unprojected_rules'])
        simulation_id=self.request('/api/trace',{'model_id':view['model_id'],'mode':'simulate','steps':12,'seconds':20})['id']
        simulation=self.wait(simulation_id)
        self.assertEqual(simulation['status'],'completed-model-simulation')
        self.assertEqual(simulation['kind'],'simulate')
        verification_id=self.request('/api/trace',{'model_id':view['model_id'],'mode':'verify','property':'no_privileged_untrusted_use','seconds':20})['id']
        result=self.wait(verification_id)
        self.assertTrue(result['initial_states_nonempty'])
        self.assertTrue(result['witnesses'])
        events=[s['event'] for s in result['witnesses'][0]['states'] if s['event']]
        self.assertTrue(any(e.get('location',{}).get('file')=='consumer.yml' for e in events if e.get('location')))
        read=next(e for e in events if e.get('from')=='1:s1')
        self.assertEqual(read['location']['start'],19)
        self.assertEqual(read['kind'],'success')
        self.assertEqual(result['model_sha256'],view['model_sha256'])
        preview=self.request('/api/jobs/'+view['model_id']+'/artifacts/model.smv')
        self.assertIn('MODULE main',preview['text'])
        with urllib.request.urlopen(self.base+'/api/jobs/'+view['model_id']+'/artifacts/model.smv?download=1') as response:
            self.assertIn('attachment',response.headers['Content-Disposition'])
            self.assertEqual(hashlib.sha256(response.read()).hexdigest(),view['model_sha256'])
        self.assertIn('NuSMV',self.request('/api/jobs/'+simulation_id+'/artifacts/nusmv.log')['text'])
        self.assertIn('specification',self.request('/api/jobs/'+verification_id+'/artifacts/nusmv.log?part=tail')['text'])
        selected=self.request('/api/jobs/'+verification_id+'/artifacts/property.smv')['text']
        self.assertEqual(selected.count('CTLSPEC'),1)
        self.assertIn('CTLSPEC NAME no_privileged_untrusted_use',selected)

    def test_sender_lesson_uses_compiler_output(self):
        sample = Path(__file__).resolve().parents[2] / 'examples/validated-transfer'
        doc = (sample / 'one-yaml.md').read_text()
        scenario = json.loads((sample / 'sender-only.json').read_text())
        basic = self.request('/api/examples')[0]
        source = basic['files'][0]
        self.assertEqual(source['text'], doc.split('```yaml\n')[1].split('```')[0])
        cfg = basic['scenario']
        cfg['runs'] = cfg['runs'][:1]
        self.assertEqual(scenario, {k:v for k,v in cfg.items() if not k.startswith(('trace_', 'classify_'))})
        excerpts = [json.loads(part.split('```')[0]) for part in doc.split('```json\n')[1:]]
        for skip in (False, True):
            with self.subTest(skip=skip):
                text = source['text']
                if skip:
                    text = text.replace('        with:', '        if: false\n        with:')
                model_id = self.request('/api/compile', {
                    'files':[dict(source, text=text)], 'scenario':scenario})['id']
                model = self.wait(model_id)
                manifest = model['manifest']
                steps = manifest['ir']['jobs'][0]['steps']
                self.assertEqual(steps[0]['operations'][0], excerpts[0])
                self.assertEqual(steps[1]['operations'][0], excerpts[2])
                self.assertEqual(steps[1]['condition'], 'false' if skip else '')
                directory = self.service.work / model_id
                rules = json.loads((directory / 'model.smv.transitions.json').read_text())
                lines = (directory / 'model.smv').read_text().splitlines()
                file = manifest['members'][0]['source_file']
                self.assertEqual(rules['updates'][file][0], excerpts[1])
                for variable, branch, line in [(file,0,88),('object_0',0,109),('pc_j0',2,155),('untrusted_saved',0,175)]:
                    guard, value = rules['updates'][variable][branch]
                    self.assertEqual(lines[line-1].strip(), f'{guard} : {value};')
                self.assertIn('(FALSE & (!(had_failure_j0)' if skip else '(TRUE & (!(had_failure_j0)',lines[108])
                for part in doc.split('```smv\n')[1:]:
                    for line in part.split('```')[0].splitlines():
                        self.assertIn(line, lines)
                def trace(mode):
                    return self.wait(self.request('/api/trace', {
                        'model_id':model_id,'mode':mode,'property':'no_untrusted_saved'})['id'])
                result = trace('verify')
                self.assertEqual(result['properties'], [{'expression':'AG !untrusted_saved','value':skip}])
                path = (trace('completion') if skip else result)['witnesses'][0]['states']
                self.assertEqual([s['values']['pc_j0'] for s in path], ['waiting','s0','s1','done'])
                self.assertEqual([s['values'][file] for s in path], ['FALSE','FALSE','TRUE','TRUE'])
                for key in ['object_0','untrusted_saved']:
                    self.assertEqual([s['values'][key] for s in path], ['FALSE']*3 + [str(not skip).upper()])

    def test_explorer_examples_match_checked_models_and_paths(self):
        # Exporting transition metadata adds two DEFINEs but no state variables.
        root = Path(__file__).resolve().parents[2]
        archive = root / 'experiments/provenance/v577/evidence.json.gz'
        rows = json.loads(gzip.decompress(archive.read_bytes()))['rows']
        keys = {'basic':'once-success-11111', 'read':'once-success-11011',
                'deny':'once-success-10111', 'skip':'once-success-01111',
                'internal':'once-success-11101', 'replace':'replace-success-11111'}
        examples = self.request('/api/examples')
        self.assertEqual([e['id'] for e in examples], list(keys))
        for example in examples:
            with self.subTest(example=example['id']):
                saved = rows['family-' + keys[example['id']]]
                self.assertEqual(len(saved['graphs']), 1)
                graph = saved['graphs'][0][2]
                model_id = self.request('/api/compile', example)['id']
                v = self.wait(model_id)
                original = self.request('/api/jobs/'+model_id+'/artifacts/model.smv')
                self.assertFalse(original['truncated'])
                text, count = re.subn(r'^  visual_write_j[01] := .*;\n', '', original['text'], flags=re.M)
                self.assertEqual(count, 2)
                self.assertEqual(hashlib.sha256(text.encode()).hexdigest(), saved['record']['model'])
                prop = 'no_pr_artifact_boundary'
                self.assertEqual(v['manifest']['primary_property'], prop)
                result = self.wait(self.request('/api/trace', {
                    'model_id':model_id, 'mode':'verify', 'property':prop})['id'])
                self.assertEqual(result['kind'], 'verify')
                self.assertIs(result['properties'][0]['value'], not saved['record']['B'])
                if not saved['record']['B']:
                    self.assertFalse(result['witnesses'])
                    result = self.wait(self.request('/api/trace', {
                        'model_id':model_id, 'mode':'completion'})['id'])
                    self.assertEqual(result['kind'], 'completion')
                    self.assertEqual(result['properties'], [{'expression':'AG !viewer_finished','value':False}])
                states = result['witnesses'][0]['states']
                self.assertEqual(len(states),len(graph['states']))
                for i, state in enumerate(states):
                    ctrl, receipt = graph['states'][i]
                    for j, job in enumerate(ctrl['jobs']):
                        pc = 's'+str(len(job['outcomes'])) if job['phase'] in ('running','creating') else job['phase']
                        self.assertEqual(state['values'][f'pc_j{j}'],pc)
                    self.assertEqual(state['values']['pr_artifact_boundary'],str(graph['boundary'][i]).upper())
                    for obj in v['manifest']['objects']:
                        site = int(obj['id'].split('_')[1])
                        self.assertEqual(state['values'][obj['id']],str(any(o['site']==site for o in ctrl['live'])).upper())
                        self.assertEqual(state['values'][f'object_receipt_{site}'],str([site,0] in receipt).upper())
                self.assertEqual(states[-1]['event']['location']['file'],'reader.yml')

    def test_artifact_allowlist_missing_files_and_symlinks(self):
        view=self.model()
        base='/api/jobs/'+view['model_id']+'/artifacts/'
        for name in ('scenario.json','../scenario.json','nusmv.log'):
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.request(base+name)
            self.assertEqual(error.exception.code,404)
        outside=Path(self.temp.name)/'private.txt'
        outside.write_text('outside analysis directory')
        (Path(self.temp.name)/view['model_id']/'solver.stderr').symlink_to(outside)
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request(base+'solver.stderr')
        self.assertEqual(error.exception.code,404)
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request(base+'model.smv',headers={'Origin':'https://example.invalid'})
        self.assertEqual(error.exception.code,403)

    def test_failed_compilation_keeps_its_diagnostic_available(self):
        identifier=self.request('/api/compile',{'files':[{'name':'push.yml','text':'on: push\njobs:\n  job:\n    steps: []\n'}],
            'scenario':{'runs':[{'run':'run0','event':'pull_request'}]}})['id']
        limit=time.monotonic()+5
        while time.monotonic()<limit:
            job=self.request('/api/jobs/'+identifier)
            if job['status']=='failed':break
            time.sleep(.05)
        self.assertEqual(job['status'],'failed')
        self.assertIn('未宣言event pull_request',self.request('/api/jobs/'+identifier+'/artifacts/compile.stderr')['text'])

    def test_large_artifact_preview_is_bounded_and_download_is_complete(self):
        view=self.model()
        # 実NuSMVログとは区別した，転送検査専用のテストデータ．
        data=b'TEST HEAD\n'+b'x'*(PREVIEW_BYTES+100)+b'\nTEST TAIL'
        (Path(self.temp.name)/view['model_id']/'nusmv.log').write_bytes(data)
        url='/api/jobs/'+view['model_id']+'/artifacts/nusmv.log'
        first=self.request(url)
        last=self.request(url+'?part=tail')
        self.assertTrue(first['truncated'])
        self.assertEqual(len(first['text'].encode()),PREVIEW_BYTES)
        self.assertTrue(first['text'].startswith('TEST HEAD'))
        self.assertTrue(last['text'].endswith('TEST TAIL'))
        self.assertEqual(last['size'],len(data))
        with urllib.request.urlopen(self.base+url+'?download=1') as response:
            self.assertEqual(response.read(),data)

    def test_saved_model_and_artifacts_remain_available_after_service_restart(self):
        view=self.model()
        restored=Service(os.environ['VIZ_COMPILER'],os.environ['VIZ_NUSMV'],self.temp.name)
        try:
            interrupted=Path(self.temp.name)/('f'*32)
            interrupted.mkdir()
            (interrupted/'job.json').write_text(json.dumps({'id':'f'*32,'status':'running','stage':'trace'}))
            self.assertEqual(restored.public('f'*32)['status'],'failed')
            limit=time.monotonic()+5
            while restored.get_job(view['model_id']) is None and time.monotonic()<limit:
                time.sleep(.02)
            self.assertEqual(restored.public(view['model_id'])['result']['model_sha256'],view['model_sha256'])
            self.assertTrue(restored.artifact(view['model_id'],'model.smv').is_file())
            identifier=restored.create('trace',{'model_id':view['model_id'],'mode':'simulate','steps':2,'seconds':10})['id']
            limit=time.monotonic()+15
            while time.monotonic()<limit:
                job=restored.public(identifier)
                if job['status'] in ('completed','failed'):break
                time.sleep(.05)
            self.assertEqual(job['status'],'completed',job)
            self.assertEqual(job['result']['status'],'completed-model-simulation')
        finally:
            for identifier in list(restored.jobs):restored.stop(identifier)
            restored.pool.shutdown(wait=True)

    def test_invalid_input_does_not_escape_workspace(self):
        job=self.request('/api/compile',{'files':[{'name':'../escape.yml','text':PRODUCER}]})
        limit=time.monotonic()+5
        while time.monotonic()<limit:
            result=self.request('/api/jobs/'+job['id'])
            if result['status']=='failed':break
            time.sleep(.05)
        self.assertEqual(result['status'],'failed')
        self.assertFalse((Path(self.temp.name)/'escape.yml').exists())

    def test_matrix_post_and_skip_keep_original_source(self):
        source = '''on: push
jobs:
  build:
    strategy:
      matrix:
        os: [ubuntu-latest, windows-latest]
    runs-on: ${{ matrix.os }}
    steps:
      - if: false
        run: echo skipped
      - uses: actions/cache@v4
        with:
          path: .cache
          key: example
'''
        view = self.wait(self.request('/api/compile', {'files':[{'name':'matrix.yml','text':source}]})['id'])
        self.assertEqual(len(view['jobs']), 2)
        for job in view['jobs']:
            nodes = {n['state']: n for n in job['nodes']}
            self.assertEqual(nodes['s0']['location']['start'], 9)
            self.assertEqual(nodes['post0']['location']['start'], 11)
        trace = [{'states':[{'values':{'pc_j0':'s0'},'inputs':{'actor':'1'}},
                            {'values':{'pc_j0':'s1','outcome_j0_s0':'v736b6970706564'},'inputs':{}}]}]
        event = enrich(trace, view)[0]['states'][1]['event']
        self.assertEqual(event['kind'], 'skipped')
        self.assertEqual(event['location']['end'], 10)

    def test_reusable_call_child_and_return_point_to_original_files(self):
        caller = 'on: push\njobs:\n  call:\n    uses: ./.github/workflows/child.yml\n'
        child = 'on: workflow_call\njobs:\n  work:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo child\n'
        view = self.wait(self.request('/api/compile', {'files':[
            {'name':'.github/workflows/caller.yml','text':caller},
            {'name':'.github/workflows/child.yml','text':child}]})['id'])
        locations = [n['location'] for j in view['jobs'] for n in j['nodes']]
        self.assertTrue(all(locations), locations)
        self.assertTrue(any(p['file']=='.github/workflows/child.yml' and p['start']==6 for p in locations))
        self.assertTrue(any(p['file']=='.github/workflows/caller.yml' for p in locations))

    def test_cancelling_a_running_process_preserves_cancelled_status(self):
        # 実workflowではなく，停止検査専用の待機プログラムをcompilerの代わりに使う．
        with tempfile.TemporaryDirectory() as directory:
            fake = Path(directory) / 'compiler'
            fake.write_text('#!' + sys.executable + '\nimport time\ntime.sleep(60)\n')
            fake.chmod(0o700)
            service = Service(fake, os.environ['VIZ_NUSMV'], Path(directory)/'jobs')
            job = service.create('compile', {'files':[{'name':'a.yml','text':PRODUCER}]})
            try:
                limit = time.monotonic()+5
                process = None
                while time.monotonic()<limit:
                    with service.lock:
                        process = service.jobs[job['id']]['process']
                    if process: break
                    time.sleep(.02)
                self.assertIsNotNone(process)
                service.stop(job['id'])
                process.wait(timeout=3)
                self.assertEqual(service.public(job['id'])['status'], 'cancelled')
            finally:
                service.stop(job['id'])
                service.pool.shutdown(wait=True)

    def test_cross_origin_and_unknown_model_are_rejected(self):
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request('/api/compile',{},headers={'Origin':'https://example.invalid'})
        self.assertEqual(error.exception.code,403)
        job=self.request('/api/trace',{'model_id':'not-a-model','mode':'simulate'})
        limit=time.monotonic()+5
        while time.monotonic()<limit:
            result=self.request('/api/jobs/'+job['id'])
            if result['status']=='failed':break
            time.sleep(.05)
        self.assertEqual(result['status'],'failed')


if __name__=='__main__':unittest.main()
