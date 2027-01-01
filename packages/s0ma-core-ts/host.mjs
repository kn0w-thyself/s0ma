// Offline experiment for a trusted build. Hashes detect drift, not authorship.
// No application code runs while verifying the records or opening inspection.
import { createHash } from 'node:crypto';
import { readFileSync, lstatSync } from 'node:fs';
import { createInspector } from './inspect.mjs';

const defaultRoot = new URL('.', import.meta.url);
const requireThat = (condition, message) => { if (!condition) throw Error(message); };
const identifier = value => typeof value === 'string' && /^[A-Za-z_]\w*$/.test(value);
const record = (value, what) => {
  requireThat(value !== null && typeof value === 'object' && !Array.isArray(value),
    'malformed ' + what);
  return value;
};
const list = (value, what) => {
  requireThat(Array.isArray(value), 'malformed ' + what);
  return value;
};
const KINDS = new Set(['FUNCTION', 'SERVICE', 'ADAPTER', 'MODEL', 'CONSTANT', 'EXCEPTION', 'TEST', 'GANGLION']);
const kindOf = component => component.kind ?? String(component.declaration_type).toUpperCase();
const file = (root, name) => {
  requireThat(typeof name === 'string' && /^[a-zA-Z_][\w.-]*$/.test(name), 'unsafe artifact path');
  const url = new URL(name, root);
  requireThat(lstatSync(url).isFile(), 'expected regular file ' + name);
  return url;
};
const hash = bytes => 'sha256:' + createHash('sha256').update(bytes).digest('hex');

// Fold case and Unicode form: macOS and Windows may resolve both spellings to one file.
const uniquePaths = () => {
  const seen = new Set();
  return path => {
    const key = path.normalize('NFC').toLowerCase();
    requireThat(!seen.has(key), 'duplicate path ' + path);
    seen.add(key);
  };
};

// Source paths are POSIX-style metadata on every platform and are never opened here.
const safeSource = (path, role) => {
  if (typeof path !== 'string' || /[\\:]/.test(path) || !path.endsWith('.s0ma')) return false;
  const parts = path.split('/');
  return parts.length > 1 && parts[0] === (role === 'test' ? 'tests' : 'src') &&
    parts.every(part => part && part !== '.' && part !== '..');
};

function checkIR(wrapped, name) {
  requireThat(wrapped?.schema_version === '4.0.0-experiment' &&
    wrapped.language === 'typescript' && wrapped.runtime === 'node' &&
    Object.keys(wrapped).length === 4, 'wrong IR target ' + name);
  const doc = wrapped.model;
  record(doc, 'IR ' + name);
  requireThat(doc.module?.name === name && doc.schema_version === '3.0.0', 'wrong IR');
  const ids = new Set();
  for (const component of list(doc.components, 'components of ' + name)) {
    const { canonical_id: id } = record(component, 'component of ' + name);
    requireThat(typeof id === 'string' && id.startsWith(name + '::') &&
      identifier(id.slice(name.length + 2)) && KINDS.has(kindOf(component)), 'bad component ' + id);
    requireThat(!ids.has(id), 'duplicate component ' + id);
    ids.add(id);
  }
  const exports = list(record(doc.exports, 'exports of ' + name).value ?? [], 'exports of ' + name);
  requireThat(new Set(exports).size === exports.length, 'duplicate export in ' + name);
  for (const symbol of exports) {
    requireThat(ids.has(name + '::' + symbol), 'missing export ' + name + '::' + symbol);
  }
  const { uses } = record(doc.imports, 'imports of ' + name);
  list(record(uses, 'uses of ' + name).value ?? [], 'uses of ' + name);
  return doc;
}

// Dependencies first, then by name, whatever order the manifest lists.
function loadOrder(byName, dependencies) {
  const ordered = new Map();
  const visiting = new Set();
  const visit = name => {
    if (ordered.has(name)) return;
    requireThat(!visiting.has(name), 'cyclic import ' + [...visiting, name].join(' -> '));
    visiting.add(name);
    for (const dependency of [...dependencies.get(name)].sort()) visit(dependency);
    visiting.delete(name);
    ordered.set(name, byName.get(name));
  };
  for (const name of [...byName.keys()].sort()) visit(name);
  return ordered;
}

