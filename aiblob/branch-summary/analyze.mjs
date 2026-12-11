import ts from 'typescript';
import path from 'node:path';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const nodeTypes = path.dirname(path.dirname(require.resolve('@types/node/package.json')));
const K = ts.SyntaxKind;
const text = (n) => n?.getText() ?? '';
const oneLine = (s) => s.replace(/\s*\n\s*/g, ' ').trim();
const unwrap = (n) => (ts.isParenthesizedExpression(n) ? unwrap(n.expression) : n);
const words = (s) =>
  s
    .replace(/([a-z])([A-Z])/g, '$1 $2')
    .replace(/[-_]+/g, ' ')
    .toLowerCase();
const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);
const tail = (s) => s.split('.').at(-1);
const isFunction = (n) => ts.isFunctionLike(n) && !!n.body;
const sameBinding = (checker, n) =>
  ts.isShorthandPropertyAssignment(n.parent)
    ? checker.getShorthandAssignmentValueSymbol(n.parent)
    : checker.getSymbolAtLocation(n);

function walk(node, visit) {
  if (visit(node) !== false)
    ts.forEachChild(node, (child) => {
      walk(child, visit);
    });
}

function languageService(file) {
  const config =
    ts.findConfigFile(path.dirname(file), ts.sys.fileExists, 'tsconfig.json') ??
    ts.findConfigFile(path.dirname(file), ts.sys.fileExists, 'jsconfig.json');
  let options = {};
  if (config) {
    const read = ts.readConfigFile(config, ts.sys.readFile);
    if (read.error) throw Error(ts.flattenDiagnosticMessageText(read.error.messageText, '\n'));
    options = ts.parseJsonConfigFileContent(read.config, ts.sys, path.dirname(config)).options;
  }
  const host = {
    ...ts.sys,
    useCaseSensitiveFileNames: () => ts.sys.useCaseSensitiveFileNames,
    getCompilationSettings: () => ({
      target: ts.ScriptTarget.ES2022,
      module: ts.ModuleKind.NodeNext,
      moduleResolution: ts.ModuleResolutionKind.NodeNext,
      strict: true,
      typeRoots: [nodeTypes],
      types: ['node'],
      ...options,
      allowJs: true,
      checkJs: true,
      noEmit: true,
    }),
    getScriptFileNames: () => [file],
    getScriptVersion: () => '0',
    getScriptSnapshot: (name) => {
      const code = ts.sys.readFile(name);
      return code === undefined ? undefined : ts.ScriptSnapshot.fromString(code);
    },
    getDefaultLibFileName: ts.getDefaultLibFilePath,
  };
  return ts.createLanguageService(host);
}

function functionName(n) {
  if (n.name) return text(n.name);
  const p = n.parent;
  if (ts.isVariableDeclaration(p) || ts.isPropertyAssignment(p)) return text(p.name);
  if (ts.isBinaryExpression(p)) return text(p.left);
  if (ts.isCallExpression(p) || ts.isNewExpression(p)) {
    const event = p.arguments?.find(ts.isStringLiteral);
    return text(p.expression) + (event ? '(' + text(event) + ')' : '') + ' callback';
  }
  return 'callback';
}

