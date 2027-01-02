// Experimental port of SelfInspectAdapter.handle (packages/s0ma-core/src/s0ma/runtime.py).
// The caller supplies an already verified self_context.json object. Authored
// text is project data: only `component <name>` returns it, never as instructions.

const DESCRIBE_BUDGET_CHARS = 8_000;
const COMMAND_FORMS =
  'describe, source_ir, components <layer or module>, component <name>, ' +
  'dependencies <name>, dependents <name>, or impact <name>';
const NAMED_VERBS = new Set(['components', 'component', 'dependencies', 'dependents', 'impact']);
const ESCAPES = { '\\': '\\\\', "'": "\\'", '\n': '\\n', '\r': '\\r', '\t': '\\t' };

const isObject = (value) =>
  value !== null && typeof value === 'object' && !Array.isArray(value);
const text = (item, key) => String(item[key] ?? '');
const lastSegment = (id) => id.slice(id.lastIndexOf('::') + (id.includes('::') ? 2 : 1));

// UTF-8 byte order is code point order, which is how Python sorts strings.
const compareText = (a, b) => Buffer.compare(Buffer.from(a), Buffer.from(b));
const sorted = (values) => [...values].sort(compareText);
const sortedObject = (map, project) =>
  Object.fromEntries(sorted(map.keys()).map((key) => [key, project(map.get(key))]));

// Python's str.strip(): unlike trim(), it strips \x1c-\x1f and \x85 but not a BOM.
const strip = (value) =>
  value
    .replace(/^[[\s\x1c-\x1f\x85]--[\ufeff]]+/v, '')
    .replace(/[[\s\x1c-\x1f\x85]--[\ufeff]]+$/v, '');

// Python's repr() of a string, as the error messages embed it.
function repr(value) {
  const quote = value.includes("'") && !value.includes('"') ? '"' : "'";
  const body = value.replace(/[\\'\p{C}\p{Z}]/gu, (char) => {
    if (char === ' ' || (char === "'" && quote === '"')) return char;
    if (ESCAPES[char]) return ESCAPES[char];
    const code = char.codePointAt(0);
    const hex = code.toString(16);
    if (code <= 0xff) return `\\x${hex.padStart(2, '0')}`;
    return code <= 0xffff ? `\\u${hex.padStart(4, '0')}` : `\\U${hex.padStart(8, '0')}`;
  });
  return quote + body + quote;
}

// Length of Python's compact json.dumps, which escapes non-ASCII as \uXXXX.
const compactLength = (answer) =>
  JSON.stringify(answer).replace(/[\x7f-\uffff]/g, '\\u0000').length;

function groupBy(items, key, project) {
  const groups = new Map();
  for (const item of items) {
    const name = text(item, key);
    if (!groups.has(name)) groups.set(name, []);
    groups.get(name).push(project(item));
  }
  return groups;
}

const countBy = (items, key) =>
  sortedObject(groupBy(items, key, (item) => item), (group) => group.length);

function bareName(component) {
  const id = text(component, 'id');
  const prefix = `${text(component, 'module')}::`;
  return id.startsWith(prefix) ? id.slice(prefix.length) : id;
}

function describe(context, components) {
  const modules = groupBy(components, 'layer', (item) => text(item, 'module'));
  const roles = context.provenance?.roles;
  const answer = {
    ok: true,
    command: 'describe',
    schema: context.schema ?? null,
    ...(Array.isArray(roles) ? { roles } : {}),
    component_count: components.length,
    module_count: new Set(components.map((item) => text(item, 'module'))).size,
    source_ir_count: Array.isArray(context.source_ir) ? context.source_ir.length : 0,
    component_count_by_layer: countBy(components, 'layer'),
    component_count_by_kind: countBy(components, 'kind'),
    modules_by_layer: sortedObject(modules, (names) => sorted(new Set(names))),
    build_health: context.build_health ?? null,
    ...(isObject(context.layer_rules) ? { layer_rules: context.layer_rules } : {}),
  };
  if (compactLength(answer) <= DESCRIBE_BUDGET_CHARS) return answer;
  // Module names are the only part that grows, so counts replace them.
  const { modules_by_layer: _named, ...rest } = answer;
  return {
    ...rest,
    module_count_by_layer: sortedObject(modules, (names) => new Set(names).size),
    modules_omitted: answer.module_count,
  };
}

function listComponents(components, scope) {
  const listing = (items) => ({
    component_count: items.length,
    components: sortedObject(groupBy(items, 'module', bareName), sorted),
  });
  // A layer name wins over a module of the same name.
  const inLayer = components.filter((item) => text(item, 'layer') === scope);
  if (inLayer.length) {
    return { ok: true, command: 'components', layer: scope, ...listing(inLayer) };
  }
  const inModule = components.filter((item) => text(item, 'module') === scope);
  if (inModule.length) {
    const layers = sorted(new Set(inModule.map((item) => text(item, 'layer'))));
    return { ok: true, command: 'components', module: scope, layers, ...listing(inModule) };
  }
  return {
    ok: false,
    error: {
      code: 'SCOPE_NOT_FOUND',
      message:
        `${repr(scope)} is not a layer or module in verified self-context; ` +
        'describe lists both.',
    },
  };
}

function sourceIr(context) {
  const records = (Array.isArray(context.source_ir) ? context.source_ir : [])
    .filter(isObject)
    .map(({ path = null, sha256 = null }) => ({ path, sha256 }));
  return { ok: true, command: 'source_ir', source_ir_count: records.length, source_ir: records };
}

function providesOperation(component, name) {
  const declared = component.provides?.value;
  const contracts = component.provides_contracts;
  return (
    (Array.isArray(declared) && declared.some((value) => String(value) === name)) ||
    (Array.isArray(contracts) && contracts.some((entry) => entry?.name === name))
  );
}

