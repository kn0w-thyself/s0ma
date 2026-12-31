// Explicit execution only. The build and the inspector never run these cases.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { SourceMap } from 'node:module';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const [, , directory, action] = process.argv;
const root = pathToFileURL(resolve(directory) + '/');
const load = name => import(new URL(name, root));
const read = name => JSON.parse(readFileSync(new URL(name, root), 'utf8'));
const host = await load('host.mjs');

function trace(error, name) {
  const frame = error.stack.split('\n').find(line => line.includes('/' + name + '.mjs:'));
  const [, line, column] = frame.match(/:(\d+):(\d+)\)?$/);
  const map = new SourceMap(read(name + '.mjs.map'));
  const { originalLine, originalColumn } = map.findEntry(+line - 1, +column - 1);
  const {source, lines} = read(name + '.s0ma.map');
  assert.ok(lines[originalLine]);
  return { source, line: lines[originalLine], column: originalColumn + 5 };
}

async function shop() {
  const {registry, inspect} = await host.start();
  assert.equal(registry.size, 4);
  assert.equal(registry.get('catalog_domain::Product').value, undefined);
  assert.equal(inspect('component Product').component.kind, 'MODEL');
  const handle = registry.get('api_presentation::handle_order_request').value;
  const product = {sku:'42', name:'Widget', unit_price_cents:250};
  assert.deepEqual(handle(product, 3), {sku:'42', quantity:3, total_cents:750});
  assert.equal(handle(product, 0).error, 'quantity must be at least 1');
  const all = await host.start({tests:true});
  const tests = [...all.registry.values()].filter(item => item.kind === 'TEST');
  assert.equal(tests.length, 3);
  for (const {value} of tests) await value();
  const price = registry.get('catalog_domain::price_of').value;
  assert.throws(() => price(product, 0), error => {
    console.log(JSON.stringify(trace(error, 'catalog_domain')));
    return error instanceof RangeError;
  });
}

async function refunds() {
  const {registry} = await host.start();
  const {subscribe, ContractViolationError} = await load('dispatch.mjs');
  const {refunds, prices} = JSON.parse(readFileSync(new URL('./cases.json', import.meta.url)));
  const price = registry.get('refunds::bounded_price').value;
  for (const c of prices) {
    if (c.total === null) assert.throws(() => price(c.cents, c.quantity), RangeError);
    else assert.equal(price(c.cents, c.quantity), c.total);
  }
  const refund = registry.get('refunds::refund').value;
  const approvals = new Map(refunds.map(c => [c.request.id, c.approval]));
  const calls = [], audits = [], anomalies = [];
  subscribe(event => anomalies.push(event));
  const rejected = new Error('provider rejected');
  let running = 0, peak = 0;
  // Bind the journal to the invocation. The service cannot hide an
  // attempt by submitting another request ID to the fake adapter.
  const fake = id => ({
    recorded: [],
    approval: key => key === id ? structuredClone(approvals.get(id)) : null,
    async pay(request) {
      calls.push(structuredClone(request));
      this.recorded.push(structuredClone(request));
      peak = Math.max(peak, ++running);
      await Promise.resolve();
      --running;
      if (request.reject) throw rejected;
    },
    attempts() { return structuredClone(this.recorded); },
    audit: (id, threw) => audits.push({id, threw}),
  });
  const hosts = refunds.map(c => fake(c.request.id));
  const outcomes = await Promise.allSettled(refunds.map((c,i) => refund({...c.request}, hosts[i])));
  const dispatch = process.env.S0MA_DISPATCH_GANGLIA !== '0';
  const raises = dispatch && process.env.S0MA_VERIFY_CONTRACTS !== '0';
  const mutation = ['bypass', 'changed-id'].includes(action);
  let denied = 0;
  for (const [i, {request, calls: count, outcome}] of refunds.entries()) {
    const attempts = hosts[i].attempts();
    const result = outcomes[i];
    const bypassed = mutation && outcome === 'denied';
    if (outcome === 'denied') ++denied;
    // The ordinary oracle MUST disagree with each unauthorized attempt.
    if (bypassed) assert.notEqual(attempts.length, count);
    if (action === 'changed-id' && outcome === 'denied') {
      assert.equal(attempts.length, 1);
      assert.equal(attempts[0].id, request.id + '-different');
    } else assert.deepEqual(attempts, bypassed || count ? [request] : []);
    const seen = audits.filter(a => a.id === request.id);
    assert.deepEqual(seen, dispatch ? [{id: request.id, threw: attempts.length > 0 && request.reject}] : []);
    if (bypassed && raises) {
      assert.ok(result.reason instanceof ContractViolationError);
      if (request.reject) assert.equal(result.reason.cause, rejected);
      assert.match(result.reason.message, /watch_refund.*verdict was not held/);
    } else if (outcome === 'rejected' || (bypassed && request.reject)) {
      assert.equal(result.reason, rejected);
    } else {
      assert.equal(result.value, bypassed ? 'refunded' : outcome);
    }
  }
  const expected = refunds.reduce((n, c) => n + c.calls, 0);
  assert.equal(calls.length, expected + (mutation ? denied : 0));
  assert.ok(peak >= 2);
  assert.equal(anomalies.length, mutation && dispatch ? denied : 0);
  assert.ok(anomalies.every(a => a.severity === 'ERROR' && a.details.outcome === 'breach'));
  console.log(JSON.stringify({denied, totalAttempts:calls.length, audits:audits.length,
    breaches:anomalies.length, prices: prices.length}));
}

if (action === 'inspect') {
  const {inspect} = host.verify();
  console.log(JSON.stringify(JSON.parse(readFileSync(0, 'utf8')).map(inspect)));
} else if (action === 'shop') await shop();
else if (['refund', 'bypass', 'changed-id'].includes(action)) await refunds();
else if (action === 'start') await host.start();
else throw Error('unknown action');
