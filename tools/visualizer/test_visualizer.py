"""表示の同期と実CLI・HTTP経路の対照．入力workflowの実行はしない．"""
import json
import hashlib
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from model import ranges, source_location, enrich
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
