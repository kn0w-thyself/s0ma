// Scan a CommonJS script without evaluating it. Anything that could load a
// module we cannot name statically is refused, never silently skipped.
import { parse } from 'acorn';
import { init, parse as lex } from 'cjs-module-lexer';

await init();

const EQUALITY = new Set(['==', '!=', '===', '!==']);
// Properties that reach a loader whatever object they are read from.
const LOADERS = new Set(['createRequire', 'mainModule', '_load']);
// Properties of the real module object that lead to another loader.
const ESCAPES = new Set(['parent', 'children', 'constructor', '__proto__', 'load', '_compile']);

function text(node) {
  if (node?.type === 'Literal' && typeof node.value === 'string') return node.value;
  if (node?.type === 'TemplateLiteral' && !node.expressions.length) return node.quasis[0].value.cooked;
}
// Static name of a member or property key, or undefined when computed.
function keyName(key, computed) {
  if (computed || key.type === 'Literal') return text(key);
  return key.type === 'PrivateIdentifier' ? '#' + key.name : key.name;
}
function children(node) {
  if (node.type === 'MetaProperty') return [];
  const found = [];
  for (const [key, value] of Object.entries(node)) {
    // Names of properties and labels are not variable references.
    if (key === 'label' || (!node.computed && (key === 'key' || key === 'property'))) continue;
    for (const child of Array.isArray(value) ? value : [value]) {
      if (typeof child?.type === 'string') found.push(child);
    }
  }
  return found;
}
function bindsModule(node) {
  switch (node?.type) {
    case 'Identifier': return node.name === 'module';
    case 'AssignmentPattern': return bindsModule(node.left);
    case 'RestElement': return bindsModule(node.argument);
    case 'ArrayPattern': return node.elements.some(bindsModule);
    case 'ObjectPattern': return node.properties.some(p => bindsModule(p.value ?? p));
  }
  return false;
}
function declaresModule(node) {
  return node?.type === 'VariableDeclaration' && node.kind !== 'var' &&
    node.declarations.some(d => bindsModule(d.id));
}

export function scanCommonJS(source, path) {
  const tree = parse(source, {
    ecmaVersion: 'latest', sourceType: 'script',
    allowHashBang: true, allowReturnOutsideFunction: true,
  });
  const parents = new Map();
  const requires = new Set();
  const dynamic = new Set();
  const mandatory = new Set();

  function fail(reason, node) {
    throw Error(reason + ' in ' + path + ':' + source.slice(0, node.start).split('\n').length);
  }
  // True when the value is only tested, so no reference to it can escape.
  function inert(node) {
    for (let p = parents.get(node); p; node = p, p = parents.get(p)) {
      if (p.type === 'UnaryExpression' || p.type === 'ExpressionStatement' || p.test === node) return true;
      if (p.type === 'BinaryExpression') return EQUALITY.has(p.operator);
      if (p.type === 'LogicalExpression' && p.operator === '&&' && p.left === node) return true;
      if (!['LogicalExpression', 'ConditionalExpression', 'ChainExpression'].includes(p.type)) return false;
    }
    return false;
  }
  // Parameters and block bindings hide the real module, which cannot flow
  // into them because every bare use of it is refused.
  function shadowed(node) {
    for (let p = parents.get(node); p; p = parents.get(p)) {
      if (p.params?.some(bindsModule) || declaresModule(p.init) || declaresModule(p.left)) return true;
      if (p.type === 'BlockStatement' && p.body.some(declaresModule)) return true;
    }
    return false;
  }
  function inFunction(node) {
    for (let p = parents.get(node); p; p = parents.get(p)) {
      if (p.type === 'FunctionExpression' || p.type === 'FunctionDeclaration') return true;
    }
    return false;
  }
  // Record callee('literal'); refuse every other use of a loader.
  function load(callee) {
    const call = parents.get(callee);
    if (call.type !== 'CallExpression' || call.callee !== callee) fail('escaped or redefined require', callee);
    if (call.optional || callee.optional) fail('optional require', call);
    const name = call.arguments.length === 1 ? text(call.arguments[0]) : undefined;
    if (name === undefined) fail('computed or nonstandard require', call);
    requires.add(name);
    // The catch must enclose the call, not a function definition whose
    // body could run long after leaving the try block.
    for (let child = call, scope = parents.get(call); scope;
         child = scope, scope = parents.get(scope)) {
      if (scope.type === 'TryStatement' && scope.handler && scope.block === child) return;
      if (scope.type.endsWith('FunctionExpression') || scope.type === 'FunctionDeclaration') break;
    }
    mandatory.add(name);
  }
  function checkIdentifier(node) {
    const parent = parents.get(node);
    const member = parent.type === 'MemberExpression' && parent.object === node;
    const name = member ? keyName(parent.property, parent.computed) : undefined;
    if (node.name === 'arguments' && !inFunction(node)) fail('module wrapper arguments', node);
    if (node.name === 'require' && !inert(node)) {
      if (!member) load(node);
      else if (name !== 'main' && name !== 'resolve') fail('unsupported require property', node);
      else if (!inert(parent)) name === 'resolve' ? load(parent) : fail('escaped require.main', node);
    }
    if (node.name === 'module' && !inert(node) && !shadowed(node)) {
      if (member) {
        if (name === undefined) fail('computed module property', node);
        if (name === 'require' && !inert(parent)) load(parent);
        if (ESCAPES.has(name) && !inert(parent)) fail('escaped module.' + name, node);
      } else if (parent.id !== node && !(parent.type === 'AssignmentExpression' && parent.left === node)) {
        fail('escaped module', node);
      }
    }
  }

  const pending = [tree];
  while (pending.length) {
    const node = pending.pop();
    if (node.type === 'Identifier') checkIdentifier(node);
    if (node.type === 'ImportExpression') {
      const name = text(node.source);
      if (name === undefined) fail('computed import', node);
      dynamic.add(name);
    }
    if (node.type === 'MemberExpression' && LOADERS.has(keyName(node.property, node.computed)))
      fail('nonstandard loader', node);
    if (node.type === 'ObjectPattern' && node.properties.some(p => p.key && LOADERS.has(keyName(p.key, p.computed))))
      fail('nonstandard loader', node);
    if (node.type === 'CallExpression' || node.type === 'NewExpression') {
      const callee = node.callee.type === 'SequenceExpression' ? node.callee.expressions.at(-1) : node.callee;
      // Generated code is fine only when it is literal and names no loader.
      if (callee.type === 'Identifier' && ['eval', 'Function'].includes(callee.name) &&
          node.arguments.some(a => /import|require|module|arguments/i.test(text(a) ?? 'require')))
        fail('opaque generated code', node);
    }
    for (const child of children(node).reverse()) {
      parents.set(child, node);
      pending.push(child);
    }
  }
  const { exports: names, reexports } = lex(source, path);
  return { requires: [...requires], mandatory, dynamic: [...dynamic], names: [...new Set(names)], reexports: [...new Set(reexports)] };
}
