// Run with: node --test analyze.test.mjs
// Every case goes through the public stdin/stdout interface.
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

const ANALYZER = fileURLToPath(new URL('./analyze.mjs', import.meta.url));
const FIRST_LINE = 10;

function run(units) {
  const result = spawnSync(process.execPath, [ANALYZER],
    {input: JSON.stringify(units), encoding: 'utf8', timeout: 40000});
  assert.ifError(result.error);
  return result;
}

function accept(units) {
  const result = run(units);
  assert.equal(result.status, 0, result.stderr);
  const facts = JSON.parse(result.stdout);
  assert.equal(facts.diagnostics, undefined, result.stdout);
  return facts;
}

function reject(units, pattern) {
  const result = run(units);
  assert.notEqual(result.status, 0, result.stdout);
  assert.equal(result.stdout, '');
  assert.match(result.stderr, pattern);
}

// Mirrors the layout emitted by unit() in probe.py.
function unit(name, parts, {imports = [], exports = []} = {}) {
  const rows = [], lines = [];
  let next = FIRST_LINE;
  const emit = (content, own = false) => {
    for (const row of content.split('\n')) {
      rows.push(row);
      lines.push(own ? next++ : null);
    }
  };
  imports.forEach(row => emit(row));
  for (const part of parts) {
    if (part.wiring) emit(`const ${part.name} = observed("${name}::${part.name}",`);
    emit(part.body, true);
    if (part.wiring) emit(`, [${part.wiring}]);`);
  }
  emit(`export { ${exports.join(', ')} };`);
  const records = parts.map(p => `{id:"${name}::${p.name}",kind:"${p.kind}",value:${
    p.kind === 'MODEL' ? 'undefined' : p.name}}`);
  emit(`export const __s0ma = [${records.join(', ')}];`);
  return {
    name, path: `src/${name}.s0ma`, lines, text: rows.join('\n') + '\n',
    parts: parts.map(p => ({name: p.name, kind: p.kind, wrapped: Boolean(p.wiring)})),
  };
}

function example(text) {
  return {name: 'shop.example.order', path: 'src/shop.s0ma', example: true, text,
    lines: text.split('\n').map((_, i) => FIRST_LINE + i)};
}

const fn = (body, kind = 'FUNCTION') => ({name: 'run', kind, body});
const RUN = 'function run(): number { return 1; }';
const prices = () => unit('prices', [{name: 'double', kind: 'FUNCTION',
  body: 'function double(value: number): number { return value * 2; }'}], {exports: ['double']});

function observedShop() {
  return unit('shop', [
    {name: 'Order', kind: 'MODEL', body: 'interface Order { total: number }'},
    {name: 'LIMIT', kind: 'CONSTANT', body: 'const LIMIT = 10;'},
    {name: 'pay', kind: 'SERVICE',
      body: 'function pay(amount: number): number { return double(amount); }',
      wiring: '{...{"name": "shop::watch", "watches": true}, evaluate: watch}'},
    {name: 'watch', kind: 'GANGLION',
      body: 'function watch(signal: { args: [number]; threw: boolean }): boolean { return signal.threw; }'},
    {name: 'check', kind: 'TEST', body: 'async function check(): Promise<void> { pay(LIMIT); }'},
  ], {
    imports: ['import { double } from "./prices.mjs";', 'import { observed } from "./dispatch.mjs";'],
    exports: ['type Order', 'pay'],
  });
}

test('generated modules, wrappers and examples stay supported', () => {
  const facts = accept([prices(), observedShop(), example(
    'import { pay } from "./shop.mjs";\nif (pay(2) !== 4) throw Error("wrong");')]);
  assert.deepEqual(facts.edges, [{source: 'shop::pay', target: 'prices::double',
    relation: 'CALLS', origin: 'body_call'}]);
  assert.ok(facts.artifacts['shop.mjs'].includes('observed("shop::pay"'));
  for (const name of ['prices.mjs', 'shop.mjs.map', 'shop.example.order.mjs'])
    assert.ok(name in facts.artifacts, name);
});

test('type errors keep the diagnostic format', () => {
  const result = run([unit('shop', [fn('function run(): number {\nreturn "wrong";\n}')])]);
  assert.equal(result.status, 0, result.stderr);
  const [diagnostic] = JSON.parse(result.stdout).diagnostics;
  assert.equal(diagnostic.file, 'src/shop.s0ma');
  assert.equal(diagnostic.line, FIRST_LINE + 1);
  assert.equal(diagnostic.code, 2322);
  assert.equal(diagnostic.generated, false);
});

test('strict checking is enabled', () => {
  const result = run([unit('shop', [fn('function run(value): number { return 1; }')])]);
  assert.equal(result.status, 0, result.stderr);
  assert.ok(JSON.parse(result.stdout).diagnostics.some(d => d.code === 7006));
});

test('literals and shadowed names are not mistaken for violations', () => {
  accept([unit('shop', [fn('function run(): string {\n' +
    'const observed = "@ts-ignore";\n' +
    'return observed + `/// <reference ${1} import("x")`;\n}')])]);
});

