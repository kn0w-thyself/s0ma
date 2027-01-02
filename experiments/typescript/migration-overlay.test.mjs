// Offline overlay checks. Fixtures live in a temporary directory; no app or Vite is loaded.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { mkdirSync, mkdtempSync, realpathSync, renameSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { migrationOverlay } from './migration-overlay.mjs';

const source = 'export const named = 7;\nexport function fn() { return named; }\n';
const facade = "export { named, fn, fn as default } from '../../build/module.mjs';\n";
const manifest = '{"type":"module"}';
const digest = (text) => `sha256:${createHash('sha256').update(text).digest('hex')}`;
const dataUrl = (code) => `data:text/javascript,${encodeURIComponent(code)}`;

function write(file, text) {
  mkdirSync(path.dirname(file), { recursive: true });
  writeFileSync(file, text);
}

function fixture(t, change = () => {}) {
  const base = realpathSync(mkdtempSync(path.join(tmpdir(), 'migration-overlay-')));
  t.after(() => rmSync(base, { recursive: true, force: true }));
  const root = path.join(base, 'root');
  const draft = path.join(base, 'draft');
  const receipt = {
    schema: 's0ma-typescript-incremental-migration@1-experiment',
    applied: true,
    declarations_match: true,
    files: [{
      path: 'src/module.ts',
      sha256: digest(source),
      module: 'module',
      compatibility: 'compat/src/module.js',
      defaultExport: 'fn',
    }],
    compatibility: [{ path: 'compat/package.json', sha256: digest(manifest) }, { path: 'compat/src/module.js', sha256: digest(facade) }],
  };
  write(path.join(root, 'src/module.ts'), source);
  write(path.join(draft, 'src/module.s0ma'), 'draft');
  write(path.join(draft, 'build/module.mjs'), source);
  write(path.join(draft, 'build/build.s0ma.json'), JSON.stringify({
    schema: 's0ma-build-manifest@2-experiment', language: 'typescript', mode: 'migration',
    hashes: { 'module.mjs': digest(source) },
    modules: [{
      name: 'module', source: 'src/module.s0ma', source_hash: digest('draft'),
      output: 'module.mjs', output_hash: digest(source),
    }],
  }));
  write(path.join(draft, 'compat/package.json'), manifest);
  write(path.join(draft, 'compat/src/module.js'), facade);
  change(receipt, { base, root, draft });
  write(path.join(draft, 's0ma-migration.json'), JSON.stringify(receipt));
  return { base, root, draft, id: path.join(root, 'src/module.ts') };
}

// Accept rejection during either plugin creation or loading.
const load = async ({ root, draft, id }) => migrationOverlay(root, draft).load(id);

// Replace the draft import with inline JavaScript so Node need not support TypeScript.
async function evaluate(result) {
  const code = typeof result === 'string' ? result : result?.code;
  assert.equal(typeof code, 'string');
  let imports = 0;
  const linked = code.replace(/(["'])([^"'\n]*module\.js[^"'\n]*)\1/g, (_, quote, specifier) => {
    imports += 1;
    assert.ok(specifier.replace(/\\+/g, '/').includes('/draft/compat/src/module.js'), specifier);
    return JSON.stringify(dataUrl(source + 'export default fn;'));
  });
  assert.ok(imports > 0, 'overlay must import the draft module');
  return import(dataUrl(linked));
}

test('re-export named and selected default bindings as ESM', async (t) => {
  const paths = fixture(t);
  assert.equal(migrationOverlay(paths.root, paths.draft).enforce, 'pre');
  const module = await evaluate(await load(paths));
  assert.equal(module.named, 7);
  assert.equal(module.fn(), 7);
  assert.equal(module.default, module.fn);
});

test('do not invent a default export', async (t) => {
  const paths = fixture(t, (receipt) => { delete receipt.files[0].defaultExport; });
  const module = await evaluate(await load(paths));
  assert.equal(module.named, 7);
  assert.equal('default' in module, false);
});

