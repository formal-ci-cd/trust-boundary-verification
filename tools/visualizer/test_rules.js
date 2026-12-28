'use strict';
const assert = require('node:assert/strict');
const rules = require('./static/rules.js');

// End only at the outer esac, not the one nested in a PC update.
const smv = [
  'VAR',
  '  pc_j0 : {waiting, done, s0, skipped};',
  'DEFINE',
  '  boundary := pc_j0 = done;',
  'ASSIGN',
  '  init(pc_j0) := waiting;',
  '  next(pc_j0) := case',
  '    pc_j0 = s0 : case TRUE : done; TRUE : skipped; esac;',
  '    TRUE : pc_j0;',
  '  esac;',
  'CTLSPEC NAME no_boundary := AG !boundary;',
];
const parsed = rules.index(smv.join('\n')+'\n');
assert.deepEqual(parsed.lines, smv);
assert.deepEqual(parsed.blocks.get('pc_j0'), [
  {kind:'VAR',start:1,end:1}, {kind:'init',start:5,end:5}, {kind:'next',start:6,end:9},
]);
assert.equal(parsed.blocks.get('no_boundary')[0].kind,'CTLSPEC');
assert.equal(parsed.blocks.get('boundary')[0].kind,'DEFINE');
assert.throws(()=>rules.index('  next(x) := case\n  other := FALSE;'));
assert.equal(rules.decode('v73756363657373'),'success');
assert.equal(rules.decode('vff'),'vff');
const completed = {kind:'verify',command_exit_code:0,status:'completed-with-unknown-coverage',
  initial_states_nonempty:true,ctl_initial_states_nonempty:true,properties:[{value:false}]};
assert.ok(rules.verified(completed));
for (const change of [{status:'timeout'},{status:'completed-no-modeled-shared-object'},
  {properties:[]},{properties:[{value:'false'}]},{command_exit_code:1},{kind:'simulate'},
  {initial_states_nonempty:false},{ctl_initial_states_nonempty:false}]) {
  assert.equal(rules.verified({...completed,...change}),false);
}
assert.equal(rules.node({jobs:[{nodes:[{id:'0:s0'}]}]}, {job:0,from:'0:s0',acted:null}),undefined);
console.log('PASS: block boundaries, decoding, actor mapping and verdict guards');
