// Declarations for the function boundary dispatcher in dispatch.mjs.

export type Callable = (...args: never[]) => unknown;

export interface SignalBase<F extends Callable> {
  readonly part: string;
  /** Frozen before any watcher runs. */
  readonly args: Readonly<Parameters<F>>;
  /** Wall-clock seconds. */
  readonly startedAt: number;
  /** Wall-clock seconds. */
  readonly endedAt: number;
  readonly durationNs: number;
}

export interface ReturnedSignal<F extends Callable> extends SignalBase<F> {
  readonly threw: false;
  /**
   * The awaited value for functions declared `async`. A plain function that
   * returns a Promise is judged at return, with that Promise as the result.
   * The type system cannot tell the two apart, so both are possible here.
   */
  readonly result: ReturnType<F> | Awaited<ReturnType<F>>;
  readonly exception: null;
}

export interface ThrownSignal<F extends Callable> extends SignalBase<F> {
  readonly threw: true;
  readonly result: null;
  /** Any thrown value, including null. */
  readonly exception: unknown;
}

/** One completed call. Narrow on `threw`, not on `exception`. */
export type Signal<F extends Callable> = ReturnedSignal<F> | ThrownSignal<F>;

export interface VerdictRecord {
  readonly held: boolean;
  readonly reason?: string | null;
  readonly details?: object | null;
  /** Thenables are faults. */
  readonly then?: never;
}

/** Synchronous only. Returning nothing means the verdict is held. */
export type Verdict = boolean | VerdictRecord | null | undefined | void;

export interface Watcher<F extends Callable> {
  readonly name: string;
  /** True fails the call on a breach or fault; false only reports it. */
  readonly watches: boolean;
  readonly evaluate: (signal: Signal<F>) => Verdict;
}

export interface AnomalyDetails {
  readonly source: 'ganglion';
  readonly watched: boolean;
  readonly outcome: 'breach' | 'fault';
  readonly verdict: object;
}

export interface Anomaly {
  readonly type: 'NOCICEPTION';
  readonly severity: 'ERROR' | 'WARNING';
  readonly part: string;
  readonly watcher: string;
  readonly reason: string;
  readonly details: AnomalyDetails;
}

/** When the call itself threw, `cause` holds the original thrown value. */
export class ContractViolationError extends Error {}

/**
 * Receive every anomaly. Returns a function that unsubscribes.
 * The callback's return value is ignored, but a rejected Promise is reported.
 */
export function subscribe(callback: (anomaly: Anomaly) => unknown): () => void;

/**
 * Wrap `fn` so that each call is judged by `watchers`, in array order.
 * `part` must have the form `module::name`. The call signature is preserved;
 * own properties attached to `fn` are not copied to the wrapper.
 */
export function observed<T extends Callable>(
  part: string,
  fn: T,
  watchers: readonly Watcher<NoInfer<T>>[],
): T;
