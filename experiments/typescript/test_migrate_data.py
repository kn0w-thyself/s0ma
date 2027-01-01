"""Checks of computed plain data initializers in s0ma migrate typescript."""

import json

import pytest
from test_migrate_edges import BASE, evaluate, write
from test_migrate_ts import migrate, refuse


def blocked(tmp_path, source, line):
    """The initializer on the given line must be refused as not plain data."""
    root = write(tmp_path, {"table.ts": source})
    data = json.loads(migrate(tmp_path, root, fails=True))
    assert not data["applied"]
    found = [text for text in data["blockers"] if f"line {line}" in text]
    assert any("plain data" in text for text in found), data["blockers"]
    refuse(tmp_path, root, tmp_path / "out")


def test_arithmetic_and_templates_use_earlier_primitives(tmp_path):
    code = """const DAY = 24;
export const WEEK = DAY * 7;
export const SHIFTED = -(WEEK + 2) / 2;
const UNIT = "hours";
export const LABEL = `${WEEK} ${UNIT}`;
"""
    expression = "[names, app.WEEK, app.SHIFTED, app.LABEL]"
    _, _, value = evaluate(tmp_path, {"time.ts": code}, "time.ts", expression)
    assert value == [["LABEL", "SHIFTED", "WEEK"], 168, -85, "168 hours"]


def test_sets_and_maps_keep_type_and_order(tmp_path):
    code = """const FIRST = "b";
export const CODES = new Set([FIRST, "a"]);
export const RATES = new Map([[FIRST, 2], ["a", 1]]);
"""
    expression = (
        "[app.CODES instanceof Set, [...app.CODES], "
        "app.RATES instanceof Map, [...app.RATES]]"
    )
    _, _, value = evaluate(tmp_path, {"codes.ts": code}, "codes.ts", expression)
    assert value == [True, ["b", "a"], True, [["b", 2], ["a", 1]]]


def test_regexp_from_template_keeps_escapes_and_flags(tmp_path):
    code = r"""const WORDS = "cat|dog";
const PATTERN = new RegExp(`^(?:${WORDS})\\d+$`, "i");
export function matches(text: string): boolean { return PATTERN.test(text); }
"""
    expression = '["DOG12", "cat", "xcat1"].map((text) => app.matches(text))'
    _, _, value = evaluate(tmp_path, {"words.ts": code}, "words.ts", expression)
    assert value == [True, False, False]


@pytest.mark.parametrize("last", [BASE, "export const one = 1;\n"], ids=["function", "const"])
def test_trailing_comments_are_retained(tmp_path, last):
    notes = ["// Rates are reviewed yearly.", "/* Ask finance before editing. */"]
    code = last + "\n" + "\n\n".join(notes) + "\n"
    _, _, names = evaluate(tmp_path, {"notes.ts": code}, "notes.ts", "names")
    assert names == ["one"]
    sources = [p.read_text(encoding="utf-8") for p in (tmp_path / "out").rglob("*.s0ma")]
    assert any(-1 < text.find(notes[0]) < text.find(notes[1]) for text in sources)


@pytest.mark.parametrize(
    "name, arguments", [("Set", "[1]"), ("Map", '[["a", 1]]'), ("RegExp", '`a`, "i"')]
)
def test_shadowed_constructors_are_refused(tmp_path, name, arguments):
    source = f"""function factory(): any {{ return 1; }}
const {name}: any = factory;
export const table = new {name}({arguments});
"""
    blocked(tmp_path, source, 3)


@pytest.mark.parametrize("box", ["{ a: 1 }", "[2]", "new Set([1])"])
@pytest.mark.parametrize("use", ["box + 1", "-box", "`${box}`", 'new RegExp(`${box}`, "i")'])
def test_objects_are_never_coerced(tmp_path, box, use):
    blocked(tmp_path, f"const box: any = {box};\nexport const table = {use};\n", 2)


@pytest.mark.parametrize(
    "initializer",
    [
        "1 + run()", "`${run()}`", "new Set([run()])", "new Set(run())",
        'new Map([["a", run()]])', 'new RegExp(run(), "i")', 'new RegExp(`${run()}`, "i")',
        "Math.random() * 2", "new Date()",
    ],
)
def test_unsafe_calls_are_refused(tmp_path, initializer):
    source = f"function run(): any {{ return 1; }}\nexport const table = {initializer};\n"
    blocked(tmp_path, source, 2)


def test_later_constants_are_refused(tmp_path):
    root = write(tmp_path, {"late.ts": "export const A = B + 1;\nconst B = 1;\n"})
    refuse(tmp_path, root, tmp_path / "out")