const functionCases = [
  ['static import', 'import { double as d } from "./prices.mjs";\n' + RUN, /module header/],
  ['export list', RUN + '\nexport { run as other };', /module header/],
  ['import hidden by a unicode line separator',
    RUN + '\n//\u2028\u2028import { double as d } from "./prices.mjs";', /module header/],
  ['export modifier', 'export ' + RUN, /export modifier/],
  ['default export modifier', 'export default ' + RUN, /export modifier/],
  ['dynamic import', 'function run(): unknown { return import("./prices.mjs"); }', /dynamic import/],
  ['computed dynamic import',
    'function run(name: string): unknown { return import(name); }', /dynamic import/],
  ['import type',
    'function run(): typeof import("./prices.mjs").double | undefined { return undefined; }',
    /import type/],
  ['import-equals', 'import Format = Intl.NumberFormat;\n' + RUN, /import-equals/],
  ['import.meta', 'function run(): unknown { return import.meta; }', /import\.meta/],
  ['reference directive', '/// <reference lib="es2022" />\n' + RUN, /reference directive/],
  ['suppressed diagnostic',
    'function run(): number {\n// @ts-expect-error hidden\nreturn "no";\n}', /suppression directive/],
  ['namespace', 'namespace Extra { export const x = 1; }\n' + RUN, /namespace/],
  ['registry access', 'function run(): void { __s0ma.length = 0; }', /reserved registration name/],
  ['extra declaration', 'const extra = 1;\n' + RUN, /unexpected declaration extra/],
  ['extra statement', RUN + '\nrun();', /unexpected declaration/],
  ['class body', 'class run {}', /Expected function/],
  ['arrow function body', 'const run = (): number => 1;', /Expected function/],
  ['ambient function', 'declare function run(): number;', /ambient declaration/],
  ['generator', 'function* run(): Generator<number> { yield 1; }', /Expected function/],
];
for (const [label, body, pattern] of functionCases)
  test('rejects ' + label, () => reject([prices(), unit('shop', [fn(body)])], pattern));

for (const keyword of ['let', 'var'])
  test(`rejects a ${keyword} constant`, () => reject([unit('shop', [
    {name: 'LIMIT', kind: 'CONSTANT', body: `${keyword} LIMIT = 1;`}])], /Expected const value/));

test('accepts a type alias as a model', () => accept([unit('shop', [
  {name: 'Order', kind: 'MODEL', body: 'type Order = { total: number };'}])]));

test('rejects a value as a model', () => reject([unit('shop', [
  {name: 'Order', kind: 'MODEL', body: 'const Order = 1;'}])], /Expected interface/));

test('rejects an unsupported component kind', () =>
  reject([unit('shop', [fn(RUN, 'WIDGET')])], /Unsupported kind WIDGET/));

test('rejects authored use of the registration function', () => {
  const imports = ['import { observed } from "./dispatch.mjs";'];
  reject([unit('shop', [fn('function run(): unknown {\n' +
    'return observed("shop::fake", function fake(): number { return 1; }, []);\n}')],
  {imports})], /reserved registration function/);
  reject([unit('shop', [fn('function run(): unknown { return { observed }; }')],
    {imports})], /reserved registration function/);
});

test('rejects a wrapper registered under another identity', () => {
  const shop = observedShop();
  shop.text = shop.text.replace('observed("shop::pay"', 'observed("shop::other"');
  reject([prices(), shop], /Expected observed wrapper/);
});

test('rejects a registry that does not match the parts', () => {
  const shop = unit('shop', [fn(RUN)]);
  shop.text = shop.text.replace('id:"shop::run"', 'id:"shop::fake"');
  reject([shop], /invalid component registration/);
});

test('examples cannot reach the dispatcher or load modules dynamically', () => {
  const shop = unit('shop', [fn(RUN)], {exports: ['run']});
  reject([shop, example('import { observed } from "./dispatch.mjs";\nconsole.log(observed);')],
    /unsafe module reference/);
  reject([shop, example('await import("./shop.mjs");')], /dynamic import/);
});

test('a service method cannot introduce decorators in a handwritten body', () => {
  const parts = [
    {name: 'trace', kind: 'FUNCTION', body: 'function trace(): any { return () => {}; }'},
    {name: 'Shop', kind: 'SERVICE', body: 'class Shop { @trace() sell(): void {} }'},
  ];
  reject([unit('shop', parts, {exports: ['Shop']})], /decorator is not supported/);
});

test('a service records generic constraints on the class and its methods', () => {
  const parts = [
    {name: 'Key', kind: 'MODEL', body: 'interface Key { id: string }'},
    {name: 'Item', kind: 'MODEL', body: 'interface Item { label: string }'},
    {name: 'Shop', kind: 'SERVICE', body:
      'class Shop<K extends Key> { sell<T extends Item>(k: K, t: T): void {} }'},
  ];
  const {edges} = accept([unit('shop', parts, {exports: ['Shop']})]);
  assert.deepEqual(edges.filter(e => e.source === 'shop::Shop' && e.relation === 'TYPE_USES')
    .map(e => e.target).sort(), ['shop::Item', 'shop::Key']);
});
