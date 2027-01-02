// Describe plain TypeScript modules for migration. Sources are virtual: the
// project is never read and the application is never executed.
import { readFileSync } from 'node:fs';
import { posix } from 'node:path';
import semver from 'semver';
import { API, JsxEmit, ModuleKind, ModuleResolutionKind, ScriptTarget, SymbolFlags } from 'typescript/sync';
import { SyntaxKind as K } from 'typescript/ast';
import { createFileSystemWithLib } from 'typescript/fs';

const ROOT = '/migration/';
const BARE = /^(?:node:)?(?:@[\w.~-]+\/)?[\w~-][\w.~-]*(?:\/[\w.~-]+)*$/;
// Comments on the same line belong to the statement they follow.
const TRAILING = /^[ \t]*(?:\/\*(?:(?!\*\/)[^\r\n])*\*\/[ \t]*)*(?:\/\/[^\r\n]*|(?=\r?\n|$))/;
const FORBIDDEN = new Map([
  [K.Decorator, 'decorator'],
  [K.ImportType, 'import type expression'],
  [K.ModuleDeclaration, 'namespace or module declaration'],
]);
const TEXTUAL = new Set([K.JsxText, K.StringLiteral, K.NoSubstitutionTemplateLiteral,
  K.TemplateHead, K.TemplateMiddle, K.TemplateTail, K.RegularExpressionLiteral]);
const PRIMITIVE = new Set([K.StringLiteral, K.NoSubstitutionTemplateLiteral, K.NumericLiteral,
  K.BigIntLiteral, K.TrueKeyword, K.FalseKeyword, K.NullKeyword]);
const MATH = new Set([K.PlusToken, K.MinusToken, K.AsteriskToken, K.SlashToken, K.PercentToken]);

function primitive(node, constants) {
  if (!node) return false;
  if (node.kind === K.Identifier) return constants.get(node.text) === true;
  if ([K.ParenthesizedExpression, K.AsExpression, K.SatisfiesExpression].includes(node.kind))
    return primitive(node.expression, constants);
  if (node.kind === K.PrefixUnaryExpression)
    return [K.MinusToken, K.PlusToken, K.ExclamationToken].includes(node.operator) &&
      primitive(node.operand, constants);
  if (node.kind === K.BinaryExpression)
    return MATH.has(node.operatorToken.kind) && primitive(node.left, constants) &&
      primitive(node.right, constants);
  if (node.kind === K.TemplateExpression)
    return [...node.templateSpans].every(span => primitive(span.expression, constants));
  return PRIMITIVE.has(node.kind);
}

// A dependency on earlier local data survives the emitter's declaration
// ordering. Calls into project code require a separate explicit opt-in.
function dataValue(sf, node, constants, shadowed) {
  // A regexp literal constructs a value without invoking user code.
  // It is an object, so keep it out of the primitive computed-key set.
  if (primitive(node, constants) || node?.kind === K.RegularExpressionLiteral) return true;
  if (!node) return false;
  const data = child => dataValue(sf, child, constants, shadowed);
  if (node.kind === K.Identifier) return constants.has(node.text);
  if ([K.ParenthesizedExpression, K.AsExpression, K.SatisfiesExpression].includes(node.kind))
    return data(node.expression);
  if (node.kind === K.ArrayLiteralExpression)
    return [...node.elements].every(data);
  if (node.kind === K.ObjectLiteralExpression) {
    return [...node.properties].every(prop => {
      if (prop.kind === K.ShorthandPropertyAssignment)
        return !prop.objectAssignmentInitializer && data(prop.name);
      if (prop.kind !== K.PropertyAssignment) return false;
      const key = prop.name;
      if (key.kind === K.ComputedPropertyName) {
        const expr = key.expression;
        if (!primitive(expr, constants)) return false;
      } else if (![K.Identifier, K.StringLiteral, K.NumericLiteral].includes(key.kind)) {
        return false;
      }
      return data(prop.initializer);
    });
  }
  if (node.kind === K.NewExpression && node.expression.kind === K.Identifier) {
    const name = node.expression.text;
    if (shadowed.has(name)) return false;
    const args = [...node.arguments ?? []];
    if (name === 'RegExp')
      return args.length <= 2 && args.every(arg => primitive(arg, constants));
    if (name === 'Set' || name === 'Map')
      return !args.length || (args.length === 1 && args[0].kind === K.ArrayLiteralExpression &&
        data(args[0]));
  }
  if (node.kind === K.CallExpression && !shadowed.has('Object')) {
    const fn = node.expression;
    return fn.kind === K.PropertyAccessExpression && fn.name.text === 'freeze' &&
      fn.expression.kind === K.Identifier && fn.expression.text === 'Object' &&
      node.arguments.length === 1 &&
      [K.ObjectLiteralExpression, K.ArrayLiteralExpression].includes(node.arguments[0].kind) &&
      data(node.arguments[0]);
  }
  return false;
}

