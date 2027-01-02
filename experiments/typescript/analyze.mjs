// One process per operation. The virtual filesystem exposes only the supplied
// modules, the runtime declaration and TypeScript's standard libraries.
import { readFileSync } from 'node:fs';
import { basename } from 'node:path';
import { parse } from 'acorn';
import { API, JsxEmit, ModuleKind, ModuleResolutionKind, ScriptTarget, SymbolFlags } from 'typescript/sync';
import { SyntaxKind as K } from 'typescript/ast';
import { createFileSystemWithLib } from 'typescript/fs';

const units = JSON.parse(readFileSync(0, 'utf8'));
// Preserve the Node ESM filenames used by all generated imports. A virtual
// declaration forwards through the TSX source, so the checker sees the
// original component symbols even in a mixed .mts and .tsx program.
const jsx = new Set(units.filter(u => units[0]?.jsx &&
  u.lockedImports?.s0maJsxRuntime?.from === 'react/jsx-runtime').map(u => u.name));
const file = name => '/s0ma/' + name + (jsx.has(name) ? '.tsx' : '.mts');
const files = units.map(u => [file(u.name), u.text]);
if (jsx.size) {
  for (const name of jsx)
    files.push(['/s0ma/' + name + '.d.mts', 'export * from "./' + name + '.js";']);
}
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

const CALLABLE = new Set(['FUNCTION', 'SERVICE', 'ADAPTER', 'TEST', 'GANGLION']);
const FORBIDDEN = new Map([
  [K.Decorator, 'decorator'],
  [K.ImportEqualsDeclaration, 'import-equals'],
  [K.ImportType, 'import type'],
  [K.ModuleDeclaration, 'namespace or module declaration'],
]);
const LITERALS = new Set([K.JsxText, K.StringLiteral, K.NoSubstitutionTemplateLiteral,
  K.TemplateHead, K.TemplateMiddle, K.TemplateTail, K.RegularExpressionLiteral]);

// The line table counts only \n. TypeScript also breaks lines at U+2028 and
// U+2029, which would let authored code pose as a generated line.
function authored(unit, sf, node) {
  const line = sf.text.slice(0, node.getStart(sf)).split('\n').length - 1;
  return unit.lines[line] != null;
}

const isConst = (sf, list) => sf.text.startsWith('const', list.getStart(sf));

// Scope rules that hold even where TypeScript itself accepts the code.
function enforce(unit, sf, checker, dispatcher, resolve) {
  const reject = reason => { throw Error(unit.path + ': ' + reason); };
  const modules = new Set(units.filter(u => !u.example).map(u => './' + u.name + '.mjs'));
  if (!unit.example) modules.add('./dispatch.mjs');
  for (const name of unit.requires ?? []) modules.add(unit.lockedImports?.[name]?.from ?? './__npm_' + name + '.mjs');
  const literals = [];
  function walk(node) {
    if (jsx.has(unit.name) && node.kind === K.JsxAttributes) {
      let spread = false;
      for (const prop of node.properties) {
        if (prop.kind === K.JsxSpreadAttribute) spread = true;
        else if (spread && prop.name.text === 'key') reject('key after spread needs the classic React factory');
      }
    }
    if (node.kind === K.ImportEqualsDeclaration) {
      const binding = unit.lockedImports?.[node.name.text];
      if (authored(unit, sf, node) || binding?.kind !== 'require' ||
          node.moduleReference?.expression?.text !== binding.from)
        reject('import-equals is not supported');
    } else if (FORBIDDEN.has(node.kind)) reject(FORBIDDEN.get(node.kind) + ' is not supported');
    if (node.kind === K.CallExpression && node.expression.kind === K.ImportKeyword)
      reject('dynamic import is not supported');
    if (node.kind === K.MetaProperty && sf.text.startsWith('import', node.getStart(sf)))
      reject('import.meta is not supported');
    for (const modifier of node.modifiers ?? []) {
      if (modifier.kind === K.DeclareKeyword) reject('ambient declaration is not supported');
      if (modifier.kind === K.ExportKeyword && !unit.example && authored(unit, sf, modifier))
        reject('export modifier is not supported');
    }
    // Only generated lines may register components or touch the registry.
    if (node.kind === K.Identifier &&
        ['require', 'module', 'exports', '__dirname', '__filename'].includes(node.text) &&
        authored(unit, sf, node)) {
      const value = node.parent?.kind === K.ShorthandPropertyAssignment
        ? checker.getShorthandAssignmentValueSymbol(node.parent) : checker.getSymbolAtLocation(node);
      if (value?.declarations?.some(d => d.path.includes('/@types/node/')))
        reject('unavailable CommonJS global ' + node.text + ' in ES module output');
    }
    if (node.kind === K.Identifier && node.text === '__s0ma' && authored(unit, sf, node))
      reject('reserved registration name __s0ma');
    const shorthand = node.kind === K.ShorthandPropertyAssignment;
    const name = shorthand ? node.name : node;
    if (name.kind === K.Identifier && name.text === 'observed' && authored(unit, sf, name)) {
      const symbol = shorthand ? checker.getShorthandAssignmentValueSymbol(node)
        : checker.getSymbolAtLocation(name);
      if (resolve(symbol) === dispatcher) reject('reserved registration function observed');
    }
    if (LITERALS.has(node.kind)) literals.push([node.getStart(sf), node.end]);
    node.forEachChild(walk);
  }
  for (const stmt of sf.statements) {
    if (stmt.kind === K.ImportDeclaration || stmt.kind === K.ExportDeclaration) {
      if (!unit.example && authored(unit, sf, stmt))
        reject('imports and exports belong to the module header');
      if (stmt.moduleSpecifier && !modules.has(stmt.moduleSpecifier.text))
        reject('unsafe module reference ' + stmt.moduleSpecifier.text);
    }
    walk(stmt);
  }
  // Directives live in comments, outside the AST. Blank the literals so that
  // ordinary strings containing the same characters remain valid.
  let rest = '', at = 0;
  for (const [start, end] of literals.sort((a, b) => a[0] - b[0])) {
    rest += sf.text.slice(at, start) + ' ';
    at = end;
  }
  rest += sf.text.slice(at);
  if (/\/\/\/\s*<\s*(?:reference|amd-)/i.test(rest)) reject('reference directive is not supported');
  if (jsx.size && /@jsx/i.test(rest)) reject('JSX directives are not supported');
  if (/@ts-(?:ignore|expect-error|nocheck)/i.test(rest))
    reject('diagnostic suppression directive is not supported');
}

