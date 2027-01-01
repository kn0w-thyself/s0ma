// Resolve the actual Node import conditions, then read only files pinned by
// the inventory. The lexer never evaluates a package or loads a project hook.
import { readFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { isBuiltin } from 'node:module';
import { dirname, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { SourceTextModule, SyntheticModule } from 'node:vm';
import { init, parse } from 'es-module-lexer';
import semver from 'semver';

const project = process.argv[2];
const { packages, edges, imports } = JSON.parse(readFileSync(0, 'utf8'));
const pins = new Map();
for (const [folder, {files}] of Object.entries(packages)) {
  for (const [path, hash] of Object.entries(files)) {
    pins.set(resolve(project, folder, path), {hash, folder});
  }
}
for (const {name, folder, ranges} of edges) {
  for (const range of ranges) {
    if (folder && !semver.satisfies(packages[folder].version, range))
      throw Error(name + '@' + packages[folder].version + ' does not satisfy ' + range);
  }
}

const modules = new Map();
function read(path) {
  const data = readFileSync(path);
  if ('sha256:' + createHash('sha256').update(data).digest('hex') !== pins.get(path)?.hash)
    throw Error('changed npm input ' + path);
  return data.toString('utf8');
}
function isESM(path) {
  if (path.endsWith('.mjs')) return true;
  if (!path.endsWith('.js')) return false;
  for (let dir = dirname(path); dir !== dirname(dir); dir = dirname(dir)) {
    const manifest = resolve(dir, 'package.json');
    if (pins.has(manifest)) return JSON.parse(read(manifest)).type === 'module';
  }
  return false;
}
function inspect(name, parent, owner) {
  const url = import.meta.resolve(name, pathToFileURL(parent));
  // The package's own imports map can resolve #aliases to Node builtins.
  if (isBuiltin(url) && owner) {
    // Only Node's own builtins supply export names. Do not import any
    // installed dependency or run an initializer during linking.
    if (!modules.has(url)) {
      const keys = new Set(['default', ...Object.keys(process.getBuiltinModule(url))]);
      modules.set(url, new SyntheticModule([...keys], () => {}, {identifier: url}));
    }
    return modules.get(url);
  }
  const path = fileURLToPath(url);
  const pin = pins.get(path);
  const label = name + ' from ' + parent;
  if (!pin) throw Error('missing or unlocked module ' + label);
  if (owner !== pin.folder && !edges.some(e => e.parent === owner && e.folder === pin.folder))
    throw Error('undeclared npm dependency ' + label);
  if (modules.has(path)) return modules.get(path);
  if (!isESM(path)) throw Error('expected an ES module for ' + label);
  const source = read(path);
  const mod = new SourceTextModule(source, {identifier: path});
  modules.set(path, mod);
  const [references] = parse(source, path);
  for (const ref of references) {
    if (ref.d === -2) continue; // import.meta
    if (!ref.n) throw Error('computed import in ' + path);
    inspect(ref.n, path, pin.folder);
  }
  return mod;
}

// Link, never evaluate. This catches invalid syntax and missing re-exports.
// Linking each remaining root also covers literal dynamic imports.
await init;
const roots = new Map();
for (const name of new Set(Object.values(imports))) {
  roots.set(name, inspect(name, resolve(project, 'build', 'entry.mjs'), ''));
}
for (const mod of modules.values()) {
  if (mod.status === 'unlinked') {
    await mod.link((name, ref) => inspect(name, ref.identifier, pins.get(ref.identifier).folder));
  }
}
console.log(JSON.stringify(Object.fromEntries(
  [...roots].map(([name, mod]) => [name, Object.getOwnPropertyNames(mod.namespace)]))));
