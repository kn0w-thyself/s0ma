// Synthetic builds in temporary directories. Run with: node --test host.test.mjs
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { pathToFileURL } from 'node:url';

const HOST = readFileSync(new URL('./host.mjs', import.meta.url));
// The host only needs the factory, so these tests do not depend on inspector queries.
const INSPECTOR =
  'export const createInspector = context => query => ({ query, schema: context.schema });\n';
const digest = data => 'sha256:' + createHash('sha256').update(data).digest('hex');

// Generated code has no imports, so evaluation order is the order the host chose.
function define(name, { role = 'source', uses = [], kinds = { run: 'FUNCTION' }, code } = {}) {
  const names = Object.keys(kinds);
  const values = names.filter(n => kinds[n] !== 'MODEL');
  const records = names.map(n =>
    `{id:'${name}::${n}',kind:'${kinds[n]}',value:${kinds[n] === 'MODEL' ? 'undefined' : n}}`);
  const body = code ?? [
    ...values.map(n => `function ${n}() { return '${name}'; }`),
    `export { ${values.join(', ')} };`,
    `export const __s0ma = [${records.join(', ')}];`,
  ].join('\n');
  return {
    entry: {
      name, role, source: `${role === 'test' ? 'tests' : 'src'}/${name}.s0ma`,
      source_map: `${name}.s0ma.map`, source_hash: digest('source'),
      ir: `${name}.s0ma.json`, output: `${name}.mjs`,
    },
    doc: {
      schema_version: '3.0.0', module: { name }, examples: [],
      imports: { uses: { value: uses } }, exports: { value: names },
      components: names.map(n => ({ canonical_id: `${name}::${n}`, kind: kinds[n] })),
    },
    code: `globalThis.hostTestLoads.push('${name}');\n${body}\n`,
  };
}

// editContext runs before hashing; tamper runs after hashing, before the manifest is written.
async function build(t, modules, {
  editContext = () => {}, tamper = () => {}, order = modules.map(m => m.entry.name),
} = {}) {
  globalThis.hostTestLoads = [];
  const directory = mkdtempSync(join(tmpdir(), 's0ma host '));
  t.after(() => rmSync(directory, { recursive: true, force: true }));
  const files = {
    'dispatch.mjs': '', 'inspect.mjs': INSPECTOR, 'host.mjs': HOST, 'prompt.md': 'card\n',
  };
  for (const { entry, doc, code } of modules) {
    files[entry.ir] = JSON.stringify({
      schema_version: '4.0.0-experiment', language: 'typescript', runtime: 'node', model: doc,
    });
    files[entry.output] = code;
    for (const suffix of ['.s0ma.map', '.mjs.map', '.d.mts']) files[entry.name + suffix] = '';
    entry.output_hash = digest(code);
  }
  const context = {
    schema: 's0ma-self-context@1',
    provenance: { authored_text_trust: 'untrusted_project_data', authority: 'canonical_ir' },
    source_ir: modules.filter(m => m.entry.role === 'source')
      .map(({ entry }) => ({ path: entry.ir, sha256: digest(files[entry.ir]) })),
  };
  editContext(context);
  files['context.json'] = JSON.stringify(context);
  const hashes = {};
  for (const [name, data] of Object.entries(files)) {
    writeFileSync(join(directory, name), data);
    hashes[name] = digest(data);
  }
  const reference = path => ({ path, sha256: hashes[path] });
  const manifest = {
    schema: 's0ma-build-manifest@2-experiment', language: 'typescript', runtime: 'node',
    toolchain: {node: process.version, typescript: '7.1.2'},
    topological_import_order: order, modules: modules.map(m => m.entry),
    self_context: { json: reference('context.json'), prompt_card: reference('prompt.md') },
    hashes,
  };
  tamper(manifest, directory);
  writeFileSync(join(directory, 'build.s0ma.json'), JSON.stringify(manifest));
  return import(pathToFileURL(join(directory, 'host.mjs')).href);
}

