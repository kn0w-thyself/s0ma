"""Checks of the TypeScript perimeter inventory and its exclusive registration."""

import hashlib
import json
import os

import pytest
from s0ma_dsl.typescript.perimeter import inventory, register

ROSTER = ".s0ma/typescript-roster.json"
SOURCE = "src/math.ts"
COLOCATED = "src/math.test.ts"
TEST = "tests/math_checks.ts"
OUTSIDE = "scripts/tool.js"
EXCLUDED = "node_modules/pkg/index.js"
FILES = {
    "package.json": b'{"name": "fixture", "type": "module"}\n',
    SOURCE: b"export const one: number = 1;\n",
    COLOCATED: b'import { one } from "./math.js";\nif (one !== 1) throw one;\n',
    TEST: b'import { one } from "../src/math.js";\nif (one < 1) throw one;\n',
    OUTSIDE: b"export const tool = true;\n",
    EXCLUDED: b"export {};\n",
}


def write(root, files):
    for name, data in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def tree(root):
    return {
        p.relative_to(root).as_posix(): p.read_bytes() if p.is_file() else None
        for p in root.rglob("*")
    }


def link(path, target, directory=False):
    try:
        path.symlink_to(target, target_is_directory=directory)
    except OSError:
        if os.name != "nt":
            raise
        pytest.skip("symlinks need extra privileges")


def refuse(cwd, call, *args):
    """The call must fail deliberately and change nothing."""
    before = tree(cwd)
    with pytest.raises(Exception) as error:
        call(*args)
    # A programming error is not a refusal.
    bugs = (AssertionError, AttributeError, LookupError, NameError, TypeError)
    assert not isinstance(error.value, bugs), repr(error.value)
    assert tree(cwd) == before


def entries(roster):
    files = {item["path"]: item for item in roster["files"]}
    assert len(files) == len(roster["files"])
    return files


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "my project"
    write(root, FILES)
    return root


@pytest.fixture
def elsewhere(tmp_path):
    root = tmp_path / "elsewhere"
    write(root, {"other.ts": b"export const other = 2;\n"})
    return root


def test_inventory_is_complete_and_read_only(project):
    before = tree(project)
    roster, sources, tests = inventory(project)
    assert inventory(project) == (roster, sources, tests)
    assert tree(project) == before
    assert sources[SOURCE] == FILES[SOURCE]
    assert tests[TEST] == FILES[TEST]
    assert not sources.keys() & tests.keys()
    files = entries(roster)
    assert {SOURCE, COLOCATED, TEST, OUTSIDE} <= files.keys()
    for name, item in files.items():
        expected = hashlib.sha256((project / name).read_bytes()).hexdigest()
        assert item["sha256"].removeprefix("sha256:") == expected


def test_colocated_test_is_a_test(project):
    roster, sources, tests = inventory(project)
    assert tests[COLOCATED] == FILES[COLOCATED]
    assert COLOCATED not in sources
    files = entries(roster)
    assert files[COLOCATED]["role"] == files[TEST]["role"]
    assert files[COLOCATED]["role"] != files[SOURCE]["role"]


def test_outside_script_is_reported_but_not_loaded(project):
    roster, sources, tests = inventory(project)
    files = entries(roster)
    assert files[OUTSIDE]["role"] == "outside"
    assert "outside" not in {files[name]["role"] for name in (SOURCE, COLOCATED, TEST)}
    assert OUTSIDE not in sources.keys() | tests.keys()


def test_node_modules_is_excluded(project):
    roster, sources, tests = inventory(project)
    names = entries(roster).keys() | sources.keys() | tests.keys()
    assert not any("node_modules" in name.split("/") for name in names)
    write(project, {EXCLUDED: b"export const changed = true;\n"})
    assert inventory(project) == (roster, sources, tests)


def test_custom_roots(project):
    (project / "src").rename(project / "lib")
    (project / "tests").rename(project / "checks")
    _, sources, tests = inventory(project, source_root="lib", test_root="checks")
    assert sources["lib/math.ts"] == FILES[SOURCE]
    assert tests["checks/math_checks.ts"] == FILES[TEST]


