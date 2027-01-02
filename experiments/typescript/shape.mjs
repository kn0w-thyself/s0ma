// Compares emitted .d.mts declarations; unknown forms are reported, never skipped.
import { API } from 'typescript/sync';
import { createFileSystemWithLib } from 'typescript/fs';
import { SyntaxKind } from 'typescript/ast';

const ROOT = '/shape/';
const REGISTRY = '__s0ma';
const TRIVIA = /^(?:\s|\/\*[\s\S]*?\*\/|\/\/[^\r\n\u2028\u2029]*)+/;
const KINDS = new Map([[SyntaxKind.InterfaceDeclaration, 'interface'],
  [SyntaxKind.TypeAliasDeclaration, 'type'], [SyntaxKind.ClassDeclaration, 'class'],
  [SyntaxKind.FunctionDeclaration, 'function'], [SyntaxKind.VariableStatement, 'const']]);

class Unsupported extends Error {}

function isRegistryType(type) {
  if (type?.kind !== SyntaxKind.ArrayType) return false;
  let item = type.elementType;
  if (item.kind === SyntaxKind.ParenthesizedType) item = item.type;
  const members = item.kind === SyntaxKind.UnionType ? [...item.types] : [item];
  return members.every(member => member.kind === SyntaxKind.TypeLiteral);
}

function inspect(sf, side, {targets: paths, defaultExport, defaultOnly, defaultBindings}) {
  const bindings = [];
  const fail = why => { throw new Unsupported(`${side}: ${why}`); };
  const declarations = new Map(), exported = new Set(), typeOnly = new Set();
  let listed = false, registry = false, sawDefault = false;
  if (/^\s*\/\/\/\s*<reference\b/m.test(sf.text)) fail('unsupported reference directive');
  for (const node of sf.statements) {
    if (node.kind === SyntaxKind.ImportDeclaration) {
      const clause = node.importClause;
      const from = node.moduleSpecifier.text;
      const target = side === 'generated' ? from : paths[from];
      if (!target || !clause) fail('unsupported declaration import ' + from);
      if (clause.name) bindings.push([target,
        side === 'original' ? defaultBindings?.[from] ?? 'default' : 'default', clause.name.text]);
      if (clause.namedBindings?.kind === SyntaxKind.NamespaceImport) {
        bindings.push([target, '*', clause.namedBindings.name.text]);
        continue;
      }
      for (const binding of clause.namedBindings?.elements ?? []) {
        bindings.push([target, binding.propertyName?.text ?? binding.name.text, binding.name.text]);
      }
      continue;
    }
    if (defaultExport && side === 'original' && node.kind === SyntaxKind.ExportAssignment &&
        !node.isExportEquals && node.expression.kind === SyntaxKind.Identifier &&
        !sawDefault && node.expression.text === defaultExport) {
      listed = true; // An export assignment also keeps non-exported props private.
      sawDefault = true;
      continue;
    }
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
    const isDefault = side === 'original' && defaultOnly === true && isExport &&
      kind === 'function' && has(SyntaxKind.DefaultKeyword) && node.name?.text === defaultExport;
    if (isDefault) sawDefault = listed = true;
    const isAbstract = kind === 'class' && has(SyntaxKind.AbstractKeyword);
    const text = sf.text.slice(modifiers.at(-1)?.end ?? node.pos, node.end).replace(TRIVIA, '');
    const targets = kind === 'const' ? [...node.declarationList.declarations] : [node];
    if (modifiers.length !== isExport + isDeclare + isAbstract + isDefault || (!isDefault && isDeclare !== (!['interface', 'type'].includes(kind)))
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
    declarations.set(name, {kind, text: isAbstract ? 'abstract ' + text : previous ? previous.text + '\n' + text : text});
    if (isExport) exported.add(name);
  }
  if (side === 'generated' && !registry) fail(`missing ${REGISTRY} declaration`);
  // Without an export list, TypeScript implicitly exports every ambient declaration.
  if (!listed) for (const name of declarations.keys()) exported.add(name);
  for (const name of exported) {
    if (!declarations.has(name)) fail(`export ${name} has no local declaration`);
    if (typeOnly.has(name) && !['interface', 'type'].includes(declarations.get(name).kind))
      fail(`${name} is a value but is exported as type only`);
  }
  if (defaultExport && (!exported.has(defaultExport) || (side === 'original' && !sawDefault)))
    fail('missing named alias for default export');
  return {declarations, exported, bindings: JSON.stringify(bindings.sort())};
}

function compare(before, after) {
  if (before.bindings !== after.bindings) return 'imports in the public declarations changed';
  for (const name of new Set([...before.declarations.keys(), ...after.declarations.keys()])) {
    const old = before.declarations.get(name)?.text, now = after.declarations.get(name)?.text;
    if (old !== now) return name + ' differs in the generated declaration';
    if (before.exported.has(name) !== after.exported.has(name))
      return name + ' is exported only by ' + (before.exported.has(name) ? 'original' : 'generated');
  }
  return null;
}

// Parse all pairs once. Resolution was checked in both projects before emission.
// Compare imports after mapping original source paths to generated module names.
export function compareDeclarations(pairs) {
  const blockers = [];
  const api = new API();
  try {
    const sides = ['original', 'generated'];
    const files = pairs.flatMap((pair, index) => sides.map(side =>
      [ROOT + index + '-' + side + '.d.mts', pair[side]]));
    const snap = api.createSnapshot({
      fileSystem: createFileSystemWithLib(files),
      createPrograms: [{rootFiles: files.map(([path]) => path),
        compilerOptions: {strict: true, types: [], noLib: true, noResolve: true}}],
    });
    const [program] = snap.operation.createdPrograms;
    for (const diagnostic of program.getSyntacticDiagnostics())
      blockers.push(diagnostic.fileName + ': syntax error TS' + diagnostic.code);
    if (blockers.length) return blockers;
    for (const [index, pair] of pairs.entries()) {
      try {
        const shapes = sides.map((side, offset) => {
          const sf = program.getSourceFile(files[index * 2 + offset][0]);
          if (sf?.text !== pair[side]) throw new Unsupported(side + ': declaration text changed');
          return inspect(sf, side, pair);
        });
        const mismatch = compare(...shapes);
        if (mismatch) blockers.push(pair.path + ': ' + mismatch);
      } catch (error) {
        if (!(error instanceof Unsupported)) throw error;
        blockers.push(pair.path + ': ' + error.message);
      }
    }
    return blockers;
  } finally {
    api.close();
  }
}
