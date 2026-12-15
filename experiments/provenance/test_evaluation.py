"""Sensitivity and failure handling of the synthetic research instrumentation."""
import unittest
from crosscheck import parse
from levels import classify, decode, pair, project
from sample import choose
from structure import stats


class Scoring(unittest.TestCase):
    def test_read_is_not_impact(self):
        def row(used, recorded):
            return classify(dict(placed=True, completed=True, l1=True, possible=used,
                                 l2=used, yes=recorded, no=not recorded, joint=used and recorded))
        effect = row(True, True)
        self.assertTrue(pair(effect, row(True, False)))
        self.assertFalse(pair(effect, effect))
        self.assertFalse(pair(row(False, True), row(False, False)))
        self.assertFalse(pair(row(True, False), row(True, False)))

    def test_unknown_cannot_be_scored(self):
        u = classify(dict(placed=True, completed=True, l1=True, possible=True))
        self.assertIsNone(u['l2'])
        self.assertIsNone(pair(u,u))

    def test_impossible_or_unidentified_paths(self):
        positive = dict(placed=True, completed=True, l1=True, possible=True, l2=True,
                        yes=True, no=False, joint=True)
        for field in ('placed', 'completed', 'l1', 'possible', 'joint', 'yes', 'no'):
            with self.subTest(field=field), self.assertRaises(ValueError):
                classify(dict(positive, **{field: not positive[field]}))
        with self.assertRaises(ValueError):
            classify(dict(positive, disagree=True))

    def test_ctl_query_gates(self):
        sample = ('FSM \ntransition relation is total\nSEED \n-> State: 1.1 <-\nPICKED\n'
                  'LEFT_x\n-- specification AG !probe_x  is false\nRIGHT_x\nCOMPLETE\n')
        query = {'x':'TRUE'}
        self.assertEqual(decode(sample, '', query), {'x':True})
        self.assertEqual(decode(sample.replace('false','true'), '', query), {'x':False})
        for bad in ['total','State:','LEFT_x','probe_x','COMPLETE','AG !','false']:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                decode(sample.replace(bad,'?'), '', query)
        with self.assertRaises(ValueError):
            decode(sample, 'TYPE ERROR', query)
        with self.assertRaises(ValueError):
            decode(sample+sample, '', query)

    def test_sat_missing_proof_or_witness(self):
        log = ('-- invariant FALSE   is false\n-> State: 1.1 <-\n'
               '-- invariant !probe_x   is false\n-> State: 2.1 <-\nprobe_x = TRUE\n')
        self.assertEqual(parse(log,['x']), {'x':True})
        for bad in ['probe_x = TRUE','FALSE','!probe_x','-- invariant !probe_x   is false']:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse(log.replace(bad, 'no proof or counterexample found'), ['x'])

    def test_projection_keeps_changes_outside_observer(self):
        src = '  member_receipt_3 : boolean;\n  next(other) := member_receipt_3;\n'
        self.assertEqual(project(src), '  next(other) := member_receipt_3;\n')


class Cohort(unittest.TestCase):
    def test_order_and_no_replacement(self):
        item = dict(repository='A/B', file_path='.github/workflows/ci.yml', committed_date='31',
                    git_change_type='A', file_hash='c'*64, commit_hash='a'*40)
        data = [item, dict(item, repository='a/b', committed_date='9', file_hash='b'*64),
                dict(item, git_change_type='D', committed_date='99', file_hash='d'*64)]
        self.assertEqual(choose(data,1),choose(reversed(data),1))
        self.assertEqual(choose(data,1)[1][0]['sha256'],'c'*64)
        with self.assertRaises(ValueError):
            choose(data,2)

    def test_never_accept_empty_tables(self):
        for sample in [[], [dict(status='rejected')]]:
            with self.assertRaises(ValueError):
                stats(sample)


if __name__ == '__main__':
    unittest.main()
