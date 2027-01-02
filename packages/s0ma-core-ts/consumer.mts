// Compile-only checks of the public declarations. Never executed.
import { ContractViolationError, observed, subscribe } from './dispatch.mjs';
import type { Anomaly, Callable, Watcher } from './dispatch.mjs';
import { start, verify } from './host.mjs';
import type { Registration } from './host.mjs';
import { createInspector } from './inspect.mjs';
import type { InspectAnswer, Inspector } from './inspect.mjs';

// Exact comparison, so that an accidental any is also an error.
type Equal<Left, Right> =
  (<T>() => T extends Left ? 1 : 2) extends (<T>() => T extends Right ? 1 : 2) ? true : false;
const same = <Left, Right>(proof: Equal<Left, Right>): void => void proof;

export function observedCases(): void {
  const repeat = observed('text::repeat', (value: string, count: number) => value.repeat(count), [
    {
      name: 'bounded',
      watches: true,
      evaluate: (signal) => {
        same<(typeof signal.args)[0], string>(true);
        same<(typeof signal.args)[1], number>(true);
        if (signal.threw) {
          same<typeof signal.result, null>(true);
          same<typeof signal.exception, unknown>(true);
          return false;
        }
        same<typeof signal.result, string>(true);
        same<typeof signal.exception, null>(true);
        return signal.result.length < 100;
      },
    },
    { name: 'silent', watches: false, evaluate: ({ args }) => { args[1].toFixed(); } },
    { name: 'record', watches: true, evaluate: () => ({ held: false, reason: 'no', details: { limit: 3 } }) },
    { name: 'nothing', watches: true, evaluate: () => null },
  ]);
  same<typeof repeat, (value: string, count: number) => string>(true);
  repeat('a', 2).trim();
  // @ts-expect-error The first argument is a string.
  repeat(1, 2);
  // @ts-expect-error The second argument is required.
  repeat('a');

  const load = observed('io::load', async (id: number) => ({ id }), [
    {
      name: 'same id',
      watches: true,
      evaluate: (signal) =>
        signal.threw ||
        (!(signal.result instanceof Promise) && signal.result.id === signal.args[0]),
    },
  ]);
  same<typeof load, (id: number) => Promise<{ id: number }>>(true);

  const shift = observed('math::shift', function (this: { base: number }, n: number) {
    return this.base + n;
  }, []);
  shift.call({ base: 2 }, 3).toFixed();
  // @ts-expect-error The receiver is required.
  shift(3);

  const double = (n: number): number => n * 2;
  const positive: Watcher<typeof double> = {
    name: 'positive',
    watches: true,
    evaluate: ({ args, threw }) => threw || args[0] > 0,
  };
  observed('math::double', double, [positive])(2).toFixed();

  // @ts-expect-error Watchers must be synchronous.
  observed('m::f', double, [{ name: 'w', watches: true, evaluate: async () => true }]);
  // @ts-expect-error A number is not a verdict.
  observed('m::f', double, [{ name: 'w', watches: true, evaluate: () => 1 }]);
  // @ts-expect-error A verdict record needs held.
  observed('m::f', double, [{ name: 'w', watches: true, evaluate: () => ({ reason: 'no' }) }]);
  // @ts-expect-error held is a boolean.
  observed('m::f', double, [{ name: 'w', watches: true, evaluate: () => ({ held: 'yes' }) }]);
  // @ts-expect-error watches is required.
  observed('m::f', double, [{ name: 'w', evaluate: () => true }]);
  // @ts-expect-error The argument is a number.
  observed('m::f', double, [{ name: 'w', watches: true, evaluate: ({ args }) => args[0].trim() === '' }]);
  // @ts-expect-error Signal arguments are frozen.
  observed('m::f', double, [{ name: 'w', watches: true, evaluate: ({ args }) => { args[0] = 1; } }]);
  // @ts-expect-error The part is a string.
  observed(1, double, []);
  // @ts-expect-error The observed value is a function.
  observed('m::f', 1, []);
  // @ts-expect-error Watchers are required.
  observed('m::f', double);
}

