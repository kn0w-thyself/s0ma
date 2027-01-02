// Experimental function boundary dispatcher, after ADR-018.
// Watchers run after each call; generator bodies are not supported here.
import { AsyncLocalStorage } from 'node:async_hooks';
import { types } from 'node:util';

// Read once at import, and on unless exactly '0'.
const dispatchEnabled = process.env.S0MA_DISPATCH_GANGLIA !== '0';
const verifyEnabled = process.env.S0MA_VERIFY_CONTRACTS !== '0';

// True while watchers run, so that parts they call run bare.
const watching = new AsyncLocalStorage();
const subscribers = new Set();

export class ContractViolationError extends Error {
  static {
    this.prototype.name = 'ContractViolationError';
  }
}

/** Receive every anomaly. Returns a function that unsubscribes. */
export function subscribe(callback) {
  if (typeof callback !== 'function') throw new TypeError('callback must be a function');
  // A fresh entry keeps two subscriptions of one callback independent.
  const entry = { callback };
  subscribers.add(entry);
  return () => {
    subscribers.delete(entry);
  };
}

function describe(error) {
  try {
    return String(error);
  } catch {
    return 'an unprintable value';
  }
}

function reportSubscriberFailure(error) {
  console.error(`s0ma.ganglia: anomaly subscriber failed: ${describe(error)}`);
}

function emit(anomaly) {
  for (const { callback } of [...subscribers]) {
    // A broken subscriber must not change the outcome of the call.
    try {
      const returned = callback(anomaly);
      if (types.isPromise(returned)) {
        Promise.prototype.then.call(returned, undefined, reportSubscriberFailure);
      }
    } catch (error) {
      reportSubscriberFailure(error);
    }
  }
}

function finding(outcome, reason, details = {}) {
  return { outcome, reason, details };
}

/** Returns null when the verdict is held, otherwise a breach or a fault. */
function judge(evaluate, signal) {
  try {
    const verdict = evaluate(signal);
    if (verdict === true || verdict == null) return null;
    if (verdict === false) return finding('breach', 'verdict was not held');
    if (types.isPromise(verdict)) {
      // The Promise is already a fault; its rejection must not go unhandled.
      Promise.prototype.then.call(verdict, undefined, () => {});
      return finding('fault', 'watcher returned a Promise; verdicts must be synchronous');
    }
    if (typeof verdict === 'object' && typeof verdict.then !== 'function') {
      const { held, reason, details } = verdict;
      const valid =
        typeof held === 'boolean' &&
        (reason == null || typeof reason === 'string') &&
        (details == null || typeof details === 'object');
      if (valid) {
        return held ? null : finding('breach', reason || 'verdict was not held', details ?? {});
      }
    }
    return finding('fault', 'watcher returned an invalid verdict');
  } catch (error) {
    return finding('fault', `watcher threw ${describe(error)}`);
  }
}

/** Runs every watcher in order and returns the messages that fail the call. */
function runWatchers(part, watchers, signal) {
  const breaches = [];
  for (const { name, watches, evaluate } of watchers) {
    const found = judge(evaluate, signal);
    if (found === null) continue;
    const { outcome, reason, details } = found;
    emit(
      Object.freeze({
        type: 'NOCICEPTION',
        severity: watches ? 'ERROR' : 'WARNING',
        part,
        watcher: name,
        reason,
        details: Object.freeze({ source: 'ganglion', watched: watches, outcome, verdict: details }),
      }),
    );
    if (!watches) {
      console.warn(`s0ma.ganglia: ${outcome} for ${part}, observed by ${name}: ${reason}`);
      continue;
    }
    const message = `Prohibition breached for ${part}, watched by ${name}: ${reason}`;
    if (verifyEnabled) breaches.push(message);
    else console.error(`s0ma.ganglia: ${message}`);
  }
  return breaches;
}

/**
 * Wrap `fn` so that each call is judged by `watchers`, in array order.
 *
 * Functions declared `async` are awaited first. A plain function that returns
 * a Promise is judged when it returns, with that Promise as `signal.result`.
 */
export function observed(part, fn, watchers) {
  if (typeof part !== 'string' || !/^.+::.+$/.test(part)) {
    throw new TypeError('part must be a "module::name" string');
  }
  if (typeof fn !== 'function') throw new TypeError('fn must be a function');
  if (!Array.isArray(watchers)) throw new TypeError('watchers must be an array');
  // Copied, so later changes to the array or its entries have no effect.
  const wired = watchers.map((watcher) => {
    const { name, watches, evaluate } = watcher ?? {};
    if (typeof name !== 'string' || !name || typeof watches !== 'boolean' || typeof evaluate !== 'function') {
      throw new TypeError('each watcher needs a name, a boolean watches and an evaluate function');
    }
    return { name, watches, evaluate: evaluate.bind(watcher) };
  });

  const runsBare = () => !dispatchEnabled || watching.getStore() === true;
  const start = () => ({ startedAt: Date.now() / 1000, ticks: process.hrtime.bigint() });

  function finish(args, { startedAt, ticks }, threw, value) {
    const durationNs = Number(process.hrtime.bigint() - ticks);
    const signal = Object.freeze({
      part,
      args: Object.freeze(args),
      result: threw ? null : value,
      exception: threw ? value : null,
      threw, // JS can throw null, so `exception` alone is ambiguous.
      startedAt, // Wall-clock seconds, as in the ADR.
      endedAt: Date.now() / 1000,
      durationNs,
    });
    const breaches = watching.run(true, () => runWatchers(part, wired, signal));
    if (breaches.length > 0) {
      throw new ContractViolationError(breaches.join('\n'), threw ? { cause: value } : undefined);
    }
  }

  // isAsyncFunction also accepts async generators, which are not awaitable.
  const isAsync = types.isAsyncFunction(fn) && !types.isGeneratorFunction(fn);
  const wrapper = isAsync
    ? async function (...args) {
        if (runsBare()) return Reflect.apply(fn, this, args);
        const started = start();
        let result;
        try {
          result = await Reflect.apply(fn, this, args);
        } catch (error) {
          finish(args, started, true, error);
          throw error;
        }
        finish(args, started, false, result);
        return result;
      }
    : function (...args) {
        if (runsBare()) return Reflect.apply(fn, this, args);
        const started = start();
        let result;
        try {
          result = Reflect.apply(fn, this, args);
        } catch (error) {
          finish(args, started, true, error);
          throw error;
        }
        finish(args, started, false, result);
        return result;
      };
  Object.defineProperty(wrapper, 'name', { value: fn.name, configurable: true });
  Object.defineProperty(wrapper, 'length', { value: fn.length, configurable: true });
  return wrapper;
}