export function verify(root = defaultRoot) {
  requireThat(root instanceof URL && root.protocol === 'file:' && root.pathname.endsWith('/') &&
    !root.search && !root.hash, 'expected a local build directory URL');
  const manifest = record(JSON.parse(readFileSync(file(root, 'build.s0ma.json'), 'utf8')), 'manifest');
  requireThat(manifest.schema === 's0ma-build-manifest@2-experiment' &&
    manifest.language === 'typescript' && manifest.runtime === 'node', 'wrong target');
  const tools = record(manifest.toolchain, 'toolchain');
  requireThat(tools.typescript === '7.1.2' && /^v\d+\.\d+\.\d+$/.test(tools.node),
    'unrecognized build toolchain');
  const hashes = record(manifest.hashes, 'hashes');
  const modules = list(manifest.modules, 'modules');
  const refs = record(manifest.self_context, 'self context');
  const read = path => {
    const bytes = readFileSync(file(root, path));
    requireThat(hash(bytes) === hashes[path], 'artifact drift ' + path);
    return bytes.toString('utf8');
  };
  const listed = uniquePaths();
  for (const path of Object.keys(hashes)) {
    listed(path);
    read(path);
  }
  // Claiming the fixed names also keeps modules from replacing runtime files.
  const unique = uniquePaths();
  const unclaimed = new Set(Object.keys(hashes));
  const claim = path => {
    unique(path);
    requireThat(unclaimed.delete(path), 'missing artifact ' + path);
  };
  unique('build.s0ma.json');
  for (const path of ['dispatch.mjs', 'inspect.mjs', 'host.mjs']) {
    claim(path);
    read(path);
  }
  const byName = new Map();
  for (const entry of modules) {
    const { name, role, source, ir, output } = record(entry, 'module entry');
    requireThat(identifier(name) && !byName.has(name), 'bad module');
    requireThat(role === 'source' || role === 'test', 'bad module role');
    requireThat(ir === name + '.s0ma.json' && output === name + '.mjs' &&
      entry.output_hash === hashes[output] && typeof hashes[output] === 'string', 'bad output');
    requireThat(safeSource(source, role), 'unsafe source path');
    unique(source);
    for (const path of [ir, output]) claim(path);
    requireThat(/^sha256:[0-9a-f]{64}$/.test(entry.source_hash), 'bad source hash');
    requireThat(entry.source_map === name + '.s0ma.map', 'bad source map');
    for (const suffix of ['.s0ma.map', '.mjs.map', '.d.mts']) claim(name + suffix);
    const doc = checkIR(JSON.parse(read(ir)), name);
    requireThat(role === 'test' || !doc.components.some(c => kindOf(c) === 'TEST'),
      'production contains test ' + name);
    for (const example of list(doc.examples, 'examples of ' + name)) {
      requireThat(example.module === name && identifier(example.name) &&
        example.runs_in === 'standalone', 'bad example ' + name);
      const base = name + '.example.' + example.name;
      for (const suffix of ['.mjs', '.s0ma.map', '.mjs.map', '.d.mts']) claim(base + suffix);
    }
    byName.set(name, {entry, doc});
  }
  const production = modules.filter(m => m.role === 'source');
  requireThat(production.length > 0, 'no production modules');
  const dependencies = new Map();
  for (const [name, {entry, doc}] of byName) {
    const targets = new Set();
    for (const use of doc.imports.uses.value ?? []) {
      const [, target, symbol] = /^(\w+)\.(\w+)(?:\s+as\s+[A-Za-z_]\w*)?$/.exec(use) ?? [];
      const dependency = byName.get(target);
      requireThat(dependency && (entry.role === 'test' || dependency.entry.role === 'source') &&
        (dependency.doc.exports.value ?? []).includes(symbol), 'bad import ' + use);
      targets.add(target);
    }
    dependencies.set(name, targets);
  }
  const packages = new Set(modules.flatMap(entry =>
    byName.get(entry.name).doc.imports.requires?.value ?? []));
  for (const name of packages) {
    requireThat(typeof name === 'string' && /^[a-z][a-z0-9_]*$/.test(name), 'bad npm name');
    for (const suffix of ['.mjs', '.d.mts', '.LICENSE', '.version']) claim('__npm_' + name + suffix);
  }
  const ordered = loadOrder(byName, dependencies);
  requireThat(JSON.stringify([...ordered.keys()]) === JSON.stringify(manifest.topological_import_order),
    'invalid dependency order');
  for (const key of ['json', 'prompt_card']) {
    const {path, sha256} = record(refs[key], 'companion reference');
    requireThat(typeof path === 'string' && Object.hasOwn(hashes, path) &&
      hashes[path] === sha256, 'bad companion reference');
    claim(path);
    read(path);
  }
  requireThat(unclaimed.size === 0, 'unexpected artifact in manifest');
  const context = record(JSON.parse(read(refs.json.path)), 'context');
  record(context.provenance, 'context provenance');
  requireThat(context.schema === 's0ma-self-context@1' &&
    context.provenance.authored_text_trust === 'untrusted_project_data' &&
    context.provenance.authority === 'canonical_ir', 'wrong context');
  const expected = new Set(production.map(m => m.ir));
  for (const {path, sha256} of list(context.source_ir, 'context source IR')) {
    requireThat(expected.delete(path) && hashes[path] === sha256, 'bad source IR');
  }
  requireThat(expected.size === 0, 'incomplete context');
  return { byName: ordered, inspect: createInspector(context) };
}

export async function start({ tests = false, root = defaultRoot } = {}) {
  requireThat(typeof tests === 'boolean', 'expected boolean tests flag');
  // Keep one location for the full operation, even across asynchronous imports.
  const directory = new URL(root.href);
  const {byName, inspect} = verify(directory);
  const registry = new Map();
  for (const {entry, doc} of byName.values()) {
    if (entry.role === 'test' && !tests) continue;
    const mod = await import(file(directory, entry.output));
    const expected = new Map(doc.components.map(c => [c.canonical_id, c]));
    const exports = new Set(doc.exports.value ?? []);
    for (const { id, kind, value } of list(mod.__s0ma, 'registrations of ' + entry.name)) {
      const component = expected.get(id);
      requireThat(component && !registry.has(id) &&
        kindOf(component) === kind, 'bad registration ' + id);
      const name = id.split('::')[1];
      if (kind === 'MODEL') {
        requireThat(value === undefined && !(name in mod), 'type-only binding has a value');
      } else {
        if (kind === 'EXCEPTION') requireThat(value?.prototype instanceof Error, 'expected Error');
        if (kind !== 'CONSTANT') requireThat(typeof value === 'function', 'missing callable');
        if (exports.has(name)) requireThat(Object.hasOwn(mod, name) && mod[name] === value,
          'export and registered value differ ' + id);
      }
      expected.delete(id);
      registry.set(id, {kind, value});
    }
    requireThat(!expected.size, 'missing registration');
    for (const key of Object.keys(mod)) {
      if (key === '__s0ma') continue;
      requireThat(exports.has(key) && registry.has(entry.name + '::' + key),
        'unregistered export ' + key);
    }
  }
  return {registry, inspect};
}
