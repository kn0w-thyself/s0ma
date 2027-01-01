// Explicit execution only. Keep the preflight implementation outside the build.
import { createHash } from 'node:crypto';
import { readFileSync, writeFileSync } from 'node:fs';
import { test } from 'node:test';
// Both packages are installed under the same trusted prefix. The source tree
// has a different layout, selected by the Python toolchain before execution.
const { start, verify } = await import(process.env.S0MA_TS_HOST ?? 's0ma-core-ts-local');

const [, , operation, location, expected, receipt, example] = process.argv;
const root = new URL(location);
const manifest = new URL('build.s0ma.json', root);
const digest = path => 'sha256:' + createHash('sha256').update(readFileSync(path)).digest('hex');
const checkBuild = () => {
  if (digest(manifest) !== expected) throw Error('Build changed during execution');
};

checkBuild();
const { byName } = verify(root);
const evidence = {
  schema: 's0ma-node-execution@1-experiment', operation, build: expected,
  host: {
    runtime: 'node', version: process.version, platform: process.platform,
    arch: process.arch, executable: digest(process.execPath),
  },
  dispatch: process.env.S0MA_DISPATCH_GANGLIA !== '0',
  verification: process.env.S0MA_VERIFY_CONTRACTS !== '0',
};
const done = fields => {
  checkBuild();
  verify(root);
  writeFileSync(receipt, JSON.stringify({ ...evidence, ...fields }), {flag: 'wx'});
};

if (operation === 'example') {
  const [owner, name, ...extra] = example.split('::');
  const entry = byName.get(owner);
  if (extra.length || !entry?.doc.examples.some(item => item.name === name)) {
    throw Error('Unknown example. Choose module::example from this build.');
  }
  await import(new URL(owner + '.example.' + name + '.mjs', root));
  done({ example });
} else if (operation === 'test') {
  const { registry } = await start({ root, tests: true });
  const cases = [...registry].filter(([, item]) => item.kind === 'TEST');
  if (!cases.length) throw Error('No tests registered in this build');
  for (const [id, { value }] of cases) {
    await test(id, async () => { await value(); });
  }
  // The parent requires both a full receipt and a successful node:test exit.
  done({ tests: cases.map(([id]) => id) });
} else if (operation === 'verify-host') {
  if (!evidence.dispatch || !evidence.verification)
    throw Error('Host verification requires contract checks and ganglion dispatch');
  const { registry } = await start({ root });
  const modules = [...byName].filter(([, value]) => value.entry.role === 'source');
  done({ modules: modules.map(([id]) => id), registrations: [...registry.keys()].sort() });
} else {
  throw Error('Unknown execution request');
}