test('return null for unknown and outside module ids', async (t) => {
  const paths = fixture(t);
  for (const id of [
    path.join(paths.root, 'src/unknown.ts'),
    path.join(paths.base, 'outside.js'),
    `${paths.root}/../outside.js`,
    'virtual:unknown',
  ]) {
    assert.equal(await load({ ...paths, id }), null, id);
  }
});

for (const [name, file] of [
  ['source', 'src/module.ts'],
  ['facade', 'compat/src/module.js'],
  ['manifest', 'compat/package.json'],
  ['draft', 'src/module.s0ma'],
  ['implementation', 'build/module.mjs'],
]) {
  test(`reject ${name} drift`, async (t) => {
    const paths = fixture(t);
    await evaluate(await load(paths));
    write(path.join(name === 'source' ? paths.root : paths.draft, file), '// drift\n');
    await assert.rejects(load(paths));
  });
}

test('reject receipt paths that escape the draft', async (t) => {
  const sourcePaths = fixture(t, (receipt, { base }) => {
    write(path.join(base, 'outside.ts'), source);
    receipt.files[0].path = '../outside.ts';
  });
  await assert.rejects(load({ ...sourcePaths, id: path.join(sourcePaths.base, 'outside.js') }));

  const facadePaths = fixture(t, (receipt, { base }) => {
    write(path.join(base, 'outside.js'), facade);
    receipt.files[0].compatibility = '../outside.js';
    receipt.compatibility[1].path = '../outside.js';
  });
  await assert.rejects(load(facadePaths));
});

test('reject mismatched receipts', async (t) => {
  for (const [name, change] of [
    ['schema', (receipt) => { receipt.schema = 'other'; }],
    ['applied', (receipt) => { receipt.applied = false; }],
    ['declarations', (receipt) => { receipt.declarations_match = false; }],
    ['source digest', (receipt) => { receipt.files[0].sha256 = digest('other'); }],
    ['facade digest', (receipt) => { receipt.compatibility[1].sha256 = digest('other'); }],
    ['missing facade', (receipt) => { receipt.compatibility = []; }],
  ]) {
    await assert.rejects(load(fixture(t, change)), undefined, name);
  }
});

test('report only intercepted modules and check the Vite root', (t) => {
  const { root, draft, id } = fixture(t);
  const hits = [];
  const plugin = migrationOverlay(root, draft, name => hits.push(name));
  plugin.configResolved({ root });
  assert.throws(() => plugin.configResolved({ root: draft }), /Vite root/);
  for (const query of ['raw', 'url', 'import&worker', 'custom']) {
    assert.equal(plugin.load(id + '?' + query), null);
  }
  assert.equal(typeof plugin.load(id + '?t=123&v=test'), 'string');
  assert.deepEqual(hits, ['src/module.ts']);
  write(id, '// watch mode drift');
  assert.throws(() => plugin.load(id), /hash mismatch/);
});

test('reject a valid hash for another module', (t) => {
  const { root, draft } = fixture(t, receipt => {
    receipt.files[0].path = 'src/moved.ts';
  });
  write(path.join(root, 'src/moved.ts'), source);
  assert.throws(() => migrationOverlay(root, draft), /unknown compatibility/);
});

test('reject a linked source directory even with identical contents', (t) => {
  const { root, draft } = fixture(t);
  const dir = path.join(root, 'src');
  renameSync(dir, dir + '-other');
  symlinkSync(dir + '-other', dir, 'junction');
  assert.throws(() => migrationOverlay(root, draft), /expected a real directory/);
});

test('match paths when Vite resolves a linked ancestor differently', (t) => {
  const { base, root, draft } = fixture(t);
  const alternate = path.join(base, 'via');
  const parent = path.join(base, 'parent');
  mkdirSync(parent);
  const moved = path.join(parent, 'root');
  renameSync(root, moved);
  symlinkSync(parent, alternate, 'junction');
  const plugin = migrationOverlay(moved, draft);
  const configured = path.join(alternate, 'root');
  plugin.configResolved({ root: configured });
  assert.equal(typeof plugin.load(path.join(configured, 'src/module.ts')), 'string');
});