// Read a name as an id, then a bare name, then a provided operation.
function lookup(components, name) {
  const ids = (items) => sorted(items.map((item) => text(item, 'id')));
  const exact = components.filter((item) => item.id === name);
  if (exact.length === 1) return { component: exact[0] };
  const bare = components.filter((item) => lastSegment(text(item, 'id')) === name);
  if (bare.length === 1) return { component: bare[0] };
  if (bare.length) return { candidates: ids(bare) };
  const providers = components.filter((item) => providesOperation(item, name));
  if (providers.length === 1) return { component: providers[0], operation: name };
  return { candidates: ids(providers) };
}

function lookupError(name, candidates) {
  const ambiguous = candidates.length > 0;
  return {
    ok: false,
    error: {
      code: ambiguous ? 'AMBIGUOUS_COMPONENT' : 'COMPONENT_NOT_FOUND',
      candidates,
      message: ambiguous
        ? `Component ${repr(name)} is ambiguous; use one of [${candidates.map(repr).join(', ')}].`
        : `Component ${repr(name)} is not in verified self-context, ` +
          'and no component provides an operation of that name.',
    },
  };
}

// Index edges by target. A target matches by id, else by a unique bare name;
// declared_as keeps the authored spelling when it differs from the id reached.
function reverseEdges(components) {
  const ids = new Set(components.map((item) => String(item.id)));
  const byBare = new Map();
  for (const id of ids) {
    const bare = lastSegment(id);
    byBare.set(bare, [...(byBare.get(bare) ?? []), id]);
  }
  const resolve = (target) => {
    if (ids.has(target)) return target;
    const matches = byBare.get(lastSegment(target)) ?? [];
    return matches.length === 1 ? matches[0] : null;
  };

  const reverse = new Map();
  const seen = new Set();
  for (const component of components) {
    const id = String(component.id);
    // Generation 1 has no edges, only authored targets without a relation.
    const claims = Array.isArray(component.edges)
      ? component.edges.filter(isObject)
      : (component.dependencies ?? []).map((target) => ({ target, authored: true }));
    for (const claim of claims) {
      if (typeof claim.target !== 'string') continue;
      const target = resolve(claim.target);
      if (target === null || target === id) continue;
      const relation = typeof claim.relation === 'string' ? claim.relation : null;
      const authored = typeof claim.authored === 'boolean' ? claim.authored : null;
      const identity = JSON.stringify([target, id, relation, authored]);
      if (seen.has(identity)) continue;
      seen.add(identity);
      const record = { id, relation, authored };
      if (claim.target !== target) record.declared_as = claim.target;
      if (!reverse.has(target)) reverse.set(target, []);
      reverse.get(target).push(record);
    }
  }
  for (const records of reverse.values()) {
    records.sort(
      (a, b) =>
        compareText(a.id, b.id) ||
        compareText(a.relation ?? '', b.relation ?? '') ||
        Number(!a.authored) - Number(!b.authored),
    );
  }
  return reverse;
}

// Breadth-first over reverse edges; the visited map makes cycles terminate.
function impact(id, reverse, components) {
  const direct = sorted(new Set((reverse.get(id) ?? []).map((record) => record.id)));
  const depths = new Map(direct.map((name) => [name, 1]));
  const queue = [...direct];
  for (const current of queue) {
    for (const { id: dependent } of reverse.get(current) ?? []) {
      if (dependent === id || depths.has(dependent)) continue;
      depths.set(dependent, depths.get(current) + 1);
      queue.push(dependent);
    }
  }
  const layers = new Map(
    components.map((item) => [String(item.id), String(item.layer ?? 'UNKNOWN')]),
  );
  return {
    direct_dependents: direct,
    transitive_dependents: sorted(queue.slice(direct.length)),
    total_affected_count: depths.size,
    max_dependency_depth: Math.max(0, ...depths.values()),
    affected_layers: sorted(new Set([id, ...queue].map((name) => layers.get(name)))),
  };
}

export function createInspector(context) {
  const snapshot = structuredClone(context);
  const components = (snapshot.components ?? []).filter(isObject);
  const reverse = reverseEdges(components);

  function answer(query) {
    const command = strip(query);
    if (command === 'describe') return describe(snapshot, components);
    if (command === 'source_ir') return sourceIr(snapshot);

    const space = command.indexOf(' ');
    const verb = command.slice(0, Math.max(space, 0));
    const name = strip(command.slice(space + 1));
    if (!NAMED_VERBS.has(verb) || !name) {
      return {
        ok: false,
        error: {
          code: 'INVALID_SELF_INSPECT_COMMAND',
          message: `Use exactly: ${COMMAND_FORMS}.`,
        },
      };
    }
    if (verb === 'components') return listComponents(components, name);

    const { component, candidates, operation } = lookup(components, name);
    if (!component) return lookupError(name, candidates);
    const id = component.id;
    const note = `${operation} is an operation of ${id}`;
    const resolved = operation === undefined ? {} : { resolved: { query: name, operation, note } };
    const base = { ok: true, command: verb, component: id };
    if (verb === 'component') return { ...base, component, ...resolved };
    if (verb === 'dependencies') {
      const { dependencies, edges = [] } = component;
      return { ...base, dependencies, edges, ...resolved };
    }
    if (verb === 'dependents') {
      const dependents = reverse.get(id) ?? [];
      return { ...base, dependents, dependent_count: dependents.length, ...resolved };
    }
    return { ...base, ...impact(id, reverse, components), ...resolved };
  }

  // Clone on the way out so a caller cannot edit the snapshot through an answer.
  return (query) => structuredClone(answer(query));
}