test('loads dependencies first and keeps tests out of production', async t => {
  const host = await build(t, [
    define('z_test', { role: 'test', uses: ['a.run as check'] }),
    define('a', { uses: ['c.run as price', 'b.run'] }),
    define('c'),
    define('b', { uses: ['c.run'] }),
  ], {order: ['c', 'b', 'a', 'z_test']});
  const { byName, inspect } = host.verify();
  assert.deepEqual([...byName.keys()], ['c', 'b', 'a', 'z_test']);
  assert.equal(inspect('anything').schema, 's0ma-self-context@1');
  assert.deepEqual(globalThis.hostTestLoads, []);

  const production = await host.start();
  assert.deepEqual(globalThis.hostTestLoads, ['c', 'b', 'a']);
  assert.deepEqual([...production.registry.keys()], ['c::run', 'b::run', 'a::run']);
  assert.equal(production.registry.get('a::run').value(), 'a');

  const all = await host.start({ tests: true });
  assert.deepEqual(globalThis.hostTestLoads, ['c', 'b', 'a', 'z_test']);
  assert.equal(all.registry.size, 4);
});

test('registers type-only exports without a runtime value', async t => {
  const host = await build(t, [define('a', { kinds: { Item: 'MODEL', run: 'FUNCTION' } })]);
  const { registry } = await host.start();
  assert.deepEqual(registry.get('a::Item'), { kind: 'MODEL', value: undefined });
  assert.equal(typeof registry.get('a::run').value, 'function');
});

const changed = (module, edit) => { edit(module); return module; };
const tampered = tamper => [[define('a')], { tamper }];
const withContext = editContext => [[define('a')], { editContext }];

const staticCases = [
  ['missing order', /invalid dependency order/, () => tampered(m => { delete m.topological_import_order; })],
  ['wrong compiler', /build toolchain/, () => tampered(m => { m.toolchain.typescript = '0'; })],
  ['missing js map', /missing artifact/, () => tampered(m => { delete m.hashes['a.mjs.map']; })],
  ['missing declaration', /missing artifact/, () => tampered(m => { delete m.hashes['a.d.mts']; })],
  ['missing source hash', /bad source hash/, () => tampered(m => { delete m.modules[0].source_hash; })],
  ['wrong source map', /bad source map/, () => tampered(m => { m.modules[0].source_map = 'b.s0ma.map'; })],
  ['test in production', /production contains test/, () => [[define('a', { kinds: { run: 'TEST' } })]]],
  ['missing dependency', /bad import gone\.run/, () => [[define('a', { uses: ['gone.run'] })]]],
  ['missing imported symbol', /bad import b\.absent/,
    () => [[define('a', { uses: ['b.absent'] }), define('b')]]],
  ['production importing a test', /bad import b\.run/,
    () => [[define('a', { uses: ['b.run as helper'] }), define('b', { role: 'test' })]]],
  ['cyclic imports', /cyclic import a -> b -> a/,
    () => [[define('a', { uses: ['b.run'] }), define('b', { uses: ['a.run'] })]]],
  ['duplicate component ID', /duplicate component a::run/,
    () => [[changed(define('a'), m => m.doc.components.push(m.doc.components[0]))]]],
  ['component of another module', /bad component b::run/,
    () => [[changed(define('a'), m => { m.doc.components[0].canonical_id = 'b::run'; })]]],
  ['export without a component', /missing export a::ghost/,
    () => [[changed(define('a'), m => m.doc.exports.value.push('ghost'))]]],
  ['malformed uses', /malformed uses/,
    () => [[changed(define('a'), m => { m.doc.imports.uses.value = 'b.run'; })]]],
  ['source paths differing only by case', /duplicate path src\/A\.s0ma/,
    () => [[define('a'), changed(define('b'), m => { m.entry.source = 'src/A.s0ma'; })]]],
  ['module replacing a runtime file', /duplicate path dispatch\.mjs/, () => [[define('dispatch')]]],
  ['duplicate module', /bad module/, () => tampered(m => m.modules.push(m.modules[0]))],
  ['unsafe module name', /bad module/, () => tampered(m => { m.modules[0].name = '../a'; })],
  ['absent module name', /bad module/, () => tampered(m => { delete m.modules[0].name; })],
  ['unknown role', /bad module role/, () => tampered(m => { m.modules[0].role = 'tool'; })],
  ['source path escape', /unsafe source path/,
    () => tampered(m => { m.modules[0].source = 'src/../../a.s0ma'; })],
  ['Windows source path escape', /unsafe source path/,
    () => tampered(m => { m.modules[0].source = 'src\\..\\a.s0ma'; })],
  ['artifact path escape', /unsafe artifact path/,
    () => tampered(m => { m.hashes['../x.mjs'] = digest(''); })],
  ['Windows artifact path', /unsafe artifact path/,
    () => tampered(m => { m.hashes['C:\\x.mjs'] = digest(''); })],
  ['changed artifact', /artifact drift a\.mjs/,
    () => tampered((_, directory) => writeFileSync(join(directory, 'a.mjs'), 'changed'))],
  ['wrong output hash', /bad output/,
    () => tampered(m => { m.modules[0].output_hash = digest('other'); })],
  ['wrong schema', /wrong target/, () => tampered(m => { m.schema = 'other'; })],
  ['malformed module list', /malformed modules/, () => tampered(m => { m.modules = {}; })],
  ['malformed hashes', /malformed hashes/, () => tampered(m => { m.hashes = null; })],
  ['wrong companion hash', /bad companion reference/,
    () => tampered(m => { m.self_context.json.sha256 = digest('other'); })],
  ['context missing a module', /incomplete context/,
    () => withContext(c => { c.source_ir = []; })],
  ['context repeating a module', /bad source IR/,
    () => withContext(c => c.source_ir.push(c.source_ir[0]))],
  ['context with a wrong IR hash', /bad source IR/,
    () => withContext(c => { c.source_ir[0].sha256 = digest('other'); })],
  ['malformed context provenance', /malformed context provenance/,
    () => withContext(c => { delete c.provenance; })],
];

