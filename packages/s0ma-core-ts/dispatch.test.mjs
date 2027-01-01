import assert from 'node:assert/strict';
import { test } from 'node:test';
import { ContractViolationError, observed, subscribe } from './dispatch.mjs';

const watcher = (name, watches, evaluate) => ({ name, watches, evaluate });

function collect(t, subscribeTo = subscribe) {
  const anomalies = [];
  t.after(subscribeTo((anomaly) => anomalies.push(anomaly)));
  return anomalies;
}

// The switches are read at import, so load a fresh copy of the module.
async function loadWithOff(variable) {
  const previous = process.env[variable];
  process.env[variable] = '0';
  try {
    return await import(`./dispatch.mjs?off=${variable}`);
  } finally {
    if (previous === undefined) delete process.env[variable];
    else process.env[variable] = previous;
  }
}

test('a held call returns its result and keeps this', () => {
  let seen;
  const add = observed('math::add', function (n) { return this.base + n; }, [
    watcher('w', true, (signal) => { seen = signal; }),
  ]);
  assert.equal(add.call({ base: 2 }, 3), 5);
  assert.equal(seen.part, 'math::add');
  assert.deepEqual(seen.args, [3]);
  assert.equal(seen.result, 5);
  assert.equal(seen.exception, null);
  assert.ok(seen.durationNs >= 0);
  assert.ok(Object.isFrozen(seen));
});

test('all watchers run in order and one error names every watched breach', (t) => {
  t.mock.method(console, 'warn', () => {});
  const anomalies = collect(t);
  const part = observed('m::p', () => 1, [
    watcher('b', true, () => ({ held: false, reason: 'first' })),
    watcher('c', false, () => false),
    watcher('a', true, () => ({ held: false, reason: 'second' })),
  ]);
  assert.throws(part, (error) => {
    assert.ok(error instanceof ContractViolationError);
    assert.equal(
      error.message,
      'Prohibition breached for m::p, watched by b: first\n' +
        'Prohibition breached for m::p, watched by a: second',
    );
    assert.equal('cause' in error, false);
    return true;
  });
  assert.deepEqual(
    anomalies.map(({ watcher: name, severity }) => [name, severity]),
    [['b', 'ERROR'], ['c', 'WARNING'], ['a', 'ERROR']],
  );
});

test('invalid verdicts are faults: watched fails, observed reports', (t) => {
  const warn = t.mock.method(console, 'warn', () => {});
  const anomalies = collect(t);
  const bodies = [
    () => 1,
    () => ({}),
    () => ({ held: 'yes' }),
    () => ({ held: true, then() {} }),
    async () => true,
    async () => { throw new Error('late'); },
    () => { throw new Error('crashed'); },
  ];
  for (const body of bodies) {
    assert.throws(observed('m::p', () => 1, [watcher('w', true, body)]), ContractViolationError);
    assert.equal(observed('m::p', () => 1, [watcher('w', false, body)])(), 1);
  }
  assert.equal(anomalies.length, bodies.length * 2);
  assert.ok(anomalies.every(({ details }) => details.outcome === 'fault'));
  assert.equal(warn.mock.callCount(), bodies.length);
});

test('thrown and rejected errors survive, or become the cause of a breach', async () => {
  const original = new Error('original');
  const parts = [
    () => { throw original; },
    async () => { throw original; },
  ];
  for (const fn of parts) {
    let seen;
    const held = observed('m::p', fn, [watcher('w', true, (signal) => { seen = signal; })]);
    await assert.rejects(async () => held(), (error) => error === original);
    assert.equal(seen.exception, original);
    assert.equal(seen.threw, true);

    const breached = observed('m::p', fn, [watcher('w', true, () => false)]);
    await assert.rejects(
      async () => breached(),
      (error) => error instanceof ContractViolationError && error.cause === original,
    );
  }
});

test('concurrent calls keep separate signals and watcher contexts', async () => {
  const innerCalls = [];
  const inner = observed('m::inner', (from) => from, [
    watcher('i', true, ({ args }) => { innerCalls.push(args[0]); }),
  ]);
  const gates = [Promise.withResolvers(), Promise.withResolvers()];
  const seen = [];
  const outer = observed('m::outer', async (id) => {
    await gates[id].promise;
    inner(`part ${id}`);
    return id * 10;
  }, [
    watcher('o', true, ({ args, result }) => {
      inner('watcher'); // Runs bare, so it is not recorded.
      seen.push([args[0], result]);
    }),
  ]);
  const calls = [outer(0), outer(1)];
  gates[1].resolve();
  await calls[1];
  gates[0].resolve();
  assert.deepEqual(await Promise.all(calls), [0, 10]);
  assert.deepEqual(seen, [[1, 10], [0, 0]]);
  assert.deepEqual(innerCalls, ['part 1', 'part 0']);
});

test('a recursive part is judged at every call, but not from its watcher', () => {
  const seen = [];
  const count = observed('m::count', (n) => (n === 0 ? 0 : 1 + count(n - 1)), [
    watcher('w', true, ({ args }) => {
      count(1);
      seen.push(args[0]);
    }),
  ]);
  assert.equal(count(2), 2);
  assert.deepEqual(seen, [0, 1, 2]);
});

test('S0MA_DISPATCH_GANGLIA=0 calls the part and nothing else', async () => {
  const off = await loadWithOff('S0MA_DISPATCH_GANGLIA');
  let runs = 0;
  const watchers = [watcher('w', true, () => { runs += 1; return false; })];
  assert.equal(off.observed('m::p', () => 1, watchers)(), 1);
  assert.equal(await off.observed('m::p', async () => 2, watchers)(), 2);
  assert.equal(runs, 0);
});

test('S0MA_VERIFY_CONTRACTS=0 reports a watched breach without raising', async (t) => {
  const log = t.mock.method(console, 'error', () => {});
  const off = await loadWithOff('S0MA_VERIFY_CONTRACTS');
  const anomalies = collect(t, off.subscribe);
  assert.equal(off.observed('m::p', () => 1, [watcher('w', true, () => false)])(), 1);
  assert.equal(anomalies[0].severity, 'ERROR');
  assert.equal(log.mock.callCount(), 1);
});

test('a failing subscriber is isolated and unsubscribe stops delivery', (t) => {
  t.mock.method(console, 'warn', () => {});
  t.mock.method(console, 'error', () => {});
  t.after(subscribe(() => { throw new Error('bad subscriber'); }));
  let received = 0;
  const unsubscribe = subscribe(() => { received += 1; });
  const part = observed('m::p', () => 1, [watcher('w', false, () => false)]);
  assert.equal(part(), 1);
  unsubscribe();
  assert.equal(part(), 1);
  assert.equal(received, 1);
});