function declares(stmt, name) {
  if (stmt.name?.text === name) return true;
  if (stmt.kind === K.VariableStatement)
    return [...stmt.declarationList.declarations].some(d => d.name.text === name);
  const clause = stmt.importClause;
  return clause?.name?.text === name || clause?.namedBindings?.name?.text === name ||
    [...(clause?.namedBindings?.elements ?? [])].some(d => d.name.text === name);
}

function readImport(sf, stmt, result, block, project) {
  const clause = stmt.importClause;
  const from = stmt.moduleSpecifier.text;
  if (!clause) return block(stmt, 'side effect import is not supported');
  const specifier = stmt.moduleSpecifier;
  if (/\/[/*]/.test(sf.text.slice(stmt.getStart(sf), specifier.getStart(sf))))
    block(stmt, 'comment inside import would be lost');
  if (!/^;?$/.test(sf.text.slice(specifier.end, stmt.end).trim()))
    block(stmt, 'import attributes or comment after module name are not supported');
  const bindings = clause.namedBindings;
  const phase = clause.name?.getStart(sf) === clause.getStart(sf) ? '' :
    sf.text.slice(clause.getStart(sf), bindings?.getStart(sf) ?? specifier.getStart(sf));
  if (/^defer\b/.test(phase)) return block(stmt, 'deferred import is not supported');
  const typeOnly = clause.isTypeOnly || /^type\b/.test(phase);
  const relative = /^\.\.?\//.test(from);
  const external = project && !relative && BARE.test(from);
  // With verbatimModuleSyntax an all-inline clause still loads the package.
  if (external && !clause.name && !typeOnly && bindings?.elements?.length &&
      bindings.elements.every(item => (item.propertyName ?? item.name).getStart(sf) > item.getStart(sf)))
    return block(stmt, 'use import type or explicitly preserve package initialization');
  if (external && result.commonjs && !typeOnly)
    return block(stmt, 'use import name = require("package") for CommonJS npm bindings');
  if (external && typeOnly && (clause.name || bindings?.kind === K.NamespaceImport))
    return block(stmt, 'expected a named type import');
  if (clause.name) {
    if (!external && !(sources.jsx && relative && !typeOnly))
      return block(stmt, 'default import is not supported');
    result.imports.push({from, symbol: 'default', alias: clause.name.text, typeOnly});
  }
  if (!bindings) return;
  if (bindings.kind === K.NamespaceImport) {
    if (relative || !BARE.test(from))
      return block(stmt, 'namespace import requires a bare module: ' + from);
    if (!external) return block(stmt, 'migrate npm bindings manually: ' + from);
    result.imports.push({from, symbol: '*', alias: bindings.name.text, typeOnly});
    return;
  }
  if (!relative && !external) return block(stmt, 'named import requires a relative module: ' + from);
  if (!bindings.elements.length) return block(stmt, 'empty import is not supported');
  for (const item of bindings.elements) {
    const source = item.propertyName ?? item.name;
    if (source.kind !== K.Identifier || source.text === 'default') {
      block(item, 'default or string named import is not supported');
      continue;
    }
    result.imports.push({from, symbol: source.text, alias: item.name.text,
      typeOnly: typeOnly || source.getStart(sf) > item.getStart(sf)});
  }
}

// Return [kind, name], or undefined after reporting why the shape is refused.
function classify(sf, stmt, exported, block, constants, shadowed, defaultOnly) {
  const extra = [...(stmt.modifiers ?? [])].filter(m =>
    m.kind !== K.ExportKeyword && m.kind !== K.AsyncKeyword &&
    !(defaultOnly && m.kind === K.DefaultKeyword) &&
    !(sources.classes && stmt.kind === K.ClassDeclaration && m.kind === K.AbstractKeyword));
  if (extra.some(m => m.kind === K.DefaultKeyword))
    return block(stmt, 'default export is not supported');
  if (extra.length) return block(stmt, 'declaration modifier is not supported');
  if (stmt.kind === K.ClassDeclaration && sources.classes) {
    if (!stmt.name?.text) return block(stmt, 'expected a named class');
    const base = stmt.heritageClauses?.find(c => c.token === K.ExtendsKeyword);
    if (base && base.types[0]?.expression.kind !== K.Identifier)
      return block(stmt, 'class extends must name a base directly');
    let eager = false;
    for (const member of stmt.members) {
      if (member.kind === K.ClassStaticBlockDeclaration ||
          member.name?.kind === K.ComputedPropertyName)
        return block(member, 'static blocks and computed class members are unsupported');
      if (member.initializer && member.modifiers?.some(m => m.kind === K.StaticKeyword) &&
          !dataValue(sf, member.initializer, constants, shadowed)) eager = true;
    }
    if (eager && !sources.allowInitializers)
      return block(stmt, 'computed static initialization requires --allow-initializers');
    return ['SERVICE', stmt.name.text, eager];
  }
  if (stmt.kind === K.FunctionDeclaration) {
    if (!stmt.name?.text) return block(stmt, 'anonymous function is not supported');
    if (!stmt.body) return block(stmt, 'overload or bodyless function is not supported');
    if (stmt.asteriskToken) return block(stmt, 'generator function is not supported');
    return [exported ? 'FUNCTION' : 'HELPER', stmt.name.text];
  }
  if (stmt.kind === K.InterfaceDeclaration || stmt.kind === K.TypeAliasDeclaration) {
    return ['MODEL', stmt.name.text];
  }
  if (stmt.kind === K.VariableStatement) {
    const list = stmt.declarationList;
    const decl = list.declarations[0];
    if (!sf.text.startsWith('const', list.getStart(sf)) || list.declarations.length !== 1 ||
        decl.name.kind !== K.Identifier || !decl.initializer)
      return block(stmt, 'expected a single const initialized with plain data');
    // Only primitive data may become a computed property name.
    const plain = dataValue(sf, decl.initializer, constants, shadowed);
    if (!plain && !sources.allowInitializers)
      return block(stmt, 'expected a single const initialized with plain data');
    constants.set(decl.name.text, primitive(decl.initializer, constants));
    return ['CONSTANT', decl.name.text, !plain];
  }
  if (stmt.kind === K.ExportDeclaration)
    return block(stmt, stmt.moduleSpecifier ? 'reexport is not supported' : 'export list is not supported');
  if (stmt.kind === K.ExportAssignment) return block(stmt, 'default export is not supported');
  if (stmt.kind === K.ExpressionStatement)
    return block(stmt, 'top-level side effect or directive is not supported');
  return block(stmt, 'unsupported top-level ' + (K[stmt.kind] ?? stmt.kind));
}

function checkNested(sf, block) {
  const literals = [];
  let jsx = false;
  function walk(node) {
    if ([K.JsxElement, K.JsxSelfClosingElement, K.JsxFragment].includes(node.kind)) jsx = true;
    if (node.kind === K.JsxAttributes) {
      let spread = false;
      for (const prop of node.properties) {
        if (prop.kind === K.JsxSpreadAttribute) spread = true;
        else if (spread && prop.name.text === 'key')
          block(prop, 'key after spread requires the classic React factory');
      }
    }
    if (FORBIDDEN.has(node.kind)) block(node, FORBIDDEN.get(node.kind) + ' is not supported');
    if (node.kind === K.CallExpression && node.expression.kind === K.ImportKeyword)
      block(node, 'dynamic import is not supported');
    if (node.kind === K.MetaProperty && sf.text.startsWith('import', node.getStart(sf)))
      block(node, 'import.meta is not supported');
    if (TEXTUAL.has(node.kind)) literals.push([node.getStart(sf), node.end]);
    node.forEachChild(walk);
  }
  for (const stmt of sf.statements) walk(stmt);
  // Blank literals so only real comments can look like directives.
  let rest = '', at = 0;
  for (const [start, end] of literals.sort((a, b) => a[0] - b[0])) {
    rest += sf.text.slice(at, start) + ' ';
    at = end;
  }
  rest += sf.text.slice(at);
  if (/\/\/\/\s*<\s*(?:reference|amd-)|@ts-(?:ignore|expect-error|nocheck|check)|@jsx/i.test(rest))
    block(null, 'comment directive is not supported');
  return jsx;
}

function inspect(sf, result, project) {
  const text = sf.text;
  const lineAt = position => text.slice(0, position).split('\n').length;
  const block = (node, reason) => {
    result.blockers.push((node ? 'line ' + lineAt(node.getStart(sf)) + ': ' : '') + reason);
  };
  // An entry point consisting solely of relative re-exports keeps its public
  // surface through the original TypeScript emitter and the generated facades.
  if (project && sf.statements.length && [...sf.statements].every(stmt =>
      stmt.kind === K.ExportDeclaration && /^\.\.?\//.test(stmt.moduleSpecifier?.text))) {
    checkNested(sf, block);
    result.barrel = true;
    result.targets = [...sf.statements].map(stmt => stmt.moduleSpecifier.text);
    return;
  }
  const names = new Set(), constants = new Map();
  const shadowed = new Set(['Object', 'Set', 'Map', 'RegExp'].filter(name =>
    [...sf.statements].some(stmt => declares(stmt, name))));
  let end = 0, last, preamble = '';
  // Hand every comment to a declaration, or report that it has no owner.
  function claim(start) {
    const gap = text.slice(end, start);
    const trailing = end ? TRAILING.exec(gap)?.[0] ?? '' : '';
    if (trailing.trim()) {
      if (last) last.body += trailing;
      else result.blockers.push('line ' + lineAt(end) + ': trailing comment would be lost');
    }
    return gap.slice(trailing.length).trimStart();
  }
  for (const stmt of sf.statements) {
    const start = stmt.getStart(sf);
    const leading = claim(start);
    end = stmt.end;
    last = undefined;
    if (leading.startsWith('#!')) block(null, 'shebang is not supported');
    if (project && (stmt.kind === K.ImportDeclaration || stmt.kind === K.ImportEqualsDeclaration)) {
      if (leading) preamble += leading + '\n';
    }
    if (project && stmt.kind === K.ImportEqualsDeclaration) {
      if (sources.bundler) {
        block(stmt, 'CommonJS import-equals is unsupported for bundler sources');
        continue;
      }
      const expr = stmt.moduleReference.expression;
      if (/\/[/*]/.test(text.slice(start, end)) || stmt.modifiers?.length ||
          stmt.isTypeOnly || expr?.kind !== K.StringLiteral || !BARE.test(expr.text)) {
        block(stmt, 'expected an unmodified import name = require("package")');
        continue;
      }
      result.imports.push({from: expr.text, symbol: 'require', require: true,
                           alias: stmt.name.text, typeOnly: false});
      continue;
    }
    if (stmt.kind === K.ImportDeclaration) {
      if (!project && leading) block(stmt, 'comment before import would be lost');
      readImport(sf, stmt, result, block, project);
      continue;
    }
    // A final default alias is a compatibility export, not another part.
    if (sources.jsx && /\.[jt]sx$/.test(result.path) && stmt.kind === K.ExportAssignment &&
        !stmt.isExportEquals && stmt.expression.kind === K.Identifier &&
        stmt === sf.statements.at(-1) &&
        result.declarations.some(d => d.exported && d.name === stmt.expression.text &&
          (d.kind === 'FUNCTION' || d.kind === 'CONSTANT'))) {
      if (leading || /\/[/*]/.test(text.slice(start, end))) block(stmt, 'comment on default alias');
      result.defaultExport = stmt.expression.text;
      continue;
    }
    const modifier = stmt.modifiers?.find(m => m.kind === K.ExportKeyword);
    const defaultOnly = sources.jsx && /\.[jt]sx$/.test(result.path) && modifier &&
      stmt.kind === K.FunctionDeclaration && stmt.modifiers.find(m => m.kind === K.DefaultKeyword);
    const found = classify(sf, stmt, !!modifier, block, constants, shadowed, defaultOnly);
    if (!found) continue;
    const [kind, name, initializer] = found;
    if (names.has(name)) block(stmt, 'duplicate or merged declaration ' + name);
    names.add(name);
    if (defaultOnly) {
      if (text.slice(modifier.end, defaultOnly.getStart(sf)).trim())
        block(stmt, 'comment between export and default');
      result.defaultExport = name;
      result.defaultOnly = true;
    }
    const source = modifier ? text.slice(start, modifier.getStart(sf)) +
      text.slice(defaultOnly ? defaultOnly.end : modifier.end, end).trimStart() : text.slice(start, end);
    last = {kind, name, initializer, body: preamble + leading + source, exported: !!modifier, line: lineAt(start)};
    preamble = '';
    result.declarations.push(last);
  }
  if (preamble) block(null, 'import comment has no following declaration');
  const tail = claim(text.length);
  if (tail.trim()) {
    if (last) last.body += '\n' + tail.trimEnd();
    else block(null, 'comment after the last declaration would be lost');
  }
  if (checkNested(sf, block)) {
    const alias = 's0maJsxRuntime';
    if (names.has(alias) || result.imports.some(i => i.alias === alias))
      block(null, 'reserved JSX runtime name ' + alias);
    result.imports.push({from: 'react/jsx-runtime', symbol: '*', alias, typeOnly: false});
  }
}

// Resolve only static relative specifiers in the selected input tree.
// The parser supplies literal spans, so examples, comments and templates
// containing import-like text stay intact. Never consult a workspace resolver.
function normalizePaths(api, sources, results, aliases, bundler, paths, sourceModule) {
  const virtual = sources.map(({path, text}) => [ROOT + path, text]);
  const files = new Set(sources.map(s => s.path));
  // Let the pinned compiler choose between files, directory indexes and
  // path substitutions. Only inventory members can enter this filesystem.
  const options = {noLib: true, types: [], target: ScriptTarget.ES2022};
  if (bundler) {
    if (virtual.some(([name]) => /\.[jt]sx$/.test(name))) {
      options.jsx = JsxEmit.ReactJSX;
      options.allowJs = true;
    }
    options.module = ModuleKind[sourceModule];
    options.moduleResolution = ModuleResolutionKind.Bundler;
    options.paths = Object.fromEntries(Object.entries(paths).map(([key, values]) =>
      [key, values.map(path => ROOT + path)]));
    for (const path of results.keys())
      if (!files.has(path)) virtual.push([ROOT + path, '']);
  } else options.noResolve = true;
  const snap = api.createSnapshot({
    fileSystem: createFileSystemWithLib(virtual),
    createPrograms: [{rootFiles: virtual.map(([name]) => name),
      compilerOptions: options}],
  });
  const [program] = snap.operation.createdPrograms;
  for (const source of sources) {
    const sf = program.getSourceFile(ROOT + source.path);
    if (!sf || sf.text !== source.text) continue;
    const dir = posix.dirname(source.path);
    for (const stmt of [...sf.statements].reverse()) {
      const spec = stmt.moduleSpecifier;
      if (!spec || spec.kind !== K.StringLiteral) continue;
      const from = spec.text;
      if (/[\\?%]/.test(from) || from.includes('#', bundler ? 1 : 0)) continue;
      let match;
      if (bundler) {
        const mapped = Object.keys(paths).some(k =>
          k.endsWith('/*') ? from.startsWith(k.slice(0, -1)) : from === k);
        if (!mapped && !/^\.\.?\//.test(from)) continue;
        const name = program.getResolvedModuleFromModuleSpecifier(spec, ROOT + source.path)?.resolvedFileName;
        if (!name?.startsWith(ROOT) || !files.has(name.slice(ROOT.length))) {
          results.get(source.path).blockers.push('unresolved bundler import: ' + from);
          continue;
        }
        match = name.slice(ROOT.length);
      } else {
        const prefix = Object.keys(aliases).find(key => from.startsWith(key));
        const tail = prefix ? from.slice(prefix.length) : from;
        if (prefix ? tail.split('/').some(x => !x || x === '.' || x === '..')
                   : !/^\.\.?\//.test(from) || /\.[cm]?js$/.test(from)) continue;
        const base = prefix ? aliases[prefix] + tail : posix.join(dir, from);
        const targets = /\.[cm]?[jt]s$/.test(from) ? [base.replace(/js$/, 'ts')] :
          [base + '.ts', posix.join(base, 'index.ts')];
        match = targets.find(p => files.has(p));
        if (!match) continue;
      }
      let to = posix.relative(dir, match).replace(/(?:ts|[jt]sx)$/, 'js');
      if (!to.startsWith('../')) to = './' + to;
      if (to === from) continue;
      const start = spec.getStart(sf);
      source.text = source.text.slice(0, start) + JSON.stringify(to) + source.text.slice(spec.end);
      (results.get(source.path).rewrites ??= []).unshift({from, to});
    }
  }
}

// A type-only import can bypass a barrel with unsupported siblings. Require
// unambiguous, directly exported types. Bundler mode can split a clause.
// Never redirect a value import, which could change module initialization.
function directTypes(program, results, bundler) {
  const checker = program.project.checker;
  for (const result of results.values()) {
    if (result.blockers.length || !result.imports.some(ref => ref.typeOnly)) continue;
    const sf = program.getSourceFile(ROOT + result.path);
    const dir = posix.dirname(result.path);
    for (const stmt of [...sf.statements].reverse()) {
      if (stmt.kind !== K.ImportDeclaration) continue;
      const clause = stmt.importClause, spec = stmt.moduleSpecifier;
      const bindings = clause?.namedBindings;
      if (!bindings?.elements?.length || clause.name ||
          !/^type\b/.test(sf.text.slice(clause.getStart(sf), bindings.getStart(sf))) ||
          !/^\.\.?\//.test(spec.text)) continue;
      const via = posix.join(dir, spec.text).replace(/js$/, 'ts');
      const barrel = results.get(via);
      if (!barrel?.barrel || barrel.blockers.length) continue;
      const refs = [];
      const targets = new Map();
      for (const element of bindings.elements) {
        const alias = checker.getSymbolAtLocation(element.name);
        if (!(alias?.flags & SymbolFlags.Alias)) break;
        const symbol = checker.getAliasedSymbol(alias);
        if (symbol?.declarations?.length !== 1) break;
        const path = symbol.declarations[0].path;
        if (!path.startsWith(ROOT)) break;
        const provider = results.get(path.slice(ROOT.length));
        const ref = result.imports.find(r => r.from === spec.text && r.typeOnly &&
          r.alias === element.name.text && r.symbol === (element.propertyName ?? element.name).text);
        if (!ref || (!bundler && ref.symbol !== symbol.name) ||
            !provider?.declarations.some(p => p.exported && p.name === symbol.name &&
              (p.kind === 'MODEL' || (bundler && p.kind === 'SERVICE')))) break;
        let to = posix.relative(dir, provider.path).replace(/(?:ts|[jt]sx)$/, 'js');
        if (!to.startsWith('../')) to = './' + to;
        if (!targets.has(to)) targets.set(to, []);
        const binding = symbol.name === ref.alias ? symbol.name : symbol.name + ' as ' + ref.alias;
        targets.get(to).push(binding);
        refs.push({ref, to, name: symbol.name});
      }
      if (refs.length !== bindings.elements.length || (!bundler && targets.size !== 1)) continue;
      const text = result.projected ?? sf.text;
      if (targets.size === 1 && refs.every(({ref, name}) => ref.symbol === name)) {
        result.projected = text.slice(0, spec.getStart(sf)) + JSON.stringify(refs[0].to) + text.slice(spec.end);
      } else {
        // readImport already refused comments within the clause. Preserve the
        // surrounding text and keep local names even across renamed exports.
        const imports = [...targets].map(([to, names]) =>
          'import type { ' + names.join(', ') + ' } from ' + JSON.stringify(to) + ';');
        result.projected = text.slice(0, stmt.getStart(sf)) + imports.join('\n') + text.slice(stmt.end);
      }
      for (const {ref, to, name} of refs) {
        ref.from = to;
        ref.symbol = name;
      }
      for (const to of targets.keys())
        (result.rewrites ??= []).push({from: spec.text, to, typeOnly: true});
    }
  }
}

// When a declaration dependency fails, propose a route through an explicit
// package re-export. Both public entries must already be imported by the app.
// Python uses a proposal only when the original package is being deferred.
function packageTypes(program, results, closures, npmFiles, invalid) {
  const checker = program.project.checker;
  const direct = new Map(), proposals = [];
  const symbols = new Map();
  function exportsOf(module) {
    if (!symbols.has(module))
      symbols.set(module, new Map(checker.getExportsOfModule(module).map(s => [s.name, s])));
    return symbols.get(module);
  }
  const target = s => s?.flags & SymbolFlags.Alias ? checker.getAliasedSymbol(s) : s;
  const source = path => program.getSourceFile(ROOT + path);
  for (const {path} of results.values()) {
    for (const stmt of source(path)?.statements ?? []) {
      const spec = stmt.moduleSpecifier;
      if (stmt.kind !== K.ImportDeclaration || !spec || !Object.hasOwn(closures, spec.text)) continue;
      const name = spec.text, folder = 'node_modules/' + name + '/';
      const raw = npmFiles[folder + 'package.json'];
      if (!raw || !/^(?:@[^/]+\/)?[^/]+$/.test(name)) continue;
      const pkg = JSON.parse(raw), entry = pkg.exports?.['.'];
      // Pin a single types-first entry common to Bundler and NodeNext.
      if (pkg.name !== name || pkg.typesVersions || !entry || Object.keys(entry)[0] !== 'types' ||
          typeof entry.types !== 'string' || !/^\.\/[^\\]+\.d\.[cm]?ts$/.test(entry.types)) continue;
      const file = folder + entry.types.slice(2);
      const symbol = checker.getSymbolAtLocation(spec);
      if (!npmFiles[file] || invalid.has(file) || symbol?.declarations?.length !== 1 ||
          symbol.declarations[0].path !== ROOT + file) continue;
      direct.set(name, {symbol, file, pkg});
    }
  }

  function owner(element, via) {
    const name = (element.propertyName ?? element.name).text;
    const type = target(checker.getSymbolAtLocation(element.name));
    if (!type || type.declarations?.length !== 1 || (type.flags & SymbolFlags.Value) ||
        !(type.flags & (SymbolFlags.TypeAlias | SymbolFlags.Interface))) return;
    const original = exportsOf(via.symbol).get(name);
    if (original?.declarations?.length !== 1 || target(original) !== type) return;
    for (const exp of source(via.file).statements) {
      if (exp.kind !== K.ExportDeclaration || !exp.moduleSpecifier || exp.attributes ||
          !exp.exportClause?.elements?.some(e => !e.propertyName && e.name.text === name)) continue;
      const to = exp.moduleSpecifier.text, provider = direct.get(to);
      if (!provider || provider === via ||
          checker.getSymbolAtLocation(exp.moduleSpecifier) !== provider.symbol ||
          type.declarations[0].path !== ROOT + provider.file ||
          target(exportsOf(provider.symbol).get(name)) !== type) return;
      const range = via.pkg.dependencies?.[to];
      if (typeof range !== 'string' || !semver.satisfies(provider.pkg.version, range)) return;
      return to;
    }
  }

  for (const result of results.values()) {
    if (result.blockers.length || !result.imports.some(ref => ref.typeOnly)) continue;
    const sf = source(result.path), rewrites = [];
    let text = sf.text;
    for (const stmt of [...sf.statements].reverse()) {
      const spec = stmt.moduleSpecifier, clause = stmt.importClause;
      if (stmt.kind !== K.ImportDeclaration || !spec || !clause || clause.name || stmt.attributes ||
          !clause.namedBindings?.elements?.length ||
          !/^type\b/.test(sf.text.slice(clause.getStart(sf), clause.namedBindings.getStart(sf)))) continue;
      const from = spec.text, via = direct.get(from);
      if (!via || checker.getSymbolAtLocation(spec) !== via.symbol) continue;
      const targets = clause.namedBindings.elements.map(e => owner(e, via));
      const to = targets[0];
      if (!to || targets.some(t => t !== to)) continue;
      text = text.slice(0, spec.getStart(sf)) + JSON.stringify(to) + text.slice(spec.end);
      rewrites.unshift({from, to, typeOnly: true, viaDeclaration: via.file,
        providerDeclaration: direct.get(to).file});
    }
    if (rewrites.length)
      proposals.push({path: result.path, text, rewrites, normalized: result.rewrites ?? []});
  }
  // A shared symbol can change meaning if a dropped file augments a
  // registry, a global or the provider module. Record loaded scopes only.
  const ambient = [];
  if (proposals.length) for (const path of Object.keys(npmFiles)) {
    if (!/\.d\.[cm]?ts$/.test(path)) continue;
    const sf = source(path);
    if (!sf) continue;
    const external = sf.statements.some(s => s.kind === K.ImportDeclaration ||
      s.kind === K.ExportDeclaration || s.kind === K.ExportAssignment ||
      s.modifiers?.some(m => m.kind === K.ExportKeyword));
    if (!external || sf.statements.some(s => s.kind === K.ModuleDeclaration &&
        (s.name?.kind === K.StringLiteral || s.name?.text === 'global'))) ambient.push(path);
  }
  // Also inspect other ambient packages present during the failed probe.
  // Their declarations can merge with globals used by the provider even
  // when those packages are outside the re-exporter's dependency graph.
  const scopes = new Set(ambient.map(path => ROOT + path)), names = new Set();
  function collect(node) {
    if (node.kind === K.Identifier || node.kind === K.StringLiteral) names.add(node.text);
    node.forEachChild(collect);
  }
  for (const path of ambient) collect(source(path));
  const uses = new Map();
  function contributors(path) {
    if (uses.has(path)) return uses.get(path);
    const found = new Set();
    function visit(node) {
      // A wildcard ambient module need not spell the import literally.
      if (node.kind === K.StringLiteral || (node.kind === K.Identifier && names.has(node.text))) {
        const sym = checker.getSymbolAtLocation(node);
        for (const decl of sym?.declarations ?? []) {
          if (scopes.has(decl.path)) found.add(decl.path.slice(ROOT.length));
        }
      }
      node.forEachChild(visit);
    }
    if (names.size && /\.[cm]?[jt]sx?$/.test(path)) {
      const sf = source(path);
      if (sf) visit(sf);
    }
    uses.set(path, found);
    return found;
  }
  const safe = proposals.filter(({path, rewrites}) => rewrites.every(({to}) => {
    const files = new Set(closures[to]);
    return [path, ...files].every(file =>
      [...contributors(file)].every(augment => files.has(augment)));
  }));
  return {proposals: safe, ambient};
}


const sources = JSON.parse(readFileSync(0, 'utf8'));
if (Array.isArray(sources.compare)) {
  const {compareDeclarations} = await import('./shape.mjs');
  console.log(JSON.stringify({blockers: compareDeclarations(sources.compare)}));
} else {
  if (sources.project) scan(sources.sources, true, sources);
  else scan(sources);
}

function scan(sources, project = false, options = {}) {
  const {npmFiles = {}, packageType = "module", probeDependencies = false,
         aliases = {}, checkedIndexes = false, bundler = false, sourceModule = 'ESNext'} = options;
  if (!Array.isArray(sources)) throw Error('expected an array of sources');
  const results = new Map();
  for (const {path, text} of sources) {
    if (typeof path !== 'string' || typeof text !== 'string' || /[\\\0]/.test(path) ||
        path.split('/').some(part => !part || part === '.' || part === '..'))
      throw Error('invalid source ' + path);
    if (results.has(path)) throw Error('duplicate source ' + path);
    const commonjs = path.endsWith('.cts') || (packageType === 'commonjs' && path.endsWith('.ts'));
    results.set(path, {path, commonjs, declarations: [], imports: [], blockers: [], api: ''});
  }
  const supported = sources.filter(({path}) => {
    if (project && bundler && options.jsx && /\.[jt]sx$/.test(path)) return true;
    if (bundler && path.endsWith('.cts')) {
      results.get(path).blockers.push('CommonJS sources are unsupported with --bundler');
      return false;
    }
    if ((/\.m?ts$/.test(path) || (project && path.endsWith('.cts'))) &&
        !/\.d\.[cm]?ts$/.test(path)) return true;
    results.get(path).blockers.push(/\.[jt]sx$/.test(path) ? 'JSX source is not supported'
      : project ? 'expected a .ts, .cts or .mts implementation source' : 'expected a .ts or .mts implementation source');
    return false;
  });

  let routes = {};
  const dependencyErrors = new Set();
  const invalidDeclarations = new Set();
  function report(diagnostic) {
    const {fileName, startPosition: pos, code, text} = diagnostic;
    const result = fileName?.startsWith(ROOT) && results.get(fileName.slice(ROOT.length));
    if (!result && probeDependencies) {
      // An ambient type conflict in an optional dependency must not prevent
      // drafting independent modules. The selected set gets a strict rescan.
      if (fileName?.startsWith(ROOT + 'node_modules/'))
        invalidDeclarations.add(fileName.slice(ROOT.length));
      if (dependencyErrors.size < 10) dependencyErrors.add('TS' + code + ': ' + text);
      return;
    }
    if (!result) throw Error('TS' + code + ': ' + text);
    result.blockers.push('line ' + ((pos?.line ?? 0) + 1) + ': TS' + code + ': ' + text);
  }

  if (supported.length) {
    const api = new API();
    try {
      if (project) normalizePaths(api, supported, results, aliases, bundler, options.paths ?? {}, sourceModule);
      const files = supported.map(({path, text}) => [ROOT + path, text]);
      const installed = Object.entries(npmFiles).map(([path, text]) => [ROOT + path, text]);
      const snap = api.createSnapshot({
        fileSystem: createFileSystemWithLib([...files, ...installed, [ROOT + 'package.json', JSON.stringify({type: packageType})]]),
        createPrograms: [{rootFiles: files.map(([path]) => path), compilerOptions: {
          ...(options.jsx ? {jsx: JsxEmit.ReactJSX, allowJs: true, checkJs: true} : {}),
          strict: true, noUncheckedIndexedAccess: checkedIndexes,
          ...(options.libs?.length ? {lib: options.libs.map(name => 'lib.' + name + '.d.ts')} : {}),
          types: options.nodeTypes !== false && npmFiles['node_modules/@types/node/package.json'] ? ['node'] : [],
          typeRoots: [ROOT + 'node_modules/@types'], rootDir: ROOT,
          declaration: true, emitDeclarationOnly: !project,
          target: ScriptTarget.ES2022, module: bundler ? ModuleKind[sourceModule] : ModuleKind.NodeNext,
          moduleResolution: bundler ? ModuleResolutionKind.Bundler : ModuleResolutionKind.NodeNext,
        }}],
      });
      const [program] = snap.operation.createdPrograms;
      const syntax = [...program.getSyntacticDiagnostics()];
      const broken = new Set(syntax.map(d => d.fileName));
      for (const {path, text} of supported) {
        const sf = program.getSourceFile(ROOT + path);
        const result = results.get(path);
        if (sf.text !== text) result.blockers.push('source text cannot be preserved exactly');
        if (!broken.has(ROOT + path)) inspect(sf, result, project);
      }
      // Preserve the original import for the source checker. Bind the emitted
      // s0ma use to the named declaration behind a local default export.
      if (options.jsx) for (const result of results.values()) {
        for (const ref of result.imports) {
          if (ref.symbol !== 'default' || !ref.from.startsWith('.')) continue;
          const file = posix.join(posix.dirname(result.path), ref.from);
          const provider = ['tsx', 'jsx'].map(ext => results.get(file.replace(/\.js$/, '.' + ext)))
            .find(item => item?.defaultExport);
          if (provider) {
            ref.symbol = provider.defaultExport;
            (result.defaultBindings ??= {})[ref.from] = ref.symbol;
          } else result.blockers.push('unresolved default export: ' + ref.from);
        }
      }
      const output = program.emitToString();
      for (const diagnostic of [...program.getProgramDiagnostics(), ...program.getGlobalDiagnostics(),
        ...syntax, ...program.getSemanticDiagnostics(), ...output.diagnostics]) report(diagnostic);
      if (probeDependencies && bundler && options.projectTypes && invalidDeclarations.size)
        routes = packageTypes(program, results, options.projectTypes, npmFiles, invalidDeclarations);
      if (options.directTypes) directTypes(program, results, bundler);
      const emitted = new Map([...output.outputFiles].map(([path, data]) => [path, data.text]));
      for (const {path} of supported) {
        const result = results.get(path);
        const declaration = emitted.get(ROOT + path.replace(/\.([cm]?)(?:ts|[jt]sx)$/, '.d.$1ts'));
        if (declaration === undefined) result.blockers.push('no declaration output');
        else result.api = declaration;
        if (result.barrel) {
          const sf = program.getSourceFile(ROOT + path);
          const checker = program.project.checker;
          result.exports = checker.getExportsOfModule(checker.getSymbolAtLocation(sf)).map(s => s.name);
          result.js = emitted.get(ROOT + path.replace(/\.([cm]?)(?:ts|[jt]sx)$/, '.$1js'));
          if (result.js === undefined) result.blockers.push('no barrel output');
        }
      }
    } finally {
      api.close();
    }
  }
  for (const result of results.values()) result.blockers = [...new Set(result.blockers)];
  console.log(JSON.stringify({files: [...results.values()], dependencyErrors: [...dependencyErrors],
    invalidDeclarations: [...invalidDeclarations], ...routes}));
}