// The final statement is generated and must describe exactly the known parts.
function checkRegistry(unit, sf) {
  const stmt = sf.statements.at(-1);
  const list = stmt?.declarationList;
  const decl = list?.declarations[0];
  const value = decl?.initializer;
  const rows = value?.kind === K.ArrayLiteralExpression ? [...value.elements] : [];
  const valid = decl?.name?.text === '__s0ma' && list.declarations.length === 1 &&
    isConst(sf, list) && !authored(unit, sf, stmt) &&
    value?.kind === K.ArrayLiteralExpression && rows.length === unit.parts.length &&
    unit.parts.every((part, i) => {
      const actual = [...(rows[i].properties ?? [])].map(p => [p.name?.text, p.initializer?.text]);
      return JSON.stringify(actual) === JSON.stringify([
        ['id', unit.name + '::' + part.name],
        ['kind', part.kind],
        ['value', part.kind === 'MODEL' ? 'undefined' : part.name],
      ]);
    });
  if (!valid) throw Error(unit.path + ': invalid component registration');
}

// Resolve references by symbol identity. A parameter shadowing a component
// of the same name must never create an architectural dependency.
function analyze(program) {
  const checker = program.project.checker;
  const resolve = symbol =>
    symbol?.flags & SymbolFlags.Alias ? checker.getAliasedSymbol(symbol) : symbol;
  const dispatcher = checker.getSymbolAtLocation(
    program.getSourceFile('/s0ma/dispatch.d.mts').statements[0].name);
  if (!dispatcher) throw Error('No symbol for observed');
  const identities = new Map();
  const functions = [];
  const references = Object.create(null);
  for (const unit of units) {
    const sf = program.getSourceFile(file(unit.name));
    enforce(unit, sf, checker, dispatcher, resolve);
    // Standalone examples are type checked and emitted in the same
    // program, but have no bindings and are never startup dependencies.
    if (unit.example) continue;
    checkRegistry(unit, sf);
    const used = new Set(jsx.has(unit.name) ? ["s0maJsxRuntime"] : []);
    function collect(node) {
      if (node.kind === K.Identifier) {
        const symbol = checker.getSymbolAtLocation(node);
        if (symbol?.flags & SymbolFlags.Alias) used.add(node.text);
      }
      if (node.kind === K.ShorthandPropertyAssignment) {
        const symbol = checker.getShorthandAssignmentValueSymbol(node);
        if (symbol?.flags & SymbolFlags.Alias) used.add(node.name.text);
      }
      node.forEachChild(collect);
    }
    for (const stmt of sf.statements) {
      if (stmt.kind !== K.ImportDeclaration && stmt.kind !== K.ImportEqualsDeclaration && stmt.kind !== K.ExportDeclaration) collect(stmt);
    }
    references[unit.name] = [...used].sort();
    const expected = new Map(unit.parts.map(part => [part.name, part]));
    for (const name of unit.helpers ?? []) {
      if (expected.has(name)) throw Error(unit.path + ': duplicate helper ' + name);
      expected.set(name, {name, kind: 'HELPER'});
    }
    for (const stmt of sf.statements) {
      // Already checked by enforce.
      if (stmt.kind === K.ImportDeclaration || stmt.kind === K.ImportEqualsDeclaration || stmt.kind === K.ExportDeclaration) continue;
      const variable = stmt.kind === K.VariableStatement;
      const decl = variable ? stmt.declarationList.declarations[0] : stmt;
      const name = decl.name?.text;
      if (name === '__s0ma' && stmt === sf.statements.at(-1)) continue;
      const part = expected.get(name);
      if (!part || (variable && stmt.declarationList.declarations.length !== 1))
        throw Error(unit.path + ': unexpected declaration ' + name + ', expected ' + [...expected.keys()]);
      expected.delete(name);
      const id = unit.name + '::' + name;
      const symbol = checker.getSymbolAtLocation(decl.name);
      if (!symbol) throw Error('No symbol for ' + id);
      if (part.kind === 'HELPER') {
        if (decl.kind !== K.FunctionDeclaration || !decl.body || decl.asteriskToken)
          throw Error('Expected a local function ' + id);
        continue;
      }
      identities.set(symbol, { id, kind: part.kind });
      if (part.kind === 'MODEL') {
        if (decl.kind !== K.InterfaceDeclaration && decl.kind !== K.TypeAliasDeclaration)
          throw Error('Expected interface or type alias ' + id);
      } else if (part.kind === 'SERVICE' && decl.kind === K.ClassDeclaration) {
        if (part.wrapped || decl.modifiers?.some(m => m.kind !== K.AbstractKeyword) ||
            decl.members.some(m => m.kind === K.ClassStaticBlockDeclaration ||
              m.name?.kind === K.ComputedPropertyName) ||
            decl.heritageClauses?.some(c => c.token === K.ExtendsKeyword &&
              c.types[0]?.expression.kind !== K.Identifier))
          throw Error('Expected an unobserved class with a simple base ' + id);
        functions.push({id, fn: decl});
      } else if (part.kind === 'EXCEPTION') {
        const bases = decl.heritageClauses;
        const parent = bases?.[0]?.types?.[0]?.expression;
        const base = parent && checker.getSymbolAtLocation(parent);
        if (decl.kind !== K.ClassDeclaration || decl.members.length || decl.modifiers?.length ||
            decl.typeParameters?.length || bases?.length !== 1 || bases[0].token !== K.ExtendsKeyword ||
            parent?.kind !== K.Identifier || parent.text !== 'Error' ||
            !base || base.flags & SymbolFlags.Alias ||
            base.declarations?.some(d => d.path.startsWith('/s0ma/')))
          throw Error('Expected class ' + id + ' extending Error with an empty body');
      } else if (part.kind === 'CONSTANT') {
        if (part.wrapped || !variable || !decl.initializer || !isConst(sf, stmt.declarationList))
          throw Error('Expected const value ' + id);
      } else {
        if (!CALLABLE.has(part.kind)) throw Error('Unsupported kind ' + part.kind + ' for ' + id);
        const call = part.wrapped ? decl.initializer : undefined;
        if (part.wrapped && (!variable || !isConst(sf, stmt.declarationList) ||
            call?.kind !== K.CallExpression || call.arguments.length !== 3 ||
            call.arguments[0].text !== id ||
            resolve(checker.getSymbolAtLocation(call.expression)) !== dispatcher))
          throw Error('Expected observed wrapper ' + id);
        const fn = part.wrapped ? call.arguments[1] : decl;
        if (fn.kind !== (part.wrapped ? K.FunctionExpression : K.FunctionDeclaration) ||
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
      const target = identities.get(resolve(symbol));
      if (!target || target.id === id) return;
      if (relation === 'READS' && target.kind !== 'CONSTANT') return;
      edges.push({source: id, target: target.id, relation, origin});
    }
    function signature(node) {
      if (node.kind === K.TypeReference) reference(node.typeName, 'TYPE_USES', 'function_signature');
      node.forEachChild(signature);
    }
    function visit(node) {
      if ((node.kind === K.CallExpression || node.kind === K.NewExpression) &&
          node.expression.kind === K.Identifier)
        reference(node.expression, 'CALLS', 'body_call');
      if (node.kind === K.ShorthandPropertyAssignment)
        reference(node.name, 'READS', 'constant_reference', checker.getShorthandAssignmentValueSymbol(node));
      if (node.kind === K.Identifier) reference(node, 'READS', 'constant_reference');
      node.forEachChild(visit);
    }
    if (fn.kind === K.ClassDeclaration) {
      for (const parameter of fn.typeParameters ?? []) signature(parameter);
      for (const clause of fn.heritageClauses ?? []) {
        for (const base of clause.types) {
          if (base.expression) reference(base.expression, 'TYPE_USES', 'function_signature');
          signature(base);
        }
      }
      for (const member of fn.members) {
        for (const parameter of member.typeParameters ?? []) signature(parameter);
        for (const parameter of member.parameters ?? []) {
          if (parameter.type) signature(parameter.type);
        }
        if (member.type) signature(member.type);
        visit(member);
      }
      continue;
    }
    for (const parameter of fn.parameters) {
      if (parameter.type) signature(parameter.type);
      if (parameter.initializer) visit(parameter.initializer);
    }
    if (fn.type) signature(fn.type);
    visit(fn.body);
  }
  return {edges, references};
}

// Parse the installed JS separately from the declarations used for type
// checking. Neither program can consult node_modules or load the package.
const installed = Object.entries(units[0]?.npmFiles ?? {}).map(([path, text]) => ['/s0ma/' + path, text]);
const vendor = Object.entries(units[0]?.vendor ?? {});
const implementations = [];
for (const [name, text] of vendor) {
  if (name.endsWith('.d.mts')) files.push(['/s0ma/' + name, text]);
  else implementations.push(['/vendor/' + name, text]);
}

function standalone(sf) {
  function reject(reason) { throw Error(sf.fileName + ': ' + reason); }
  if (!sf.statements.some(s => s.kind === K.ExportDeclaration ||
      s.modifiers?.some(m => m.kind === K.ExportKeyword))) reject('expected ES module exports');
  function visit(node) {
    if (node.moduleSpecifier) reject('unexpected dependency ' + node.moduleSpecifier.text);
    if (FORBIDDEN.has(node.kind) || node.kind === K.ImportKeyword ||
        node.kind === K.MetaProperty || node.kind === K.ExportAssignment ||
        (node.kind === K.Identifier && node.text === 'require'))
      reject('expected self-contained module');
    node.forEachChild(visit);
  }
  if (/\/\/\/\s*<|@ts-(?:nocheck|ignore|expect-error)/i.test(sf.text))
    reject('directives are unsupported');
  visit(sf);
}

function exportsOf(program, sf) {
  const checker = program.project.checker;
  const module = checker.getSymbolAtLocation(sf);
  if (!module) throw Error(sf.fileName + ': expected an ES module');
  return new Set(checker.getExportsOfModule(module).filter(symbol => {
    const target = symbol.flags & SymbolFlags.Alias ? checker.getAliasedSymbol(symbol) : symbol;
    return target?.flags & SymbolFlags.Value;
  }).map(symbol => symbol.name));
}

function checkInstalledExports(program) {
  const pending = new Map(Object.entries(units[0]?.npmExports ?? {}));
  if (jsx.size) pending.delete('s0maJsxRuntime'); // Verify the emitted helpers below.
  for (const unit of units) {
    if (!pending.size) return;
    for (const stmt of program.getSourceFile(file(unit.name)).statements) {
      if (stmt.kind !== K.ImportDeclaration && stmt.kind !== K.ImportEqualsDeclaration) continue;
      const clause = stmt.importClause;
      const local = stmt.name?.text ?? clause?.name?.text ?? clause?.namedBindings?.name?.text ??
        clause?.namedBindings?.elements?.[0]?.name?.text;
      const binding = unit.lockedImports?.[local];
      if (!binding || !pending.has(local)) continue;
      // CommonJS require returns the entire exports object. Its properties
      // can be established only by running that module in a trusted host.
      const names = binding.kind === 'require' ? [] :
        binding.kind === 'named' ? [binding.name] :
        binding.kind === 'default' ? ['default'] : exportsOf(program, stmt.moduleSpecifier);
      const provided = new Set(pending.get(local));
      for (const symbol of names) {
        if (!provided.has(symbol)) throw Error(binding.from + ': missing JS export ' + symbol);
      }
      pending.delete(local);
    }
  }
  if (pending.size) throw Error('Missing generated imports: ' + [...pending.keys()].join(', '));
}

const api = new API();
try {
  const snap = api.createSnapshot({
    fileSystem: createFileSystemWithLib([...files, ...implementations, ...installed,
      ...(jsx.size ? [['/s0ma/package.json', '{"type":"module"}']] : [])]),
    createPrograms: [{rootFiles: files.map(([path]) => path), compilerOptions: {
      ...(jsx.size ? {jsx: JsxEmit.ReactJSX} : {}),
      strict: true, noUncheckedIndexedAccess: !!units[0]?.checkedIndexes,
      ...(units[0]?.libs?.length ? {lib: units[0]?.libs.map(name => 'lib.' + name + '.d.ts')} : {}),
      types: units[0]?.nodeTypes !== false && units[0]?.npmFiles?.['node_modules/@types/node/package.json'] ? ['node'] : [],
      typeRoots: ['/s0ma/node_modules/@types'], sourceMap: true, inlineSources: true, declaration: true, noEmitOnError: true,
      target: ScriptTarget.ES2022, module: ModuleKind.NodeNext,
      moduleResolution: ModuleResolutionKind.NodeNext,
    }}, ...(implementations.length ? [{
      rootFiles: implementations.map(([path]) => path),
      compilerOptions: {allowJs: true, types: [], noEmit: true, noResolve: true,
        target: ScriptTarget.ES2022, module: ModuleKind.NodeNext},
    }] : [])],
  });
  const [program, javascript] = snap.operation.createdPrograms;
  if (javascript) {
    for (const [path] of implementations) standalone(javascript.getSourceFile(path));
    for (const [name] of vendor) {
      if (!name.endsWith('.d.mts')) continue;
      const types = program.getSourceFile('/s0ma/' + name);
      standalone(types);
      const js = javascript.getSourceFile('/vendor/' + name.replace(/\.d\.mts$/, '.mjs'));
      const provided = exportsOf(javascript, js);
      for (const symbol of exportsOf(program, types))
        if (!provided.has(symbol)) throw Error(name + ': missing JS export ' + symbol);
    }
  }
  const diagnostics = [...(javascript?.getSyntacticDiagnostics() ?? []), ...program.getProgramDiagnostics(), ...program.getGlobalDiagnostics(),
    ...program.getSyntacticDiagnostics(), ...program.getSemanticDiagnostics()];
  if (diagnostics.length) {
    console.log(JSON.stringify({diagnostics: diagnostics.map(diagnose)}));
  } else {
    checkInstalledExports(program);
    const {edges, references} = analyze(program);
    const output = program.emitToString();
    if (output.emitSkipped || output.diagnostics.length) throw Error('emit failed');
    const artifacts = Object.fromEntries([...output.outputFiles].map(([path, data]) =>
      [basename(path), data.text]));
    for (const name of jsx) {
      // Only the output names change. Internal imports already target .mjs.
      const js = name + '.js', target = name + '.mjs';
      const runtime = new Set(units[0].npmExports.s0maJsxRuntime);
      const body = parse(artifacts[js], {ecmaVersion: 'latest', sourceType: 'module'}).body;
      for (const stmt of body) {
        if (stmt.type !== 'ImportDeclaration' || stmt.source.value !== 'react/jsx-runtime') continue;
        for (const spec of stmt.specifiers) {
          if (spec.type === 'ImportSpecifier' && !runtime.has(spec.imported.name))
            throw Error('react/jsx-runtime: missing JS export ' + spec.imported.name);
        }
      }
      const map = JSON.parse(artifacts[js + '.map']);
      map.file = target;
      artifacts[target + '.map'] = JSON.stringify(map);
      artifacts[target] = artifacts[js].replace(/\/\/# sourceMappingURL=[^\r\n]+(\s*)$/,
        '//# sourceMappingURL=' + target + '.map$1');
      artifacts[name + '.d.mts'] = artifacts[name + '.d.ts'];
      for (const path of [js, js + '.map', name + '.d.ts']) delete artifacts[path];
    }
    console.log(JSON.stringify({edges, references, artifacts}));
  }
} finally {
  api.close();
}