export function subscribeCases(): void {
  const unsubscribe = subscribe((anomaly) => {
    same<typeof anomaly, Anomaly>(true);
    same<typeof anomaly.severity, 'ERROR' | 'WARNING'>(true);
    same<typeof anomaly.details.outcome, 'breach' | 'fault'>(true);
    // @ts-expect-error Anomalies are frozen.
    anomaly.reason = 'changed';
  });
  same<typeof unsubscribe, () => void>(true);
  unsubscribe();
  subscribe(async ({ reason }) => { reason.trim(); });
  // @ts-expect-error The callback is a function.
  subscribe('callback');
  // @ts-expect-error Unsubscribing takes no arguments.
  unsubscribe(1);

  const error = new ContractViolationError('breached', { cause: 1 });
  error.message.trim();
  same<typeof error.cause, unknown>(true);
  // @ts-expect-error The message is a string.
  new ContractViolationError(1);
}

// Exhaustive: every successful command must be handled to return a string.
export function summarize(answer: InspectAnswer): string {
  if (!answer.ok) {
    const { error } = answer;
    if (error.code === 'AMBIGUOUS_COMPONENT') return error.candidates.join();
    return error.message;
  }
  switch (answer.command) {
    case 'describe':
      return 'modules_by_layer' in answer
        ? Object.keys(answer.modules_by_layer).join()
        : answer.modules_omitted.toFixed();
    case 'source_ir':
      return answer.source_ir.map(({ path }) => path ?? '').join();
    case 'components':
      return 'layer' in answer ? answer.layer : answer.layers.join();
    case 'component':
      return answer.component.id;
    case 'dependencies':
      return answer.component + (answer.dependencies ?? []).join();
    case 'dependents':
      return answer.dependents.map(({ id, declared_as }) => declared_as ?? id).join();
    case 'impact':
      return answer.affected_layers.join() + answer.max_dependency_depth.toFixed();
  }
}

export function inspectCases(): void {
  const inspect = createInspector({
    schema: 's0ma-self-context@1',
    components: [
      {
        id: 'math::add',
        module: 'math',
        layer: 'CORE',
        kind: 'FUNCTION',
        edges: [{ target: 'math::zero', relation: 'READS', authored: false }],
        provides: { value: ['sum'] },
      },
    ],
    source_ir: [{ path: 'math.s0ma.json', sha256: 'sha256:0' }],
  });
  same<typeof inspect, Inspector>(true);
  const answer = inspect('describe');
  summarize(answer);
  createInspector({});

  // @ts-expect-error A failure has no command, so narrow on ok first.
  void answer.command;
  // @ts-expect-error A success has no error, so narrow on ok first.
  void answer.error;
  // @ts-expect-error The query is a string.
  inspect(1);
  // @ts-expect-error The query is required.
  inspect();
  // @ts-expect-error The context is required.
  createInspector();
  // @ts-expect-error Components are an array.
  createInspector({ components: 'math' });
  // @ts-expect-error A component needs an id.
  createInspector({ components: [{ module: 'math' }] });
}

function registrationCases(registration: Registration): void {
  if (registration.kind === 'MODEL') {
    same<typeof registration.value, undefined>(true);
  } else if (registration.kind === 'EXCEPTION') {
    same<typeof registration.value, new (message?: string) => Error>(true);
  } else if (registration.kind === 'CONSTANT') {
    same<typeof registration.value, unknown>(true);
  } else {
    same<typeof registration.value, Callable>(true);
    // @ts-expect-error The host does not know the parameter types.
    registration.value(1);
  }
}

export async function hostCases(): Promise<void> {
  const root = new URL('file:///build/');
  verify();
  const { byName, inspect } = verify(root);
  same<typeof inspect, Inspector>(true);
  for (const [name, { entry, doc }] of byName) {
    same<typeof name, string>(true);
    same<typeof entry.role, 'source' | 'test'>(true);
    (doc.exports.value ?? []).join();
  }

  await start();
  await start({});
  await start({ tests: true });
  await start({ root });
  const running = await start({ tests: false, root });
  same<typeof running.inspect, Inspector>(true);
  const registration = running.registry.get('math::add');
  if (registration) registrationCases(registration);

  // @ts-expect-error The root is a URL, not a path.
  verify('/build/');
  // @ts-expect-error verify takes the URL itself, not options.
  verify({ root });
  // @ts-expect-error The root is a URL, not a path.
  await start({ root: '/build/' });
  // @ts-expect-error start takes options, not a URL string.
  await start('file:///build/');
  // @ts-expect-error tests is a boolean.
  await start({ tests: 'yes' });
  // @ts-expect-error The option is named tests.
  await start({ test: true });
  // @ts-expect-error start is asynchronous.
  void start().registry;
}