for (const [title, pattern, setup] of staticCases) {
  test('rejects before import: ' + title, async t => {
    const host = await build(t, ...setup());
    assert.throws(() => host.verify(), pattern);
    await assert.rejects(host.start({ tests: true }), pattern);
    assert.deepEqual(globalThis.hostTestLoads, []);
  });
}

const RUN = "{id:'a::run',kind:'FUNCTION',value:run}";
const runtimeCases = [
  ['extra export', /unregistered export extra/,
    `export function run() {}\nexport const extra = 1;\nexport const __s0ma = [${RUN}];`],
  ['duplicate registration', /bad registration a::run/,
    `export function run() {}\nexport const __s0ma = [${RUN}, ${RUN}];`],
  ['missing registration', /missing registration/,
    'export function run() {}\nexport const __s0ma = [];'],
  ['absent registrations', /malformed registrations of a/, 'export function run() {}'],
  ['missing export', /export and registered value differ a::run/,
    `function run() {}\nexport const __s0ma = [${RUN}];`],
  ['different callable', /export and registered value differ a::run/,
    "export function run() {}\nexport const __s0ma = [{id:'a::run',kind:'FUNCTION',value() {}}];"],
  ['non-callable function', /missing callable/,
    `export const run = 1;\nexport const __s0ma = [${RUN}];`],
  ['type-only export with a value', /type-only binding has a value/,
    "export const Item = {};\nexport const __s0ma = [{id:'a::Item',kind:'MODEL',value:undefined}];",
    { Item: 'MODEL' }],
];

for (const [title, pattern, code, kinds] of runtimeCases) {
  test('rejects on start: ' + title, async t => {
    const host = await build(t, [define('a', { code, kinds })]);
    host.verify();
    assert.deepEqual(globalThis.hostTestLoads, []);
    await assert.rejects(host.start(), pattern);
  });
}