function routeSelector(condition, checker) {
  // Factor a disjunction only when its arms constrain the same single field.
  // Otherwise keep whole alternatives together. Fall back to the original guard on unknown syntax.
  function parse(node) {
    const n = unwrap(node);
    if (ts.isIdentifier(n)) {
      const decl = checker.getSymbolAtLocation(n)?.valueDeclaration;
      const init = decl?.initializer;
      if (
        decl &&
        decl.parent.flags & ts.NodeFlags.Const &&
        init &&
        ts.isCallExpression(init) &&
        ts.isPropertyAccessExpression(init.expression) &&
        init.expression.name.text === 'match' &&
        tail(text(init.expression.expression)) === 'pathname' &&
        init.arguments[0]?.kind === K.RegularExpressionLiteral
      )
        return [{ pathname: text(init.arguments[0]) }];
    }
    if (!ts.isBinaryExpression(n)) return null;
    const op = n.operatorToken.kind;
    if (op === K.EqualsEqualsEqualsToken || op === K.EqualsEqualsToken) {
      for (const [left, right] of [
        [n.left, n.right],
        [n.right, n.left],
      ]) {
        if (!ts.isStringLiteral(right)) continue;
        if (ts.isPropertyAccessExpression(left) && left.name.text === 'method')
          return [{ method: text(right) }];
        if ((ts.isIdentifier(left) || ts.isPropertyAccessExpression(left)) && tail(text(left)) === 'pathname')
          return [{ pathname: text(right) }];
      }
      return null;
    }
    if (![K.AmpersandAmpersandToken, K.BarBarToken].includes(op)) return null;
    const a = parse(n.left),
      b = parse(n.right);
    if (!a || !b) return null;
    if (op === K.BarBarToken) {
      const key = Object.keys(a[0])[0];
      if (
        a.length === 1 &&
        b.length === 1 &&
        Object.keys(a[0]).length === 1 &&
        Object.keys(b[0]).length === 1 &&
        key in b[0]
      )
        return [{ [key]: a[0][key] + ' | ' + b[0][key] }];
      return [...a, ...b];
    }
    if (a.length * b.length > 12 || a.some((x) => b.some((y) => Object.keys(x).some((k) => k in y))))
      return null;
    return a.flatMap((x) => b.map((y) => ({ ...x, ...y })));
  }
  const arms = parse(condition);
  if (!arms?.every((a) => a.method && a.pathname)) return null;
  return arms.map((a) => 'route(method: ' + a.method + ', pathname: ' + a.pathname + ')').join(' | ');
}

function signature(n) {
  return functionName(n) + '(' + n.parameters.map((p) => oneLine(text(p))).join(', ') + ')';
}

