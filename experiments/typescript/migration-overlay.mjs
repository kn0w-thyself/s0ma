// Vite plugin for running an existing Vitest suite against an incremental draft.
// Use it in a disposable test copy, after s0ma verify and verify-host:
//   plugins: [migrationOverlay("/path/to/app", "/path/to/draft")]
import { createHash } from "node:crypto";
import { lstatSync, readFileSync, realpathSync } from "node:fs";
import { join, resolve, sep } from "node:path";

const RECEIPT = "s0ma-migration.json";
const SCHEMA = "s0ma-typescript-incremental-migration@1-experiment";
const SOURCE = /(?<!\.d)\.(?:m?ts|tsx|jsx)$/;

function requireThat(condition, message) {
  if (!condition) throw new Error(`migration overlay: ${message}`);
}

// Ancestors may be links (such as /tmp on macOS). Vite reports real paths.
function directory(path) {
  const full = resolve(path);
  requireThat(lstatSync(full).isDirectory(), `expected a real directory: ${full}`);
  return realpathSync.native(full);
}

function locate(base, path) {
  const parts = typeof path === "string" ? path.split("/") : [];
  const safe = parts.length > 0 && !/[\\:?#\0]/.test(path) &&
    parts.every((part) => part !== "" && part !== "." && part !== "..");
  requireThat(safe, `unsafe path: ${JSON.stringify(path)}`);
  return join(base, ...parts);
}

// lstat reports a link as neither a file nor a directory.
function read(base, path) {
  const file = locate(base, path);
  const parts = path.split("/");
  for (let count = 1; count < parts.length; count += 1) {
    const parent = join(base, ...parts.slice(0, count));
    requireThat(lstatSync(parent).isDirectory(), `expected a real directory: ${parent}`);
  }
  requireThat(lstatSync(file).isFile(), `expected a regular file: ${file}`);
  return readFileSync(file);
}

function verify(base, path, expected) {
  const actual = `sha256:${createHash("sha256").update(read(base, path)).digest("hex")}`;
  requireThat(actual === expected, `hash mismatch: ${path}`);
}

function portable(path) {
  return path.split(sep).join("/");
}

export function migrationOverlay(root, draft, onRedirect) {
  const app = directory(root);
  // Windows runners may supply short paths (such as RUNNER~1) while
  // realpath.native returns the long path. Vite can use either spelling.
  const roots = new Set([app, resolve(root)]);
  const output = directory(draft);
  const receipt = JSON.parse(read(output, RECEIPT).toString("utf8"));
  requireThat(receipt?.schema === SCHEMA, "unsupported receipt schema");
  requireThat(receipt.applied === true, "the migration was not applied");
  requireThat(receipt.declarations_match === true, "the declarations do not match");
  requireThat(Array.isArray(receipt.files) && receipt.files.length > 0, "no selected files");
  requireThat(Array.isArray(receipt.compatibility), "no compatibility entries");

  const hashes = new Map();
  for (const entry of receipt.compatibility) {
    requireThat(!hashes.has(entry?.path), `duplicate entry: ${entry?.path}`);
    requireThat(typeof entry?.path === "string" && entry.path.startsWith("compat/"),
      "expected a compatibility path");
    verify(output, entry.path, entry.sha256);
    hashes.set(entry.path, entry.sha256);
  }

  const manifest = "compat/package.json";
  requireThat(hashes.has(manifest) && JSON.parse(read(output, manifest)).type === "module",
    "expected an ES module draft");

  // A facade can be unchanged even when the implementation behind it
  // has changed. Pin the verified build at startup, including dependencies
  // reached through a barrel with no generated implementation of its own.
  const build = JSON.parse(read(output, "build/build.s0ma.json"));
  requireThat(build?.schema === "s0ma-build-manifest@2-experiment" &&
    build.language === "typescript" && build.mode === "migration" &&
    Array.isArray(build.modules) && build.modules.length, "expected a TypeScript migration build");
  const implementations = new Map();
  for (const entry of build.modules) {
    requireThat(typeof entry?.name === "string" && !implementations.has(entry.name) &&
      entry.output === entry.name + ".mjs" && entry.source === "src/" + entry.name + ".s0ma" &&
      entry.output_hash === build.hashes?.[entry.output], "invalid module in the build manifest");
    const check = () => {
      verify(output, entry.source, entry.source_hash);
      verify(output, "build/" + entry.output, entry.output_hash);
    };
    check();
    implementations.set(entry.name, check);
  }

  const modules = new Map();
  for (const item of receipt.files) {
    locate(app, item?.path);
    const { path, sha256, compatibility, defaultExport } = item;
    requireThat(SOURCE.test(path), `unsupported source: ${path}`);
    const expected = "compat/" + path.replace(/(?:ts|[jt]sx)$/, "js");
    requireThat(compatibility === expected && hashes.has(compatibility),
      `unknown compatibility entry for ${path}`);
    requireThat(defaultExport == null || (typeof defaultExport === "string" && defaultExport),
      `invalid default export for ${path}`);
    requireThat(item.module === null || implementations.has(item.module),
      "missing implementation for " + path);
    const check = () => {
      implementations.get(item.module)?.();
      verify(app, path, sha256);
      verify(output, manifest, hashes.get(manifest));
      verify(output, compatibility, hashes.get(compatibility));
    };
    check();
    const target = JSON.stringify(portable(locate(output, compatibility)));
    const lines = [`export * from ${target};`];
    if (defaultExport) lines.push(`export { default } from ${target};`);
    for (const base of roots) {
      const id = portable(locate(base, path));
      requireThat(!modules.has(id), "duplicate source: " + path);
      modules.set(id, { path, check, code: lines.join("\n") + "\n" });
    }
  }

  return {
    name: "s0ma-migration-overlay",
    enforce: "pre",
    configResolved(config) {
      requireThat(directory(config.root) === app, "Vite root differs from the source project");
      const configured = resolve(config.root);
      if (!roots.has(configured)) {
        roots.add(configured);
        for (const module of [...modules.values()]) {
          modules.set(portable(locate(configured, module.path)), module);
        }
      }
    },
    load(id) {
      const [path, ...parts] = id.split("?");
      const query = parts.join("?");
      const module = modules.get(portable(path));
      // Do not intercept virtual modules, assets, workers or custom queries.
      if (!module || (query && !query.split("&").every(q => /^[tv]=[\w.-]+$/.test(q)))) return null;
      // Files can change in watch mode, so check again before redirecting.
      module.check();
      onRedirect?.(module.path);
      return module.code;
    },
  };
}
