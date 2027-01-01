// Resolve the actual Node import conditions, then read only files pinned by
// the inventory. The lexer never evaluates a package or loads a project hook.
import { readFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { createRequire, isBuiltin } from 'node:module';
import { dirname, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { SourceTextModule, SyntheticModule } from 'node:vm';
import { init, parse } from 'es-module-lexer';
import semver from 'semver';
import { scanCommonJS } from './commonjs.mjs';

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
function moduleFormat(path) {
  if (path.endsWith('.mjs')) return 'module';
  if (!path.endsWith('.js')) return 'commonjs';
  for (let dir = dirname(path); dir !== dirname(dir); dir = dirname(dir)) {
    const manifest = resolve(dir, 'package.json');
    if (pins.has(manifest)) return JSON.parse(read(manifest)).type;
  }
}
// Node has distinct import and require resolution conditions. Record every
// edge with its actual parent. Execution is reserved for the explicit host.
function inspect(name, parent, owner, requireMode = false) {
  const resolved = requireMode
    ? createRequire(parent).resolve(name)
    : import.meta.resolve(name, pathToFileURL(parent));
  if (isBuiltin(resolved)) {
    if (!owner) throw Error('direct builtin import ' + name);
    if (!modules.has(resolved)) {
      const names = new Set(['default', ...Object.keys(process.getBuiltinModule(resolved))]);
      modules.set(resolved, {names});
    }
    return modules.get(resolved);
  }
  const path = requireMode ? resolved : fileURLToPath(resolved);
  const pin = pins.get(path);
  const label = name + ' from ' + parent;
  if (!pin) throw Error('missing or unlocked module ' + label);
  if (owner !== pin.folder && !edges.some(e => e.parent === owner && e.folder === pin.folder))
    throw Error('undeclared npm dependency ' + label);
  if (path.endsWith('.json') && !requireMode) throw Error('JSON requires CommonJS: ' + label);
  if (modules.has(path)) return modules.get(path);
  const source = read(path);
  const item = {names: new Set(['default']), aliases: [], targets: new Map()};
  modules.set(path, item);
  const format = moduleFormat(path);
  let facts;
  if (format !== 'module' && (path.endsWith('.cjs') || path.endsWith('.js'))) {
    try {
      facts = scanCommonJS(source, path);
    } catch (error) {
      // Untyped .js with module-only syntax may be ESM on the pinned host.
      // Never retry scanner policy refusals as a different format.
      if (format != null || !(error instanceof SyntaxError)) throw error;
    }
  }
  if (format === 'module' || (path.endsWith('.js') && !facts)) {
    item.mod = new SourceTextModule(source, {identifier: path});
    const [references] = parse(source, path);
    for (const ref of references) {
      if (ref.d === -2) continue;
      if (!ref.n) throw Error('computed import in ' + path);
      item.targets.set(ref.n, inspect(ref.n, path, pin.folder));
    }
  } else if (path.endsWith('.json')) {
    JSON.parse(source.replace(/^\uFEFF/, ''));
  } else if (facts) {
    item.commonjs = true;
    for (const exported of facts.names) item.names.add(exported);
    for (const dep of facts.requires) {
      // Only skip an absent, declared optional whose every call is guarded.
      if (!facts.mandatory.has(dep) && edges.some(edge => edge.parent === pin.folder &&
          edge.folder === null && edge.name === dep)) {
        try { createRequire(path).resolve(dep); }
        catch (error) {
          if (error.code === 'MODULE_NOT_FOUND') continue;
          throw error;
        }
      }
      inspect(dep, path, pin.folder, true);
    }
    for (const dep of facts.dynamic) inspect(dep, path, pin.folder);
    for (const dep of facts.reexports) {
      const target = inspect(dep, path, pin.folder, true);
      if (target.commonjs) item.aliases.push(target);
    }
  } else {
    throw Error('unsupported npm module format: ' + label);
  }
  return item;
}

await init;
const roots = new Map();
for (const [local, {from, kind}] of Object.entries(imports)) {
  if (kind === 'type') continue; // Erased. NodeNext checks the declaration binding.
  roots.set(local, inspect(from, resolve(project, 'build', 'entry.mjs'), '', kind === 'require'));
}

// A CommonJS cycle can re-export names seen later in the traversal.
let changed;
do {
  changed = false;
  for (const item of modules.values()) {
    for (const target of item.aliases ?? []) {
      for (const name of target.names) {
        if (!item.names.has(name)) {
          item.names.add(name);
          changed = true;
        }
      }
    }
  }
} while (changed);
for (const [path, item] of modules) {
  item.mod ??= new SyntheticModule([...item.names], () => {}, {identifier: path});
}
// Link only, never evaluate. CommonJS contributes synthetic names, not values.
for (const {mod} of modules.values()) {
  if (mod.status === 'unlinked')
    await mod.link((name, ref) => modules.get(ref.identifier).targets.get(name).mod);
}
console.log(JSON.stringify(Object.fromEntries(
  [...roots].map(([local, item]) => [local, Object.getOwnPropertyNames(item.mod.namespace)]))));