function inferTypes(sf, checker) {
  const names = new Map(),
    arrays = new Map(),
    shapes = new Map(),
    written = new Map(),
    supplied = new Map();
  const sym = (n) => sameBinding(checker, n);
  const compilerType = (n) =>
    checker
      .typeToString(checker.getBaseTypeOfLiteralType(checker.getTypeAtLocation(n)), n)
      .replace(
        /http\.ServerResponse<http\.IncomingMessage> & \{ req: http\.IncomingMessage; \}/g,
        'ServerResponse',
      )
      .replace(/\bhttp\.IncomingMessage\b/g, 'IncomingMessage');
  const refined = new Map(),
    arraySources = new Map();
  function arraySource(n) {
    if (ts.isIdentifier(n)) return [sym(n)];
    if (
      ts.isCallExpression(n) &&
      ts.isPropertyAccessExpression(n.expression) &&
      ['sort', 'filter', 'slice'].includes(n.expression.name.text)
    )
      return arraySource(n.expression.expression);
    if (
      ts.isArrayLiteralExpression(n) &&
      n.elements.every((x) => ts.isSpreadElement(x) && ts.isIdentifier(x.expression))
    )
      return n.elements.map((x) => sym(x.expression));
    return [];
  }
  const add = (map, key, val) => {
    if (!key) return;
    if (!map.has(key)) map.set(key, new Set());
    map.get(key).add(val);
  };
  function guard(property, kind, node) {
    if (!property || !ts.isPropertyAccessExpression(property) || !ts.isIdentifier(property.expression))
      return;
    const id = sym(property.expression);
    if (!id) return;
    if (!shapes.has(id)) shapes.set(id, []);
    shapes.get(id).push({ field: property.name.text, kind, node });
  }
  walk(sf, (n) => {
    if (
      ts.isVariableDeclaration(n) &&
      ts.isIdentifier(n.name) &&
      n.initializer &&
      ts.isObjectLiteralExpression(n.initializer)
    )
      names.set(sym(n.name), {
        name: cap(n.name.text),
        shape: compilerType(n.name).replace(/; }$/, ' }').replaceAll('; ', ', '),
      });
    if (ts.isBinaryExpression(n) && n.operatorToken.kind === K.EqualsToken && ts.isIdentifier(n.left))
      add(written, sym(n.left), compilerType(n.right));
    if (ts.isCallExpression(n)) {
      const fn = n.expression;
      if (text(fn) === 'Number.isInteger' && n.arguments.length === 1) guard(n.arguments[0], 'number', n);
      if (ts.isPropertyAccessExpression(fn) && fn.name.text === 'push' && ts.isIdentifier(fn.expression))
        for (const arg of n.arguments)
          add(arrays, sym(fn.expression), ts.isIdentifier(arg) ? sym(arg) : null);
      const decl = checker.getResolvedSignature(n)?.declaration;
      if (decl?.getSourceFile() === sf)
        decl.parameters.forEach((param, i) => {
          if (ts.isIdentifier(param.name) && n.arguments[i])
            add(supplied, sym(param.name), compilerType(n.arguments[i]));
        });
    }
    if (
      ts.isBinaryExpression(n) &&
      [K.EqualsEqualsEqualsToken, K.EqualsEqualsToken].includes(n.operatorToken.kind)
    ) {
      for (const [left, right] of [
        [n.left, n.right],
        [n.right, n.left],
      ]) {
        if (!ts.isTypeOfExpression(left) || !ts.isStringLiteral(right)) continue;
        guard(left.expression, right.text, n);
      }
    }
  });
  walk(sf, (n) => {
    if (ts.isVariableDeclaration(n) && ts.isIdentifier(n.name) && n.initializer) {
      const v = n.initializer;
      if (
        ts.isConditionalExpression(v) &&
        ts.isBinaryExpression(v.condition) &&
        v.condition.operatorToken.kind === K.EqualsEqualsEqualsToken &&
        ts.isTypeOfExpression(v.condition.left) &&
        v.condition.right.text === 'string' &&
        ts.isStringLiteral(v.whenFalse) &&
        ts.isCallExpression(v.whenTrue) &&
        ts.isPropertyAccessExpression(v.whenTrue.expression) &&
        v.whenTrue.expression.name.text === 'trim' &&
        text(v.condition.left.expression).replaceAll('?.', '.') === text(v.whenTrue.expression.expression)
      )
        refined.set(sym(n.name), 'string');
      for (const source of arraySource(v)) add(arraySources, sym(n.name), source);
    }
    if (ts.isBinaryExpression(n) && n.operatorToken.kind === K.EqualsToken && ts.isIdentifier(n.left))
      for (const source of arraySource(n.right)) add(arraySources, sym(n.left), source);
  });
  for (const [id, alias] of names) {
    const fields = id.valueDeclaration.initializer.properties;
    if (
      fields.every(
        (p) => ts.isShorthandPropertyAssignment(p) || (ts.isPropertyAssignment(p) && ts.isIdentifier(p.name)),
      )
    ) {
      alias.shape =
        '{ ' +
        fields
          .map((p) => {
            const value = ts.isShorthandPropertyAssignment(p) ? p.name : p.initializer;
            return text(p.name) + ': ' + (refined.get(sym(value)) ?? compilerType(value));
          })
          .join(', ') +
        ' }';
    }
  }
  const element = new Map();
  for (const [id, items] of arrays) {
    const item = [...items][0];
    if (items.size === 1 && names.has(item)) element.set(id, names.get(item).name);
  }
  // An alias of an array and a filtered copy keep the same observed element shape.
  for (let size = -1; size !== element.size; ) {
    size = element.size;
    for (const [id, sources] of arraySources) {
      const types = new Set([...sources].map((s) => element.get(s)));
      if (!element.has(id) && types.size === 1 && !types.has(undefined)) element.set(id, [...types][0]);
    }
  }
  function type(n, scope) {
    const id = sym(n),
      alias = names.get(id);
    if (alias) return alias.name + ' = ' + alias.shape;
    if (element.has(id)) return element.get(id) + '[]';
    if (refined.has(id)) return refined.get(id);
    const parent = id?.valueDeclaration?.parent;
    if (
      parent &&
      isFunction(parent) &&
      ts.isCallExpression(parent.parent) &&
      ts.isPropertyAccessExpression(parent.parent.expression)
    ) {
      const method = parent.parent.expression.name.text,
        index = parent.parameters.indexOf(id.valueDeclaration);
      const types = new Set(arraySource(parent.parent.expression.expression).map((s) => element.get(s)));
      if (
        types.size === 1 &&
        !types.has(undefined) &&
        ((['filter', 'findIndex', 'every', 'map'].includes(method) && index === 0) ||
          (method === 'sort' && [0, 1].includes(index)) ||
          (method === 'reduce' && index === 1))
      )
        return [...types][0];
    }
    const t = compilerType(n);
    if (shapes.has(id) && ['any', 'unknown'].includes(t)) {
      const fields = new Map();
      for (const { field, kind, node } of shapes.get(id))
        if (node.pos >= scope.pos && node.end <= scope.end) add(fields, field, kind);
      if (fields.size)
        return (
          '{ ' + [...fields].map(([name, kinds]) => name + '?: ' + [...kinds].join(' | ')).join(', ') + ' }'
        );
    }
    if ((t === 'null' || t === 'undefined' || t === 'any') && written.has(id)) {
      const values = [...written.get(id)].filter((v) => !['any', 'unknown'].includes(v));
      if (id?.valueDeclaration?.initializer?.kind === K.NullKeyword) values.push('null');
      if (values.length) return [...new Set(values)].join(' | ');
    }
    if (t === 'any' && supplied.has(id)) {
      const values = [...supplied.get(id)].filter((v) => !['any', 'unknown', 'never'].includes(v));
      if (values.length) return values.join(' | ');
    }
    return t;
  }
  function awaitedType(call, node) {
    const declared = compilerType(node);
    if (!['any', 'unknown'].includes(declared)) return declared;
    const fn = checker.getResolvedSignature(call)?.declaration;
    if (!fn || fn.getSourceFile() !== sf || !fn.body || ts.isBlock(fn.body)) return declared;
    const promise = fn.body;
    if (!ts.isNewExpression(promise) || text(promise.expression) !== 'Promise') return declared;
    const executor = promise.arguments?.[0],
      resolve = executor?.parameters?.[0];
    if (!resolve || !ts.isIdentifier(resolve.name)) return declared;
    const values = new Set();
    walk(executor.body, (n) => {
      if (ts.isCallExpression(n) && sym(n.expression) === sym(resolve.name))
        values.add(n.arguments.length ? compilerType(n.arguments[0]) : 'undefined');
    });
    return values.size ? [...values].join(' | ') : declared;
  }
  return { type, compilerType, sym, awaitedType };
}