# Every root exists, so only its location can be at fault.
@pytest.mark.parametrize(
    ("source_root", "test_root"),
    [
        ("src", "src"),
        ("src", "src/nested"),
        ("tests/nested", "tests"),
        (".", "tests"),
        ("../elsewhere", "tests"),
        ("src", "../elsewhere"),
        ("src/../../elsewhere", "tests"),
    ],
)
def test_overlapping_or_escaping_roots_are_refused(
    tmp_path, project, elsewhere, source_root, test_root
):
    for folder in ("src", "tests"):
        write(project, {f"{folder}/nested/extra.ts": b"export {};\n"})
    inventory(project)
    refuse(tmp_path, inventory, project, source_root, test_root)


def test_absolute_roots_outside_are_refused(tmp_path, project, elsewhere):
    refuse(tmp_path, inventory, project, str(elsewhere), "tests")
    refuse(tmp_path, inventory, project, "src", str(elsewhere))


@pytest.mark.parametrize("folder", ["src", "tests", "scripts"])
@pytest.mark.parametrize("directory", [False, True])
def test_links_in_the_tree_are_refused(tmp_path, project, elsewhere, folder, directory):
    inventory(project)
    if directory:
        link(project / folder / "linked", elsewhere, directory=True)
    else:
        link(project / folder / "linked.ts", elsewhere / "other.ts")
    refuse(tmp_path, inventory, project)


@pytest.mark.parametrize("folder", ["src", "tests"])
def test_linked_roots_are_refused(tmp_path, project, folder):
    moved = tmp_path / "moved"
    (project / folder).rename(moved)
    link(project / folder, moved, directory=True)
    refuse(tmp_path, inventory, project)


def test_register_writes_only_the_roster(project):
    roster, _, _ = inventory(project)
    before = tree(project)
    register(project, roster)
    after = tree(project)
    assert json.loads(after[ROSTER]) == roster
    assert after.keys() - before.keys() == {".s0ma", ROSTER}
    assert {name: after[name] for name in before} == before


def test_register_never_replaces_a_roster(tmp_path, project):
    roster, _, _ = inventory(project)
    register(project, roster)
    before = tree(project)
    register(project, roster)
    assert tree(project) == before
    # Content that somebody else put there is kept as well.
    (project / ROSTER).write_bytes(b"mine")
    refuse(tmp_path, register, project, roster)


@pytest.mark.parametrize("name", [SOURCE, COLOCATED, TEST, OUTSIDE])
@pytest.mark.parametrize("kind", ["changed", "removed", "added"])
def test_stale_roster_is_not_registered(tmp_path, project, name, kind):
    extra = project / "src/extra.ts"
    extra.write_bytes(b"export {};\n")
    roster, _, _ = inventory(project)
    path = project / name
    if kind == "changed":
        path.write_bytes(FILES[name] + b"// edited\n")
    elif kind == "removed":
        path.unlink()
    else:
        path.with_name("new_" + path.name).write_bytes(FILES[name])
    refuse(tmp_path, register, project, roster)
    assert not (project / ROSTER).exists()
    # A new inventory of the same tree can be registered.
    current, _, _ = inventory(project)
    register(project, current)
    assert json.loads((project / ROSTER).read_bytes()) == current


def test_linked_registration_folder_is_refused(tmp_path, project, elsewhere):
    roster, _, _ = inventory(project)
    link(project / ".s0ma", elsewhere, directory=True)
    refuse(tmp_path, register, project, roster)


@pytest.mark.parametrize("dangling", [False, True])
def test_linked_registration_file_is_refused(tmp_path, project, elsewhere, dangling):
    roster, _, _ = inventory(project)
    (project / ".s0ma").mkdir()
    target = elsewhere / ("missing.json" if dangling else "other.ts")
    link(project / ROSTER, target)
    refuse(tmp_path, register, project, roster)
    assert target.exists() != dangling
