// Compares emitted .d.mts declarations; unknown forms are reported, never skipped.
import { API } from 'typescript/sync';
import { createFileSystemWithLib } from 'typescript/fs';
import { SyntaxKind } from 'typescript/ast';

const ROOT = '/shape/';
const REGISTRY = '__s0ma';
const TRIVIA = /^(?:\s|\/\*[\s\S]*?\*\/|\/\/[^\r\n\u2028\u2029]*)+/;
const KINDS = new Map([[SyntaxKind.InterfaceDeclaration, 'interface'],
  [SyntaxKind.FunctionDeclaration, 'function'], [SyntaxKind.VariableStatement, 'const']]);

class Unsupported extends Error {}

function isRegistryType(type) {
  if (type?.kind !== SyntaxKind.ArrayType) return false;
  let item = type.elementType;
  if (item.kind === SyntaxKind.ParenthesizedType) item = item.type;
  const members = item.kind === SyntaxKind.UnionType ? [...item.types] : [item];
  return members.every(member => member.kind === SyntaxKind.TypeLiteral);
}

function inspect(sf, side) {
  const fail = why => { throw new Unsupported(`${side}: ${why}`); };
  const declarations = new Map(), exported = new Set(), typeOnly = new Set();
  let listed = false, registry = false;
  if (/^\s*\/\/\/\s*<reference\b/m.test(sf.text)) fail('unsupported reference directive');
  for (const node of sf.statements) {
    if (node.kind === SyntaxKind.ImportDeclaration) continue;
    if (node.kind === SyntaxKind.ExportDeclaration) {
      if (node.moduleSpecifier || node.isTypeOnly || node.exportClause?.kind !== SyntaxKind.NamedExports)
        fail('unsupported export form; use a local export { type Model, fn } list');
      listed = true;
      for (const item of node.exportClause.elements) {
        if (item.propertyName) fail(`renamed export ${item.name.text} is not supported`);
        exported.add(item.name.text);
        if (item.isTypeOnly) typeOnly.add(item.name.text);
      }
      continue;
    }
    const kind = KINDS.get(node.kind);
    if (!kind) fail(`unsupported statement ${SyntaxKind[node.kind] ?? node.kind}`);
    const modifiers = [...node.modifiers ?? []];
    const has = wanted => modifiers.some(modifier => modifier.kind === wanted);
    const isExport = has(SyntaxKind.ExportKeyword), isDeclare = has(SyntaxKind.DeclareKeyword);
    const text = sf.text.slice(modifiers.at(-1)?.end ?? node.pos, node.end).replace(TRIVIA, '');
    const targets = kind === 'const' ? [...node.declarationList.declarations] : [node];
    if (modifiers.length !== isExport + isDeclare || isDeclare !== (kind !== 'interface')
      || !text.startsWith(kind + ' ') || targets.length !== 1
      || targets[0].name?.kind !== SyntaxKind.Identifier) fail(`unsupported ${kind} form: ${text}`);
    const name = targets[0].name.text;
    if (name === REGISTRY) {
      if (side !== 'generated' || registry || !isExport || kind !== 'const'
        || !isRegistryType(targets[0].type)) fail(`unexpected ${REGISTRY} declaration: ${text}`);
      registry = true;
      continue;
    }
    const previous = declarations.get(name);
    if (previous && (kind !== 'function' || previous.kind !== kind)) fail(`duplicate declaration ${name}`);
    // Overload order is significant, so overloads stay joined in source order.
    declarations.set(name, {kind, text: previous ? previous.text + '\n' + text : text});
    if (isExport) exported.add(name);
  }
  if (side === 'generated' && !registry) fail(`missing ${REGISTRY} declaration`);
  // Without an export list, TypeScript implicitly exports every ambient declaration.
  if (!listed) for (const name of declarations.keys()) exported.add(name);
  for (const name of exported) {
    if (!declarations.has(name)) fail(`export ${name} has no local declaration`);
    if (typeOnly.has(name) && declarations.get(name).kind !== 'interface')
      fail(`${name} is a value but is exported as type only`);
  }
  return {declarations, exported};
}

export function compareDeclarations(original, generated) {
  const inputs = Object.entries({original, generated});
  for (const [side, text] of inputs) if (typeof text !== 'string') return `${side}: expected declaration text`;
  const api = new API();
  try {
    const files = inputs.map(([side, text]) => [`${ROOT}${side}.d.mts`, text]);
    const snap = api.createSnapshot({
      fileSystem: createFileSystemWithLib([...files, [ROOT + 'package.json', '{"type":"module"}']]),
      createPrograms: [{rootFiles: files.map(([path]) => path),
        compilerOptions: {strict: true, types: [], noLib: true, noResolve: true}}],
    });
    const [program] = snap.operation.createdPrograms;
    const [broken] = program.getSyntacticDiagnostics();
    if (broken) return `${broken.fileName ?? 'declarations'}: syntax error TS${broken.code}`;
    const [before, after] = inputs.map(([side, text], index) => {
      const sf = program.getSourceFile(files[index][0]);
      if (sf?.text !== text) throw new Unsupported(`${side}: source text cannot be preserved exactly`);
      return inspect(sf, side);
    });
    for (const name of new Set([...before.declarations.keys(), ...after.declarations.keys()])) {
      const old = before.declarations.get(name)?.text, now = after.declarations.get(name)?.text;
      if (old !== now) return `${name} differs\noriginal: ${old ?? '(missing)'}\ngenerated: ${now ?? '(missing)'}`;
      if (before.exported.has(name) !== after.exported.has(name))
        return `${name} is exported only by ${before.exported.has(name) ? 'original' : 'generated'}`;
    }
    return null;
  } catch (error) {
    if (error instanceof Unsupported) return error.message;
    throw error;
  } finally {
    api.close();
  }
}
