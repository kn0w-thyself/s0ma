// Offline experiment for a trusted build. Hashes detect drift, not authorship.
// No application code runs while verifying the records or opening inspection.
import { createHash } from 'node:crypto';
import { readFileSync, lstatSync } from 'node:fs';
import { createInspector } from './inspect.mjs';

const root = new URL('.', import.meta.url);
const requireThat = (condition, message) => { if (!condition) throw Error(message); };
const file = name => {
  requireThat(/^[a-zA-Z_][\w.-]*$/.test(name), 'unsafe artifact path');
  const url = new URL(name, root);
  requireThat(lstatSync(url).isFile(), 'expected regular file ' + name);
  return url;
};
const hash = bytes => 'sha256:' + createHash('sha256').update(bytes).digest('hex');

export function verify() {
  const manifest = JSON.parse(readFileSync(file('build.s0ma.json'), 'utf8'));
  requireThat(manifest.schema === 's0ma-build-manifest@2-experiment' &&
    manifest.language === 'typescript' && manifest.runtime === 'node', 'wrong target');
  const { hashes, modules, self_context: refs } = manifest;
  const read = path => {
    const bytes = readFileSync(file(path));
    requireThat(hash(bytes) === hashes[path], 'artifact drift ' + path);
    return bytes.toString('utf8');
  };
  for (const path of Object.keys(hashes)) read(path);
  for (const path of ['dispatch.mjs', 'inspect.mjs', 'host.mjs']) read(path);
  const byName = new Map();
  for (const entry of modules) {
    const { name, role, ir, output } = entry;
    requireThat(/^[A-Za-z_]\w*$/.test(name) && !byName.has(name), 'bad module');
    requireThat(role === 'source' || role === 'test', 'bad module role');
    requireThat(ir === name + '.s0ma.json' && output === name + '.mjs' &&
      entry.output_hash === hashes[output] && typeof hashes[output] === 'string', 'bad output');
    const doc = JSON.parse(read(ir));
    requireThat(doc.module.name === name && doc.schema_version === '3.0.0', 'wrong IR');
    byName.set(name, {entry, doc});
  }
  const production = modules.filter(m => m.role === 'source');
  requireThat(production.length > 0, 'no production modules');
  for (const {entry, doc} of byName.values()) {
    for (const use of doc.imports.uses.value ?? []) {
      const dependency = byName.get(use.split('.')[0]);
      requireThat(dependency && (entry.role === 'test' || dependency.entry.role === 'source'),
        'bad import ' + use);
    }
  }
  for (const key of ['json', 'prompt_card']) {
    const {path, sha256} = refs[key];
    requireThat(hashes[path] === sha256, 'bad companion reference');
    read(path);
  }
  const context = JSON.parse(read(refs.json.path));
  requireThat(context.schema === 's0ma-self-context@1' &&
    context.provenance.authored_text_trust === 'untrusted_project_data' &&
    context.provenance.authority === 'canonical_ir', 'wrong context');
  const expected = new Set(production.map(m => m.ir));
  for (const {path, sha256} of context.source_ir) {
    requireThat(expected.delete(path) && hashes[path] === sha256, 'bad source IR');
  }
  requireThat(expected.size === 0, 'incomplete context');
  return { byName, inspect: createInspector(context) };
}

export async function start({ tests = false } = {}) {
  const {byName, inspect} = verify();
  const registry = new Map();
  for (const {entry, doc} of byName.values()) {
    if (entry.role === 'test' && !tests) continue;
    const mod = await import(file(entry.output));
    const expected = new Map(doc.components.map(c => [c.canonical_id, c]));
    const exports = new Set(doc.exports.value ?? []);
    for (const { id, kind, value } of mod.__s0ma) {
      const component = expected.get(id);
      requireThat(component && !registry.has(id) &&
        (component.kind ?? component.declaration_type.toUpperCase()) === kind, 'bad registration ' + id);
      const name = id.split('::')[1];
      if (kind === 'MODEL') {
        requireThat(value === undefined && !(name in mod), 'type-only binding has a value');
      } else {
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
