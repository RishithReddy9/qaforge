// Parse generated source using QAForge's TypeScript compiler, without executing workspace code.
const fs = require("node:fs");
const path = require("node:path").posix;
const payload = JSON.parse(fs.readFileSync(0, "utf8"));
const ts = require(payload.compiler);
const source = ts.createSourceFile(payload.filename, payload.code, ts.ScriptTarget.Latest, true);
const issues = source.parseDiagnostics.map((diagnostic) => ts.flattenDiagnosticMessageText(diagnostic.messageText, " "));
const allowed = new Set(payload.imports);
const existing = new Set(payload.existing);
const restricted = new Set(["process", "globalThis", "eval", "Function", "fetch", "XMLHttpRequest", "WebSocket", "Deno", "Bun"]);

function checkImport(value) {
  if (allowed.has(value)) return;
  if (value.startsWith("./") || value.startsWith("../")) {
    const target = path.normalize(path.join(path.dirname(payload.filename), value));
    if (!target.startsWith("../") && !target.startsWith("/") &&
        ["", ".ts", ".tsx", ".js", ".jsx", "/index.ts", "/index.js"].some((ext) => existing.has(target + ext))) return;
  }
  issues.push(`Import not allowed: ${value}`);
}

function visit(node) {
  if ((ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) && node.moduleSpecifier) {
    if (ts.isStringLiteral(node.moduleSpecifier)) checkImport(node.moduleSpecifier.text);
    else issues.push("Import must name a known workspace module");
  }
  if (ts.isImportEqualsDeclaration(node) || node.kind === ts.SyntaxKind.ImportKeyword) issues.push("Dynamic or CommonJS imports are not allowed");
  if (ts.isIdentifier(node) && node.text === "require") {
    const call = node.parent;
    if (call && ts.isCallExpression(call) && call.expression === node && call.arguments.length === 1 && ts.isStringLiteral(call.arguments[0])) {
      checkImport(call.arguments[0].text);
    } else {
      issues.push("CommonJS imports must name an allowed module literally");
    }
  }
  if (ts.isIdentifier(node) && restricted.has(node.text)) issues.push(`Restricted identifier: ${node.text}`);
  if ((ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node)) && /^(?:https?:|file:|wss?:|\/\/)/i.test(node.text)) {
    issues.push("Use a relative URL with the repository's configured app fixture");
  }
  ts.forEachChild(node, visit);
}

visit(source);
process.stdout.write(JSON.stringify({ compiled: source.parseDiagnostics.length === 0, issues: [...new Set(issues)] }));