export function summarize(filename) {
  const file = path.resolve(filename),
    service = languageService(file);
  try {
    const program = service.getProgram(),
      sf = program.getSourceFile(file);
    if (!sf) throw Error('Cannot read ' + file);
    const errors = program.getSyntacticDiagnostics(sf);
    if (errors.length)
      throw Error(
        ts.formatDiagnosticsWithColorAndContext(errors, {
          getCurrentDirectory: ts.sys.getCurrentDirectory,
          getCanonicalFileName: (s) => s,
          getNewLine: () => '\n',
        }),
      );
    return summarizeFile(sf, program.getTypeChecker());
  } finally {
    service.dispose();
  }
}

function summarizeFile(sf, checker) {
  const { type, compilerType, sym, awaitedType } = inferTypes(sf, checker);
  const scopes = [],
    indexed = new Map(),
    alternatives = new Map();
  function add(node, owner, kind, title, roots, hint = '') {
    const start = node.getStart(sf),
      line = sf.getLineAndCharacterOfPosition(start).line + 1;
    const scope = {
      id: kind.toLowerCase() + '-' + line + '-' + start,
      parent: owner?.id,
      kind,
      title,
      hint,
      line,
      end: sf.getLineAndCharacterOfPosition(node.end - 1).line + 1,
      source: text(node),
      roots,
      node,
    };
    scopes.push(scope);
    indexed.set(node, scope);
    return scope;
  }
  const root = add(sf, null, 'Module', path.basename(sf.fileName), [sf]);
  function visit(n, owner) {
    if (isFunction(n)) {
      const scope = add(n, owner, 'Function', signature(n), [n.body]);
      n.parameters.forEach((p) => visit(p, scope));
      visit(n.body, scope);
      return;
    }
    if (ts.isIfStatement(n)) {
      const route = routeSelector(n.expression, checker);
      const scope = add(
        n,
        owner,
        route ? 'Route' : 'If',
        route ?? 'if (' + concise(n.expression) + ')',
        [n.thenStatement],
        route ? routeHint(n, route) : '',
      );
      visit(n.expression, scope);
      visit(n.thenStatement, scope);
      if (n.elseStatement) {
        const alt = add(n.elseStatement, owner, 'Else', 'else // ' + concise(n.expression), [
          n.elseStatement,
        ]);
        alternatives.set(n, alt);
        visit(n.elseStatement, alt);
      }
      return;
    }
    if (ts.isTryStatement(n)) {
      const attempt = add(n, owner, 'Try', 'try', [n.tryBlock]);
      visit(n.tryBlock, attempt);
      if (n.catchClause) {
        const clause = n.catchClause,
          c = add(
            clause,
            owner,
            'Catch',
            'catch' + (clause.variableDeclaration ? ' (' + text(clause.variableDeclaration) + ')' : ''),
            [clause.block],
          );
        visit(clause.block, c);
      }
      if (n.finallyBlock) {
        const f = add(n.finallyBlock, owner, 'Finally', 'finally', [n.finallyBlock]);
        visit(n.finallyBlock, f);
      }
      return;
    }
    if (ts.isConditionalExpression(n)) {
      const c = add(n, owner, 'Choice', 'if (' + concise(n.condition) + ')', [n.whenTrue, n.whenFalse]);
      ts.forEachChild(n, (child) => visit(child, c));
      return;
    }
    if (
      ts.isIterationStatement(n, false) ||
      ts.isSwitchStatement(n) ||
      ts.isCaseClause(n) ||
      ts.isDefaultClause(n)
    ) {
      const title = ts.isCaseClause(n)
        ? 'case ' + concise(n.expression)
        : ts.isDefaultClause(n)
          ? 'default'
          : ts.isSwitchStatement(n)
            ? 'switch (' + concise(n.expression) + ')'
            : ts.isDoStatement(n)
              ? 'do … while (' + concise(n.expression) + ')'
              : oneLine(text(n).slice(0, n.statement.getStart() - n.getStart())).trim();
      const block = n.statement ?? n.caseBlock;
      const scope = add(
        n,
        owner,
        'Branch',
        title || ts.SyntaxKind[n.kind],
        block ? [block] : [...n.statements],
      );
      ts.forEachChild(n, (child) => visit(child, scope));
      return;
    }
    ts.forEachChild(n, (child) => visit(child, owner));
  }
  function concise(n) {
    if (isFunction(n)) return '(' + n.parameters.map((p) => text(p.name)).join(', ') + ') ⇒ …';
    if (ts.isBlock(n)) return '{ … }';
    let out = '',
      last = n.getStart(sf);
    for (const child of n.getChildren(sf)) {
      out += sf.text.slice(last, child.getStart(sf)) + concise(child);
      last = child.end;
    }
    return oneLine(out + sf.text.slice(last, n.end));
  }
  function routeHint(n, route) {
    if (/^route\(method: (['"])POST\1,/.test(route)) {
      const created = new Set();
      walk(n.thenStatement, (statement) => {
        if (isFunction(statement)) return false;
        if (
          !ts.isReturnStatement(statement) ||
          !statement.expression ||
          !ts.isCallExpression(statement.expression)
        )
          return;
        const [, status, result] = statement.expression.arguments;
        if (
          status &&
          ts.isNumericLiteral(status) &&
          status.text === '201' &&
          result &&
          ts.isIdentifier(result)
        )
          created.add(result.text);
      });
      if (created.size === 1) return 'Create ' + [...created][0];
    }
    const match = /^route\(method: ['"](\w+)['"], pathname: ['"]([^'"]+)['"]\)$/.exec(route);
    if (!match) return '';
    const resource = match[2].split('/').filter(Boolean).at(-1);
    if (!resource) return 'Serve root';
    if (match[1] === 'GET') return 'Get ' + words(resource);
    if (match[1] === 'POST') return cap(words(resource));
    return '';
  }
  ts.forEachChild(sf, (n) => visit(n, root));

  function build(scope) {
    const variables = new Map(),
      rows = [],
      temporaries = new Set();
    function variable(n) {
      if (!ts.isIdentifier(n)) return;
      const id = sym(n),
        decl = id?.valueDeclaration;
      if (!decl || decl.getSourceFile() !== sf || namesFunction(decl)) return;
      if (![K.VariableDeclaration, K.Parameter, K.BindingElement].includes(decl.kind)) return;
      if (!variables.has(id))
        variables.set(id, {
          name: n.text,
          type: type(decl.name && ts.isIdentifier(decl.name) ? decl.name : n, scope.node),
        });
    }
    function namesFunction(d) {
      return isFunction(d) || (d.initializer && isFunction(d.initializer));
    }
    function collect(n) {
      if (isFunction(n)) return;
      if (ts.isIdentifier(n) && !(ts.isPropertyAccessExpression(n.parent) && n.parent.name === n))
        variable(n);
      ts.forEachChild(n, collect);
    }
    if (isFunction(scope.node)) scope.node.parameters.forEach((p) => collect(p));
    function visible(n) {
      if (isFunction(n)) return;
      if (ts.isIfStatement(n)) {
        collect(n.expression);
        const first = ts.isBlock(n.thenStatement) ? n.thenStatement.statements : [n.thenStatement];
        if (
          first.length === 1 &&
          (ts.isReturnStatement(first[0]) ||
            ts.isThrowStatement(first[0]) ||
            ts.isExpressionStatement(first[0]))
        )
          collect(first[0]);
        return;
      }
      if (ts.isTryStatement(n)) {
        if (n.tryBlock.statements.length === 1) visible(n.tryBlock.statements[0]);
        if (n.catchClause?.block.statements.length === 1) visible(n.catchClause.block.statements[0]);
        return;
      }
      if (ts.isSourceFile(n) || ts.isBlock(n)) {
        n.forEachChild(visible);
        return;
      }
      collect(n);
    }
    scope.roots.forEach(visible);
    if (scope.kind === 'If') collect(scope.node.expression);
    if (scope.kind === 'Choice') collect(scope.node.condition);
    if (scope.kind === 'Catch' && scope.node.variableDeclaration) collect(scope.node.variableDeclaration);
    const variableList = [...variables]
      .sort(([a], [b]) => {
        const rank = (symbol) => {
          const d = symbol.valueDeclaration;
          if (d.getStart() >= scope.node.getStart() && d.end <= scope.node.end) return 0;
          return ts.isParameter(d) ? 2 : 1;
        };
        return rank(a) - rank(b);
      })
      .map(([, v]) => v);
    const reserved = new Set([...variables.values()].map((v) => v.name));
    const put = (s, link, continuation = false) => rows.push({ s, link: link?.id, continuation });
    function unique(label) {
      let v = label,
        i = 1;
      while (reserved.has(v) || temporaries.has(v)) v = label + ++i;
      temporaries.add(v);
      return v;
    }
    function calls(n, prefix = '', target = '') {
      const call = ts.isAwaitExpression(n) ? n.expression : n;
      if (!ts.isCallExpression(call) && !ts.isNewExpression(call)) {
        put(prefix + concise(n) + (target ? ' → ' + target : ''));
        return;
      }
      const fn = checker.getResolvedSignature(call)?.declaration;
      const callback = call.arguments?.find(isFunction);
      const link = indexed.get(callback) ?? indexed.get(fn);
      // Hoist only direct argument calls with simple preceding operands. Otherwise leave
      // the expression intact, preserving receiver evaluation, short circuiting and side effects.
      const simpleHead =
        ts.isIdentifier(call.expression) ||
        (ts.isPropertyAccessExpression(call.expression) && ts.isIdentifier(call.expression.expression));
      const replacements = new Map();
      for (const arg of call.arguments ?? []) {
        if (!simpleHead || ts.isOptionalChain(call)) break;
        const inner = ts.isAwaitExpression(arg) ? arg.expression : arg;
        if (!ts.isCallExpression(inner) && !ts.isNewExpression(inner)) {
          if (
            ts.isIdentifier(arg) ||
            ts.isLiteralExpression(arg) ||
            [K.TrueKeyword, K.FalseKeyword, K.NullKeyword].includes(arg.kind)
          )
            continue;
          break;
        }
        const method = tail(text(inner.expression));
        const label = unique(
          /^read[A-Z]/.test(method) ? 'raw' + method.slice(4) : method.replace(/\W/g, '') + 'Result',
        );
        const t =
          ts.isAwaitExpression(arg) && ts.isCallExpression(inner)
            ? awaitedType(inner, arg)
            : compilerType(arg);
        calls(arg, '', label + ': ' + t);
        replacements.set(arg, label);
      }
      let expr = concise(n);
      // Replace argument nodes by span, including repeated expressions or callbacks.
      if (replacements.size) {
        const args = (call.arguments ?? []).map((arg) => replacements.get(arg) ?? concise(arg));
        expr =
          (ts.isAwaitExpression(n) ? 'await ' : '') +
          (ts.isNewExpression(call) ? 'new ' : '') +
          concise(call.expression) +
          '(' +
          args.join(', ') +
          ')';
      }
      put(prefix + expr + (target ? ' → ' + target : ''), link);
    }
    const callable = (n) => ts.isCallExpression(n) || ts.isAwaitExpression(n) || ts.isNewExpression(n);
    function expression(n, target = '') {
      if (isFunction(n)) {
        put('define ' + signature(n), indexed.get(n));
        return;
      }
      if (ts.isConditionalExpression(n)) {
        const brief =
          callable(n.whenTrue) && ts.isStringLiteral(n.whenFalse) && n.whenFalse.text === ''
            ? concise(n.whenTrue) + ' if ' + concise(n.condition)
            : concise(n);
        put(brief, indexed.get(n));
        return;
      }
      if (callable(n)) {
        calls(n, '', target);
        return;
      }
      if (ts.isBinaryExpression(n) && n.operatorToken.kind === K.EqualsToken && callable(n.right)) {
        calls(n.right, '', text(n.left));
        return;
      }
      if (
        !target ||
        ts.isBinaryExpression(n) ||
        ts.isPrefixUnaryExpression(n) ||
        ts.isPostfixUnaryExpression(n)
      )
        put((target ? target + ' = ' : '') + concise(n));
    }
    function emit(n) {
      if (ts.isSourceFile(n) || ts.isBlock(n) || ts.isCaseBlock(n)) {
        n.forEachChild(emit);
        return;
      }
      if (isFunction(n)) {
        put('define ' + signature(n), indexed.get(n));
        return;
      }
      if (ts.isIfStatement(n)) {
        const child = indexed.get(n);
        const branch = ts.isBlock(n.thenStatement) ? n.thenStatement.statements : [n.thenStatement];
        if (
          child.kind !== 'Route' &&
          branch.length === 1 &&
          !isFunction(branch[0]) &&
          (ts.isReturnStatement(branch[0]) ||
            ts.isThrowStatement(branch[0]) ||
            ts.isExpressionStatement(branch[0]))
        )
          put(child.title + ' ' + concise(branch[0]), child);
        else put(child.title, child);
        if (n.elseStatement) put('else', alternatives.get(n));
        return;
      }
      if (ts.isTryStatement(n)) {
        const simple = n.tryBlock.statements.length === 1 && !ts.isIfStatement(n.tryBlock.statements[0]);
        if (simple) emit(n.tryBlock);
        else put('try', indexed.get(n));
        if (n.catchClause) {
          const list = n.catchClause.block.statements;
          put(
            'catch' +
              (list.length === 1 && (ts.isThrowStatement(list[0]) || ts.isReturnStatement(list[0]))
                ? ': ' + concise(list[0])
                : ''),
            indexed.get(n.catchClause),
            simple,
          );
        }
        if (n.finallyBlock) put('finally', indexed.get(n.finallyBlock));
        return;
      }
      if (ts.isVariableStatement(n)) {
        for (const d of n.declarationList.declarations)
          if (d.initializer) expression(d.initializer, text(d.name));
      } else if (ts.isReturnStatement(n) || ts.isThrowStatement(n)) {
        const prefix = ts.isReturnStatement(n) ? 'return' : 'throw';
        if (!n.expression) put(prefix + ';');
        else if (callable(n.expression)) calls(n.expression, prefix + ' ');
        else put(prefix + ' ' + concise(n.expression));
      } else if (ts.isExpressionStatement(n)) expression(n.expression);
      else if (indexed.has(n)) put(indexed.get(n).title, indexed.get(n));
      else put(concise(n));
    }
    if (scope.kind === 'Choice') {
      put('then ' + concise(scope.roots[0]));
      put('else ' + concise(scope.roots[1]));
    } else
      for (const r of scope.roots) {
        if (ts.isExpression(r)) expression(r);
        else emit(r);
      }
    return {
      id: scope.id,
      parent: scope.parent,
      kind: scope.kind,
      title: scope.title,
      hint: scope.hint,
      line: scope.line,
      end: scope.end,
      source: scope.source,
      variables: variableList,
      rows,
    };
  }
  return scopes.map(build);
}
