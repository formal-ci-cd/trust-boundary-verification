// Use the existing fake DOM and fake fetch with the actual app.js, without starting an HTTP server.
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const root = path.resolve(__dirname, '../../../tools/visualizer');
const fixture = fs.readFileSync(path.join(root, 'test_controls.js'), 'utf8');
const marker = '\n(async()=>{\n  await add(';
const start = fixture.indexOf(marker);
if (start < 0) throw new Error('test_controls.js fixture changed');

async function inspect() {
  const question = 'no_delivery_object_0_sent_same_initial';
  const expr = '!(EF (delivery_object_0_sent & EF delivery_object_0_gain) & EF (delivery_object_0_sent & EF delivery_object_0_plain))';
  view.manifest.properties[question] = expr;
  elements.mode.value = 'verify';
  await add('example.yml', 'synthetic');
  elements.compile.click();
  await drain();
  elements.property.value = question;
  const states = [frame(null)];
  const rows = [];
  async function check(status, code, init, ctl, value, showTrace) {
    Object.assign(result, {status, command_exit_code:code, initial_states_nonempty:init,
      ctl_initial_states_nonempty:ctl, properties:[{expression:expr,value}],
      witnesses:showTrace ? [{property:expr, states}] : []});
    elements.generate.click();
    await drain();
    assert.equal(submitted.property, question);
    const line = elements.status.textContent;
    const row = {status, code, init, ctl, value, verdict:line.includes(expr), line,
      traces:elements.witness.children.length, position:elements['position-label'].textContent};
    rows.push(row);
    return row;
  }
  for (const status of ['timeout','empty-initial-domain','empty-ctl-initial-domain',
                        'non-total-model','verification-failed']) {
    for (const value of [true,false]) {
      const row = await check(status, 1, status !== 'empty-initial-domain',
                              status !== 'empty-ctl-initial-domain', value, false);
      assert.equal(row.verdict, false);
    }
  }
  const done = 'completed-within-finite-model';
  assert.equal((await check('timeout',0,true,true,false,false)).verdict,false);
  assert.equal((await check(done,1,true,true,false,false)).verdict,false);
  assert.equal((await check(done,0,false,true,false,false)).verdict,false);
  // Contradictory API input is not expected from the current Rust CLI.
  await check(done,0,true,false,false,false);
  const normal = await check('completed-with-unknown-coverage',0,true,true,false,true);
  assert.equal(normal.traces,1);
  elements.property.value = 'no_privileged_untrusted_use';
  elements.property.onchange?.();
  await drain();
  const changed = {selected:elements.property.value, previousExpressionVisible:elements.status.textContent.includes(expr),
    previousPathVisible:elements.witness.children.length !== 0};
  console.log(JSON.stringify({rows,changed},null,2));
}

vm.runInNewContext(fixture.slice(0, start) + '\n(' + inspect.toString() + ')().catch(e=>{console.error(e);process.exitCode=1;});',
  {require, __dirname:root, TextDecoder, Uint8Array, Date, console, setTimeout, setImmediate, process});
