import io
import os
from pathlib import Path
import stat
import tempfile
import threading
import unittest
import zipfile

from examples import examples
from scan import MAX_TEXT, QUERIES, plan, scan, summarize, unpack
from server import Service


def archive(*entries):
    data = io.BytesIO()
    with zipfile.ZipFile(data, 'w', zipfile.ZIP_DEFLATED) as z:
        for name, text in entries:
            z.writestr(name, text)
    return data.getvalue()


class Inputs(unittest.TestCase):
    def test_repository_zip_and_reverse_order(self):
        a, b = examples()[0]['files']
        prefix = 'project/.github/workflows/'
        files = unpack(archive((prefix+'report.yaml', b['text']),
                               ('project/other.yml', a['text']),
                               ('readme.txt', 'not input'),
                               (prefix+'tests.yml', a['text'])))
        result = plan(files)
        self.assertEqual(result['pairs'], [[prefix+'tests.yml', prefix+'report.yaml']])
        self.assertEqual(result['rows'][1]['role'], 'support')

    def test_multiple_readers_and_duplicate_sender(self):
        a, b = examples()[0]['files']
        c = dict(b, name='next.yml')
        self.assertEqual(len(plan([a,b,c])['pairs']), 2)
        ambiguous = plan([a,b,dict(a,name='other.yml')])
        self.assertEqual(ambiguous['pairs'], [])
        self.assertEqual(ambiguous['rows'][1]['role'], 'unknown')

    def test_missing_unsupported_and_invalid(self):
        a,b = examples()[0]['files']
        for value in (b['text'], 'on: [workflow_run]', 'on: [bad', 'on: push\non: workflow_run'):
            self.assertEqual(plan([dict(b,text=value)])['rows'][0]['role'], 'unknown')
        self.assertEqual(plan([dict(a,text='on: push')])['rows'][0]['role'], 'other')
        with self.assertRaises(ValueError):
            plan([dict(a,name='one/.github/workflows/a.yml'),dict(b,name='two/.github/workflows/b.yml')])

    def test_unsafe_inputs(self):
        symlink = zipfile.ZipInfo('reference.yml')
        symlink.external_attr = (stat.S_IFLNK | 0o777) << 16
        for name in ('../file.yml','/file.yml','x\\file.yml','x/../file.yml',symlink):
            with self.assertRaises(ValueError):
                unpack(archive((name,'x')))
        with self.assertRaises(ValueError):
            unpack(archive(('large.yaml','a'*(MAX_TEXT+1))))
        with self.assertRaises(ValueError):
            plan(unpack(archive(('file.yml','x'),('FILE.yml','x'))))

    def test_incomplete_verification_never_clear(self):
        meta = {'ir':{'diagnostics':[]},'run_pair':{'object_restorations':{'a':'a_pr_restored'}}}
        view = {'manifest':meta,'jobs':[], 'model_sha256':'abc','conditions':{}}
        props = [{'expression':e,'value':True} for e in QUERIES.values()]
        result = dict(status='completed-within-finite-model',initial_states_nonempty=True,
                      ctl_initial_states_nonempty=True,properties=props)
        self.assertEqual(summarize(view,result,0)['verdict'], 'clear')
        for delta in ({'status':'timeout'}, {'initial_states_nonempty':False},
                      {'ctl_initial_states_nonempty':None}, {'properties':[props[0]]*2},
                      {'properties':[dict(p,value=False) for p in props]}, {'properties':[]}):
            self.assertEqual(summarize(view,dict(result,**delta),0)['verdict'], 'unknown')
        self.assertEqual(summarize(view,result,1)['verdict'], 'unknown')
        meta['ir']['diagnostics'] = [{'code':'opaque'}]
        self.assertEqual(summarize(view,result,0)['verdict'], 'unknown')


@unittest.skipUnless(os.environ.get('VIZ_COMPILER') and os.environ.get('VIZ_NUSMV'), 'CLI not set')
class Integration(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.service = Service(os.environ['VIZ_COMPILER'], os.environ['VIZ_NUSMV'], d.name)
        self.addCleanup(self.service.pool.shutdown)
        self.job = {'id':'test', 'stage':'scan', 'directory':Path(d.name), 'cancel':threading.Event()}

    def check(self, files):
        result = scan(self.service, self.job, {'files':files,'pair':['source.yml','reader.yml']})
        self.assertFalse(list(self.job['directory'].iterdir()))
        return result

    def test_examples(self):
        ex = {item['id']:item['files'] for item in examples()}
        for key, verdict, restored in [('basic','violation',True), ('replace','violation',True),
                                       ('read','clear',True),('skip','clear',False), ('deny','clear',False)]:
            result = self.check(ex[key])
            self.assertEqual((result['verdict'], result.get('restored')), (verdict,restored))
            if restored:
                route = result['receipts'][0]
                self.assertEqual(route['source']['line'], 12 if key=='replace' else 9)
                self.assertEqual(route['reader']['line'],12)
        files = ex['basic']
        files[1]['text'] = files[1]['text'].replace('name: note','name: absent')
        self.assertEqual(self.check(files)['verdict'],'unknown')

    def test_cancel_cleanup(self):
        self.job['cancel'].set()
        with self.assertRaises(InterruptedError):
            self.check(examples()[0]['files'])
        self.assertFalse(list(self.job['directory'].iterdir()))
