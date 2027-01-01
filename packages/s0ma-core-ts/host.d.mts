// Declarations for the offline build host in host.mjs.
import type { Callable } from './dispatch.mjs';
import type { Inspector } from './inspect.mjs';

export type CallableKind = 'FUNCTION' | 'SERVICE' | 'ADAPTER' | 'TEST' | 'GANGLION';
export type ComponentKind = CallableKind | 'EXCEPTION' | 'MODEL' | 'CONSTANT';

export interface ModuleEntry {
  name: string;
  role: 'source' | 'test';
  source: string;
  source_hash: string;
  source_map: string;
  ir: string;
  output: string;
  output_hash: string;
  [key: string]: unknown;
}

export interface IRComponent {
  canonical_id: string;
  kind?: ComponentKind | null;
  /** Names the kind, in any letter case, when `kind` is absent. */
  declaration_type?: unknown;
  [key: string]: unknown;
}

export interface IRNames {
  value?: string[] | null;
  [key: string]: unknown;
}

export interface ModuleIR {
  schema_version: '3.0.0';
  module: { name: string; [key: string]: unknown };
  components: IRComponent[];
  exports: IRNames;
  imports: { uses: IRNames; [key: string]: unknown };
  [key: string]: unknown;
}

export interface VerifiedModule {
  entry: ModuleEntry;
  doc: ModuleIR;
}

export interface VerifiedBuild {
  /** Dependencies first, then by name. */
  byName: Map<string, VerifiedModule>;
  inspect: Inspector;
}

/** Narrow on `kind`. Callable signatures are not known to the host. */
export type Registration =
  | { kind: 'MODEL'; value: undefined }
  | { kind: 'EXCEPTION'; value: new (message?: string) => Error }
  | { kind: 'CONSTANT'; value: unknown }
  | { kind: CallableKind; value: Callable };

export interface StartOptions {
  /** Also load test modules. Off by default. */
  tests?: boolean;
  /** Build directory URL. Defaults to the directory of host.mjs. */
  root?: URL;
}

export interface RunningBuild {
  /** Registrations by canonical id, `module::name`. */
  registry: Map<string, Registration>;
  inspect: Inspector;
}

/**
 * Verify the build records without running application code; throws on drift.
 * `root` is a directory URL, so it must end with a slash.
 */
export function verify(root?: URL): VerifiedBuild;

/** Verify the build, then import its modules and collect their registrations. */
export function start(options?: StartOptions): Promise<RunningBuild>;
