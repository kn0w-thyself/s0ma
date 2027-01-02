// Offline parser checks. The fixture source is never evaluated.
import assert from 'node:assert/strict';
import test from 'node:test';
import { scanCommonJS } from './commonjs.mjs';

const setup = `function queue() {
  try {
    var key = ("require" + Math.random()).slice(0, 7);
    immediate = (module && module[key]).call(module, "timers").setImmediate;
  } catch (err) {}
}`;

test('record the guarded Node timer as an optional literal edge', () => {
  const result = scanCommonJS(setup, 'scheduler.cjs');
  assert.deepEqual(result.requires, ['timers']);
  assert.equal(result.mandatory.size, 0);
});

test('do not generalize a guarded timer into arbitrary computed calls', () => {
  for (const [fragment, alternate] of [
    ['"timers"', 'service'],
    ['"timers"', '"other"'],
    ['"require"', '"other"'],
    ['0, 7', '1, 7'],
    ['module[key]', 'module[other]'],
    ['immediate =', 'key = "other"; immediate ='],
    ['.setImmediate', '.other'],
    ['call(module,', 'call(receiver,'],
  ]) {
    assert.throws(() => scanCommonJS(setup.replace(fragment, alternate), 'scheduler.cjs'),
      /computed module property/, fragment);
  }
});
