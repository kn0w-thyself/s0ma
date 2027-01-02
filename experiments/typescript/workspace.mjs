// Decode only supplied pnpm metadata, outside the project. No loader, hooks
// or pnpm executable participate in the conversion.
import { readFileSync } from 'node:fs';
import { parseDocument } from 'yaml';

function decode(text, label) {
  const doc = parseDocument(text, {strict: true, uniqueKeys: true, prettyErrors: false});
  const problem = doc.errors[0] ?? doc.warnings[0];
  if (problem) throw Error(label + ': ' + problem.message);
  const value = doc.toJS({maxAliasCount: 0});
  if (!value || typeof value !== 'object' || Array.isArray(value))
    throw Error('Expected a mapping in ' + label);
  return value;
}

try {
  const [config, lock] = JSON.parse(readFileSync(0, 'utf8'));
  const {packages, nodeLinker, virtualStoreDirMaxLength: storeLimit} = decode(config, 'pnpm-workspace.yaml');
  if (![undefined, 'hoisted', 'isolated'].includes(nodeLinker))
    throw Error('Expected a hoisted or isolated pnpm workspace');
  const data = decode(lock, 'pnpm-lock.yaml');
  if (data.lockfileVersion !== '9.0') throw Error('Expected pnpm lockfile version 9.0');
  console.log(JSON.stringify({storeLimit, linker: nodeLinker ?? 'isolated', patterns: packages, members: data.importers,
    registry: data.packages, snapshots: data.snapshots}));
} catch (error) {
  console.error(error.message);
  process.exitCode = 1;
}
