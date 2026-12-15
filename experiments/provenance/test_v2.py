"""Negative controls for scoring. No archived inputs or external actions required."""
import json
import unittest
from audit_v2 import unique,effect
from relay import decode
from structure_v2 import witness,summary
from confirm_models import expand
from levels import HERE

class V2(unittest.TestCase):
    def test_identity(self):
        with self.assertRaises(ValueError):
            unique([{'name':'a'},{'name':'a'}],'name')
        with self.assertRaises(ValueError):
            unique([],'name')
        with self.assertRaises(ValueError):
            summary([{'id':i%499} for i in range(500)])

    def test_ambiguous(self):
        v=dict(complete=True, seed=True,receive=True,read=True,called=True,
               notseed=False,notreceive=False,notread=False,notcalled=False,
               valueamber=True,argfixed=True)
        self.assertEqual(decode(v)['value'],'amber')
        for change in [dict(complete=False),dict(valueother=True),dict(notseed=True),
                       dict(read=False,notread=True),dict(argfixed=False),dict(valueblue=True)]:
            with self.assertRaises(ValueError):
                decode({**v,**change})

    def test_policy(self):
        a=dict(permitted=True,arg='a',use=True,affected=True)
        b=dict(permitted=False,arg=None,use=True,affected=False)
        self.assertEqual(effect(a,b),'presence')
        self.assertEqual(effect(a,{**a,'arg':'b'}),'argument')
        self.assertEqual(effect(b,{**b,'arg':'b'}),'unchanged')
        with self.assertRaises(ValueError):
            effect({**a,'affected':False},b)

    def test_one_step(self):
        trace='-- specification FALSE is false\n -> State: 1.1 <-\n -> State: 1.2 <-'
        self.assertEqual(witness(trace),'one-step')
        for broken in [trace+'\nTYPE ERROR',trace+trace,trace.replace('1.2','2.2'),
                       trace.replace('false','true'),trace.split('1.2')[0]]:
            self.assertNotEqual(witness(broken),'one-step')

    def test_guard_tokens(self):
        text='  cache_save_guard_1 := x;\n  cache_save_guard_10 := y;\ncache_save_guard_1 & cache_save_guard_10'
        self.assertEqual(expand(text),('x & y',2))

    def test_evidence(self):
        results=json.loads((HERE/'results/v2.json').read_text())
        p=results['primary']
        self.assertEqual((p['inputs'],p['answers'],len(p['pairs'])),(168,4432,84))
        self.assertEqual(p['effect'],dict(argument=10,presence=10,unchanged=64))
        self.assertEqual(sum(x['direct']!=x['replace'] for x in results['comparison']['controls']),4)
        self.assertEqual(results['cohort']['normal']['single_multi'],
                         {'converted->converted':455,'reject->reject':42,'reject->converted':3})
        self.assertEqual(results['extra']['joint'],3)
        self.assertEqual(p['intermediate_proved'],168)
        retry=json.loads((HERE/'results/xeon-structure.json').read_text())
        self.assertEqual(retry['model_sha256'],results['cohort']['save'][0]['sha'])
        self.assertEqual((retry['exit_code'],retry['witness']),(124,'unknown-timeout'))

if __name__=='__main__':
    unittest.main()
