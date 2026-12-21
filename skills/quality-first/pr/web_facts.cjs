'use strict';

// No project file names, config, module resolution, linking, or evaluation.
const fs = require('node:fs');
const vm = require('node:vm');
const { stripTypeScriptTypes } = require('node:module');
const path = require('node:path');
const compiler = process.argv[2];
if (compiler && (!path.isAbsolute(compiler) || path.basename(compiler) !== 'typescript.js')) {
  process.exit(2);
}
const ts = compiler ? require(compiler) : null;

function syntax(lang, text) {
  if (lang.endsWith('x')) {
    return { gap: 'WEB_COMPILER_REQUIRED' };
  }
  if (lang.endsWith('ts')) {
    if (!stripTypeScriptTypes) {
      return { gap: 'WEB_COMPILER_REQUIRED' };
    }
    text = stripTypeScriptTypes(text, { mode: 'transform' });
  }
  if (lang === 'cjs' || lang === 'cts') {
    vm.compileFunction(text);
  } else {
    new vm.SourceTextModule(text);
  }
  return { engine: 'node-syntax' };
}

function isWrite(node) {
  const parent = node.parent;
  const kind = ts.SyntaxKind;
  if (ts.isBinaryExpression(parent) && parent.left === node) {
    const op = parent.operatorToken.kind;
    return op >= kind.FirstAssignment && op <= kind.LastAssignment;
  }
  return ts.isDeleteExpression(parent) || ts.isPostfixUnaryExpression(parent) ||
    (ts.isPrefixUnaryExpression(parent) &&
      [kind.PlusPlusToken, kind.MinusMinusToken].includes(parent.operator));
}

function parse(lang, text) {
  const file = ts.createSourceFile(`input.${lang}`, text, ts.ScriptTarget.Latest, true);
  const line = pos => file.getLineAndCharacterOfPosition(pos).line;
  if (file.parseDiagnostics.length) {
    return { gap: 'PARSE_GAP', offset: line(file.parseDiagnostics[0].start ?? 0) };
  }
  const imports = [];
  const fields = [];
  function visit(node) {
    if (ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) {
      const spec = node.moduleSpecifier;
      if (spec && ts.isStringLiteral(spec) && spec.text.startsWith('.')) {
        imports.push([spec.text, line(node.getStart(file))]);
      }
    } else if (ts.isPropertyAccessExpression(node) || ts.isElementAccessExpression(node)) {
      const owner = ts.skipOuterExpressions(node.expression);
      const key = node.name || node.argumentExpression;
      if (node.name || ts.isStringLiteralLike(key)) {
        const receiver = ts.isIdentifier(owner) ? owner.text :
          owner.kind === ts.SyntaxKind.ThisKeyword ? 'this' : '';
        fields.push([receiver, key.text, isWrite(node), line(node.getStart(file))]);
      }
    }
    ts.forEachChild(node, visit);
  }
  visit(file);
  return { engine: 'typescript-ast', imports, fields };
}

function analyze([lang, text]) {
  if (!/^(?:[cm]?[jt]s|[jt]sx)$/.test(lang)) {
    return { gap: 'WEB_COMPILER_REQUIRED' };
  }
  try {
    return ts ? parse(lang, text) : syntax(lang, text);
  } catch (error) {
    // Parser messages can include the source itself. Only report fixed categories.
    if (error instanceof SyntaxError || error.code === 'ERR_INVALID_TYPESCRIPT_SYNTAX') {
      return { gap: 'PARSE_GAP' };
    }
    return { gap: 'WEB_NATIVE_UNAVAILABLE' };
  }
}

const scripts = JSON.parse(fs.readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify(scripts.map(analyze)));
