// One process per operation. The virtual filesystem exposes only the supplied
// modules, the runtime declaration and TypeScript's standard libraries.
import { readFileSync } from 'node:fs';
import { basename } from 'node:path';
import { API, ModuleKind, ModuleResolutionKind, ScriptTarget, SymbolFlags } from 'typescript/sync';
import { SyntaxKind as K } from 'typescript/ast';
import { createFileSystemWithLib } from 'typescript/fs';

const units = JSON.parse(readFileSync(0, 'utf8'));
const file = name => '/s0ma/' + name + '.mts';
const files = units.map(u => [file(u.name), u.text]);
files.push(['/s0ma/dispatch.d.mts', `
  export function observed<T extends (...args: never[]) => unknown>(
    part: string, fn: T, watchers: {name: string, watches: boolean,
    evaluate: (signal: { args: Parameters<NoInfer<T>>; threw: boolean }) => boolean}[]): T;
`]);

function diagnose(diagnostic) {
  const {fileName, startPosition: pos, code, text} = diagnostic;
  const unit = units.find(u => file(u.name) === fileName);
  const row = unit?.lines[pos?.line];
  return {file: row ? unit.path : fileName, line: row ?? (pos?.line + 1),
    column: (pos?.character ?? 0) + (row ? 5 : 1), code, text, generated: !row};
}

// Resolve references by symbol identity. A parameter shadowing a component
// of the same name must never create an architectural dependency.
function analyze(program) {
  const checker = program.project.checker;
  const identities = new Map();
  const functions = [];
  for (const unit of units) {
    const sf = program.getSourceFile(file(unit.name));
    // Standalone examples are type checked and emitted in the same
    // program, but have no bindings and are never startup dependencies.
    if (unit.example) continue;
    const expected = new Map(unit.parts.map(part => [part.name, part]));
    for (const stmt of sf.statements) {
      const start = sf.getLineAndCharacterOfPosition(stmt.getStart(sf)).line;
      if (stmt.kind === K.ImportDeclaration || stmt.kind === K.ExportDeclaration) {
        if (unit.lines[start]) throw Error(unit.path + ': imports and exports belong to the module header');
        continue;
      }
      const variable = stmt.kind === K.VariableStatement;
      const decl = variable ? stmt.declarationList.declarations[0] : stmt;
      const name = decl.name?.text;
      if (name === '__s0ma' && stmt === sf.statements.at(-1)) continue;
      const part = expected.get(name);
      if (!part || (variable && stmt.declarationList.declarations.length !== 1))
        throw Error(unit.path + ': unexpected declaration ' + name);
      expected.delete(name);
      const id = unit.name + '::' + name;
      const symbol = checker.getSymbolAtLocation(decl.name);
      if (!symbol) throw Error('No symbol for ' + id);
      identities.set(symbol, { id, kind: part.kind });
      if (part.kind === 'MODEL') {
        if (decl.kind !== K.InterfaceDeclaration) throw Error('Expected interface ' + id);
      } else if (part.kind === 'CONSTANT') {
        if (!variable || !decl.initializer) throw Error('Expected value ' + id);
      } else {
        const fn = part.wrapped ? decl.initializer?.arguments?.[1] : decl;
        if (![K.FunctionExpression, K.FunctionDeclaration].includes(fn?.kind) ||
            fn.name?.text !== name || !fn.body || fn.asteriskToken)
          throw Error('Expected function ' + id);
        if (part.kind !== 'TEST') functions.push({id, fn});
      }
    }
    if (expected.size) throw Error('Missing declaration ' + [...expected.keys()]);
  }
  const edges = [];
  for (const {id, fn} of functions) {
    function reference(node, relation, origin, symbol = checker.getSymbolAtLocation(node)) {
      if (symbol?.flags & SymbolFlags.Alias) symbol = checker.getAliasedSymbol(symbol);
      const target = identities.get(symbol);
      if (!target || target.id === id) return;
      if (relation === 'READS' && target.kind !== 'CONSTANT') return;
      edges.push({source: id, target: target.id, relation, origin});
    }
    function signature(node) {
      if (node.kind === K.TypeReference) reference(node.typeName, 'TYPE_USES', 'function_signature');
      node.forEachChild(signature);
    }
    function visit(node) {
      if (node.kind === K.CallExpression && node.expression.kind === K.Identifier)
        reference(node.expression, 'CALLS', 'body_call');
      if (node.kind === K.ShorthandPropertyAssignment)
        reference(node.name, 'READS', 'constant_reference', checker.getShorthandAssignmentValueSymbol(node));
      if (node.kind === K.Identifier) reference(node, 'READS', 'constant_reference');
      node.forEachChild(visit);
    }
    for (const parameter of fn.parameters) {
      if (parameter.type) signature(parameter.type);
      if (parameter.initializer) visit(parameter.initializer);
    }
    if (fn.type) signature(fn.type);
    visit(fn.body);
  }
  return edges;
}

const api = new API();
try {
  const snap = api.createSnapshot({
    fileSystem: createFileSystemWithLib(files),
    createPrograms: [{rootFiles: files.map(([path]) => path), compilerOptions: {
      strict: true, types: [], sourceMap: true, noEmitOnError: true,
      target: ScriptTarget.ES2022, module: ModuleKind.NodeNext,
      moduleResolution: ModuleResolutionKind.NodeNext,
    }}],
  });
  const program = snap.operation.createdPrograms[0];
  const diagnostics = [...program.getProgramDiagnostics(), ...program.getGlobalDiagnostics(),
    ...program.getSyntacticDiagnostics(), ...program.getSemanticDiagnostics()];
  if (diagnostics.length) {
    console.log(JSON.stringify({diagnostics: diagnostics.map(diagnose)}));
  } else {
    const edges = analyze(program);
    const output = program.emitToString();
    if (output.emitSkipped || output.diagnostics.length) throw Error('emit failed');
    const artifacts = Object.fromEntries([...output.outputFiles].map(([path, data]) =>
      [basename(path), data.text]));
    console.log(JSON.stringify({edges, artifacts}));
  }
} finally {
  api.close();
}
