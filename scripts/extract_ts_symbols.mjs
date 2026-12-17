#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const repoRoot = path.resolve(path.dirname(__filename), "..");
const webSrc = path.join(repoRoot, "apps", "web", "src");
const requireFromWeb = createRequire(path.join(repoRoot, "apps", "web", "package.json"));
const ts = requireFromWeb("typescript");

function walk(dir) {
  const out = [];
  if (!fs.existsSync(dir)) return out;
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      out.push(...walk(full));
    } else if (/\.(ts|tsx)$/.test(entry.name) && !entry.name.endsWith(".d.ts")) {
      out.push(full);
    }
  }
  return out.sort();
}

function lineRange(sourceFile, node) {
  const start = sourceFile.getLineAndCharacterOfPosition(node.getStart(sourceFile)).line + 1;
  const end = sourceFile.getLineAndCharacterOfPosition(node.getEnd()).line + 1;
  return [start, end];
}

function hasExportModifier(node) {
  return Boolean(node.modifiers?.some((m) => m.kind === ts.SyntaxKind.ExportKeyword));
}

function extractFile(filePath) {
  const text = fs.readFileSync(filePath, "utf8");
  const scriptKind = filePath.endsWith(".tsx") ? ts.ScriptKind.TSX : ts.ScriptKind.TS;
  const sf = ts.createSourceFile(filePath, text, ts.ScriptTarget.Latest, true, scriptKind);
  const relPath = path.relative(repoRoot, filePath).replace(/\\/g, "/");
  const linesCount = text.split(/\r?\n/).length;

  const symbols = [];
  const imports = [];
  let nextRoute = null;

  const normalizedPage = relPath.match(/^apps\/web\/src\/app(?:\/(.*))?\/page\.tsx$/);
  if (normalizedPage) {
    nextRoute = "/" + (normalizedPage[1] || "");
  }

  for (const stmt of sf.statements) {
    if (ts.isImportDeclaration(stmt) && ts.isStringLiteral(stmt.moduleSpecifier)) {
      imports.push(stmt.moduleSpecifier.text);
      continue;
    }

    if (ts.isFunctionDeclaration(stmt) && stmt.name) {
      const [startLine, endLine] = lineRange(sf, stmt);
      const params = stmt.parameters.map((p) => p.name.getText(sf)).join(", ");
      symbols.push({
        kind: /^[A-Z]/.test(stmt.name.text) ? "component_or_fn" : "function",
        name: stmt.name.text,
        signature: `${stmt.name.text}(${params})`,
        exported: hasExportModifier(stmt),
        start_line: startLine,
        end_line: endLine,
      });
      continue;
    }

    if (ts.isInterfaceDeclaration(stmt) || ts.isTypeAliasDeclaration(stmt)) {
      const [startLine, endLine] = lineRange(sf, stmt);
      symbols.push({
        kind: ts.isInterfaceDeclaration(stmt) ? "interface" : "type",
        name: stmt.name.text,
        signature: `${ts.isInterfaceDeclaration(stmt) ? "interface" : "type"} ${stmt.name.text}`,
        exported: hasExportModifier(stmt),
        start_line: startLine,
        end_line: endLine,
      });
      continue;
    }

    if (ts.isClassDeclaration(stmt) && stmt.name) {
      const [startLine, endLine] = lineRange(sf, stmt);
      symbols.push({
        kind: "class",
        name: stmt.name.text,
        signature: `class ${stmt.name.text}`,
        exported: hasExportModifier(stmt),
        start_line: startLine,
        end_line: endLine,
      });
      continue;
    }

    if (ts.isVariableStatement(stmt)) {
      const exported = hasExportModifier(stmt);
      for (const decl of stmt.declarationList.declarations) {
        if (!ts.isIdentifier(decl.name)) continue;
        const name = decl.name.text;
        const [startLine, endLine] = lineRange(sf, stmt);
        const init = decl.initializer;
        if (init && ts.isObjectLiteralExpression(init) && exported) {
          const propMethods = init.properties
            .map((prop) => {
              if ((ts.isMethodDeclaration(prop) || ts.isPropertyAssignment(prop)) && prop.name) {
                const [ms, me] = lineRange(sf, prop);
                return {
                  kind: "method",
                  name: `${name}.${prop.name.getText(sf)}`,
                  signature: `${name}.${prop.name.getText(sf)}()`,
                  exported: true,
                  start_line: ms,
                  end_line: me,
                };
              }
              return null;
            })
            .filter(Boolean);
          symbols.push({
            kind: "const_object",
            name,
            signature: `const ${name}`,
            exported,
            start_line: startLine,
            end_line: endLine,
          });
          symbols.push(...propMethods);
        } else if (exported || (init && (ts.isArrowFunction(init) || ts.isFunctionExpression(init)))) {
          symbols.push({
            kind: "const",
            name,
            signature: `const ${name}`,
            exported,
            start_line: startLine,
            end_line: endLine,
          });
        }
      }
    }
  }

  return {
    path: relPath,
    language: "typescript",
    lines: linesCount,
    next_route: nextRoute,
    imports,
    symbols,
  };
}

const files = walk(webSrc)
  .map(extractFile)
  .sort((a, b) => (a.path < b.path ? -1 : a.path > b.path ? 1 : 0));
process.stdout.write(JSON.stringify({ files }, null, 2));
