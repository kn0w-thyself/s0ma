// Resolve the actual Node import conditions, then read only files pinned by
// the inventory. The lexer never evaluates a package or loads a project hook.
import { readFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { isBuiltin } from 'node:module';
import { dirname, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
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

const seen = new Set();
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
  if (isBuiltin(name) && owner) return;
  const url = import.meta.resolve(name, pathToFileURL(parent));
  const path = fileURLToPath(url);
  const pin = pins.get(path);
  const label = name + ' from ' + parent;
  if (!pin) throw Error('missing or unlocked module ' + label);
  if (owner !== pin.folder && !edges.some(e => e.parent === owner && e.folder === pin.folder))
    throw Error('undeclared npm dependency ' + label);
  if (seen.has(path)) return;
  seen.add(path);
  if (!isESM(path)) throw Error('expected an ES module for ' + label);
  const [references] = parse(read(path), path);
  for (const ref of references) {
    if (ref.d === -2) continue; // import.meta
    if (!ref.n) throw Error('computed import in ' + path);
    inspect(ref.n, path, pin.folder);
  }
}

await init;
for (const name of Object.values(imports)) {
  inspect(name, resolve(project, 'build', 'entry.mjs'), '');
}
