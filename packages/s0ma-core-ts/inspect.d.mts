// Declarations for the self-context inspector in inspect.mjs.
// Field names follow self_context.json.

export interface ContextEdge {
  readonly target?: string;
  readonly relation?: string | null;
  readonly authored?: boolean | null;
  readonly [key: string]: unknown;
}

export interface ContextComponent {
  readonly id: string;
  readonly module?: string;
  readonly layer?: string;
  readonly kind?: string;
  readonly dependencies?: readonly string[];
  readonly edges?: readonly ContextEdge[];
  readonly [key: string]: unknown;
}

export interface ContextSourceIr {
  readonly path?: string | null;
  readonly sha256?: string | null;
  readonly [key: string]: unknown;
}

/** An already verified self_context.json object. */
export interface SelfContext {
  readonly schema?: string | null;
  readonly provenance?: { readonly [key: string]: unknown } | null;
  readonly components?: readonly ContextComponent[] | null;
  readonly source_ir?: readonly ContextSourceIr[] | null;
  readonly build_health?: unknown;
  readonly layer_rules?: unknown;
  readonly [key: string]: unknown;
}

export interface DescribeBase {
  ok: true;
  command: 'describe';
  schema: string | null;
  roles?: unknown[];
  component_count: number;
  module_count: number;
  source_ir_count: number;
  component_count_by_layer: Record<string, number>;
  component_count_by_kind: Record<string, number>;
  build_health: unknown;
  layer_rules?: Record<string, unknown>;
}

export interface FullDescribeAnswer extends DescribeBase {
  modules_by_layer: Record<string, string[]>;
}

/** Returned when module names would exceed the size budget. */
export interface CompactDescribeAnswer extends DescribeBase {
  module_count_by_layer: Record<string, number>;
  modules_omitted: number;
}

export type DescribeAnswer = FullDescribeAnswer | CompactDescribeAnswer;

export interface SourceIrAnswer {
  ok: true;
  command: 'source_ir';
  source_ir_count: number;
  source_ir: { path: string | null; sha256: string | null }[];
}

export interface ComponentListing {
  ok: true;
  command: 'components';
  component_count: number;
  /** Bare component names by module. */
  components: Record<string, string[]>;
}

export interface LayerComponentsAnswer extends ComponentListing {
  layer: string;
}

export interface ModuleComponentsAnswer extends ComponentListing {
  module: string;
  layers: string[];
}

export type ComponentsAnswer = LayerComponentsAnswer | ModuleComponentsAnswer;

/** Present when the query named a provided operation, not a component. */
export interface ResolvedOperation {
  query: string;
  operation: string;
  note: string;
}

export interface ComponentAnswer {
  ok: true;
  command: 'component';
  /** The whole component; the other named commands return only its id. */
  component: ContextComponent;
  resolved?: ResolvedOperation;
}

export interface DependenciesAnswer {
  ok: true;
  command: 'dependencies';
  component: string;
  dependencies: readonly string[] | undefined;
  edges: readonly ContextEdge[];
  resolved?: ResolvedOperation;
}

export interface DependentRecord {
  id: string;
  relation: string | null;
  authored: boolean | null;
  /** The authored spelling, when it differs from the id reached. */
  declared_as?: string;
}

export interface DependentsAnswer {
  ok: true;
  command: 'dependents';
  component: string;
  dependents: DependentRecord[];
  dependent_count: number;
  resolved?: ResolvedOperation;
}

export interface ImpactAnswer {
  ok: true;
  command: 'impact';
  component: string;
  direct_dependents: string[];
  transitive_dependents: string[];
  total_affected_count: number;
  max_dependency_depth: number;
  affected_layers: string[];
  resolved?: ResolvedOperation;
}

export interface CommandError {
  code: 'INVALID_SELF_INSPECT_COMMAND' | 'SCOPE_NOT_FOUND';
  message: string;
}

export interface LookupError {
  code: 'AMBIGUOUS_COMPONENT' | 'COMPONENT_NOT_FOUND';
  candidates: string[];
  message: string;
}

export interface InspectFailure {
  ok: false;
  error: CommandError | LookupError;
}

export type InspectSuccess =
  | DescribeAnswer
  | SourceIrAnswer
  | ComponentsAnswer
  | ComponentAnswer
  | DependenciesAnswer
  | DependentsAnswer
  | ImpactAnswer;

export type InspectAnswer = InspectSuccess | InspectFailure;

/** Each answer is a fresh clone. Invalid commands are answers, not exceptions. */
export type Inspector = (query: string) => InspectAnswer;

/** Takes a snapshot, so later changes to `context` have no effect. */
export function createInspector(context: SelfContext): Inspector;
