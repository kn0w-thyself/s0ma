"""Migrated modules must behave like the original TypeScript they came from."""

import json
import subprocess
from itertools import product

from test_installed import s0ma

SOURCE = """\
interface Parcel {
  grams: number;
  express: boolean;
}

function baseCents(grams: number): number {
  if (!Number.isInteger(grams) || grams <= 0 || grams > 20000) {
    throw new RangeError(`Unsupported weight: ${grams}`);
  }
  if (grams <= 500) return 400;
  return grams <= 2000 ? 700 : 1500;
}

/** Price shipping; standard delivery is free from 5000 cents. */
export function shippingCents(parcel: Parcel, subtotalCents: number): number {
  const base = baseCents(parcel.grams);
  if (parcel.express) return base + 900;
  return subtotalCents >= 5000 ? 0 : base;
}

/** Describe the shipping price for a customer. */
export async function shippingLabel(
  parcel: Parcel,
  subtotalCents: number,
): Promise<string> {
  const cents = shippingCents(parcel, subtotalCents);
  const service = parcel.express ? "Express" : "Standard";
  return cents === 0 ? `${service}: free` : `${service}: ${cents} cents`;
}
"""

DRIVER = """\
import { pathToFileURL } from "node:url";
const rules = await import(pathToFileURL(process.argv[2]).href);
const describe = (error) => [error.name, error.message];
async function observe(call) {
  let result;
  try {
    result = call();
  } catch (error) {
    return { threw: describe(error) };
  }
  if (!(result instanceof Promise)) return { returned: result };
  return result.then(
    (value) => ({ resolved: value }),
    (error) => ({ rejected: describe(error) }),
  );
}
const rows = [];
for (const [grams, express, subtotal] of JSON.parse(process.argv[3])) {
  const parcel = { grams, express };
  const price = await observe(() => rules.shippingCents(parcel, subtotal));
  const label = await observe(() => rules.shippingLabel(parcel, subtotal));
  rows.push({ price, label, parcel });
}
console.log(JSON.stringify(rows));
"""


def test_migrated_module_matches_the_original(tmp_path):
    source, out, driver = (tmp_path / n for n in ("legacy", "out", "driver.mjs"))
    source.mkdir()
    original = source / "shipping.mts"
    original.write_text(SOURCE, encoding="utf-8")
    driver.write_text(DRIVER, encoding="utf-8")
    args = ("--output-dir", out, "--apply", "--format", "json")
    json.loads(s0ma(tmp_path, "migrate", "typescript", source, *args))
    assert original.read_text(encoding="utf-8") == SOURCE

    weights = (-1, 0, 0.5, 1, 499, 500, 501, 1999, 2000, 2001, 20000, 20001)
    cases = list(product(weights, (False, True), (0, 4999, 5000, 5001)))

    def observe(module):
        command = ["node", "--experimental-strip-types", driver, module]
        result = subprocess.run(
            [*command, json.dumps(cases)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
        )
        assert result.returncode == 0, result.stderr
        return dict(zip(cases, json.loads(result.stdout), strict=True))

    before = observe(original)
    # Known answers keep parity from passing on two equally broken runs.
    assert before[500, False, 4999]["price"] == {"returned": 400}
    assert before[501, True, 5000]["label"] == {"resolved": "Express: 1600 cents"}
    assert before[500, False, 5000]["label"] == {"resolved": "Standard: free"}
    refusal = ["RangeError", "Unsupported weight: 0"]
    assert before[0, False, 0]["price"] == {"threw": refusal}
    assert before[0, False, 0]["label"] == {"rejected": refusal}
    assert observe(out / "build/shipping.mjs") == before
