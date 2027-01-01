"""End-to-end checks. Run explicitly with pytest from this directory."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from probe import (
    HERE,
    SCHEMA,
    build,
    compile_project,
    compute_file_hash,
    encoded,
    parse,
    project,
    view,
)
from s0ma.bootstrap import ManifestSchemaError, bootstrap_imports
from s0ma.runtime import SelfInspectAdapter, self_inspect_adapter
from s0ma_dsl.parser.s0ma_parser import _split_declarations
from s0ma_studi0 import studi0_state

CLI = Path(sys.executable).with_name("s0ma.exe" if os.name == "nt" else "s0ma")
CATALOG = "src/catalog_domain.s0ma"
RETURN = "return product.unit_price_cents * quantity;"
QUERIES = [
    "describe",
    "source_ir",
    "components DOMAIN",
    "components catalog_domain",
    "wrong",
    "component nope",
]


def run(*args, error=None, stdin=None, **env):
    result = subprocess.run(
        args,
        text=True,
        input=stdin,
        capture_output=True,
        env={**os.environ, **env},
        timeout=40,
    )
    if error:
        assert result.returncode and error in result.stderr, result.stderr
    else:
        assert result.returncode == 0, result.stderr or result.stdout
    return result.stdout


def node(dest, action, **options):
    return run("node", HERE / "execute.mjs", dest, action, **options)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def fixture(tmp_path, name="shop"):
    return shutil.copytree(HERE / "fixtures" / name, tmp_path / name)


def change(path, before, after):
    s = path.read_text(encoding="utf-8")
    assert s.count(before) == 1
    path.write_bytes(s.replace(before, after).encode())


def queries(context):
    return QUERIES + [
        f"{verb} {c['id']}"
        for c in context["components"]
        for verb in ("component", "dependencies", "dependents", "impact")
    ]


def check_inspection(dest):
    context = read(dest / "self_context.json")
    adapter = SelfInspectAdapter(context)
    commands = queries(context)
    answers = json.loads(node(dest, "inspect", stdin=json.dumps(commands)))
    assert answers == [adapter.handle(q) for q in commands]
    for record in context["source_ir"]:
        assert (
            compute_file_hash((dest / record["path"]).read_bytes()) == record["sha256"]
        )
    return adapter


def graph(dest):
    cli = json.loads(run(CLI, "graph", dest, "--format", "json", "--detail", "full"))
    assert cli == studi0_state.read_graph(dest)
    return cli


def language_differences(data):
    # Limit the exception list to the host types and native exception name.
    return json.loads(
        json.dumps(data)
        .replace("ValueError", "RangeError")
        .replace(
            "sku: str, name: str, unit_price_cents: int",
            "sku: string, name: string, unit_price_cents: number",
        )
    )


def comparable_graph(data):
    result = language_differences(data)
    result.pop("freshness", None)
    for part in result["ganglion_watchers"]["parts"]:
        part["file"] = Path(part["file"]).name
        del part[
            "line"
        ]  # Host bodies place subsequent declarations on different lines.
    for c in result["components"].values():
        del c["location"]
    for m in result["modules"]:
        m["source_file"] = Path(m["source_file"]).name
        if m["name"] == "catalog_domain":
            requires = m["imports"]["requires"]
            assert requires in (
                {"state": "none"},
                {"state": "value", "value": ["dataclasses.dataclass"]},
            )
            m["imports"]["requires"] = {"state": "none"}
    return result


def test_service_parity(tmp_path):
    # Start from the actual Python CLI with no node or npm executable in PATH.
    python = tmp_path / "python" / "shop"
    python.parent.mkdir()
    run(CLI, "new", "project", python, "--template", "service", PATH=str(CLI.parent))
    py = python / "build"
    root = fixture(tmp_path)
    ts = root / "build"
    build(root, ts)
    loc = json.loads(node(ts, "shop"))
    assert loc["source"] == CATALOG
    assert (
        "throw new RangeError"
        in (root / CATALOG).read_text().splitlines()[loc["line"] - 1]
    )
    with pytest.raises(ManifestSchemaError):
        bootstrap_imports(ts)
    p, t = graph(python), graph(ts)
    assert p["freshness"]["status"] == "fresh"
    assert t["freshness"]["status"] == "fresh"
    assert studi0_state.read_graph(ts.parent) == t
    assert len(t["nodes"]) == len(t["modules"]) == 7
    assert comparable_graph(p) == comparable_graph(t)
    ts_inspect = check_inspection(ts)
    py_inspect = self_inspect_adapter(py / "build.s0ma.json")
    for query in queries(py_inspect.context):
        expected = language_differences(py_inspect.handle(query))
        actual = ts_inspect.handle(query)
        if query == "source_ir":
            for response in [expected, actual]:
                for record in response["source_ir"]:
                    del record["sha256"]  # compared to its own IR
        assert expected == actual, query


def test_refund_matrix(tmp_path):
    run(sys.executable, HERE / "reference.py")
    root = fixture(tmp_path, "refund")
    dest = root / "build"
    build(root, dest)
    check_inspection(dest)
    change(
        root / "src/refunds.s0ma", 'return "denied";', "// guard deliberately bypassed"
    )
    bad = root / "mutant"
    build(root, bad)
    original = read(dest / "refunds.s0ma.json")["model"]
    mutated = read(bad / "refunds.s0ma.json")["model"]
    for key in ("components", "edges", "exports"):
        assert original[key] == mutated[key]
    for dispatch in ("0", "1"):
        for verify in ("0", "1"):
            switches = dict(
                S0MA_DISPATCH_GANGLIA=dispatch, S0MA_VERIFY_CONTRACTS=verify
            )
            good = json.loads(node(dest, "refund", **switches))
            assert good["denied"] == 6 and good["totalAttempts"] == 3
            node(bad, "refund", error="AssertionError", **switches)
            broken = json.loads(node(bad, "bypass", **switches))
            assert broken["totalAttempts"] == 9
            assert broken["breaches"] == 6 * int(dispatch)


def test_reproducible_and_freshness(tmp_path):
    root = fixture(tmp_path)
    dest = root / "build"
    manifest = build(root, dest)
    other = fixture(tmp_path / "other")
    assert build(other, other / "build") == manifest
    assert manifest["schema"] == SCHEMA
    old = check_inspection(dest)
    fresh = view(root, dest)
    assert fresh["freshness"]["status"] == "fresh"
    assert fresh == json.loads(
        run(sys.executable, HERE / "probe.py", "view", root / CATALOG)
    )
    change(root / CATALOG, "Compute the line price", "Calculate the line price")
    facts = view(root, dest)["freshness"]
    assert studi0_state.read_graph(root)["freshness"] == facts
    assert (facts["status"], facts["stale_modules"]) == ("stale", ["catalog_domain"])
    build(root, root / "new")
    current = check_inspection(root / "new")
    assert old.handle("component price_of") != current.handle("component price_of")


def test_parse_and_execute_literals(tmp_path):
    root = fixture(tmp_path)
    src = root / CATALOG
    literal = "const example = `🍎\n    module trap\n      ${`α${1}`}`;"
    check = r'if (example !== "🍎\nmodule trap\n  α1") throw Error("literal drift");'
    change(
        src,
        RETURN,
        "// nested templates\n    " + literal + "\n    " + check + "\n    " + RETURN,
    )
    src.write_bytes(src.read_text(encoding="utf-8").replace("\n", "\r\n").encode())
    build(root, root / "build")
    node(root / "build", "shop")
    guide = (root / "src/app_map.s0ma").read_text()
    assert "## Structure" in parse(guide, "app_map.s0ma").doc_guides[0].prose_body
    # A declaration at column zero inside a template fools today's splitter.
    change(src, "    module trap", "module trap")
    text = src.read_text()
    assert _split_declarations(text)[-1].header_names == ("trap",)
    with pytest.raises(Exception, match=r"catalog_domain.s0ma:\d+"):
        compile_project(root)


def test_current_source_diagnostics_and_mutation(tmp_path):
    root = fixture(tmp_path)
    build(root, root / "build")
    change(root / CATALOG, RETURN, 'return "wrong";')
    with pytest.raises(ValueError) as raised:
        compile_project(root)
    d = json.loads(str(raised.value))[0]
    assert d["file"] == CATALOG and not d["generated"] and d["code"] == 2322
    assert 'return "wrong";' in (root / CATALOG).read_text().splitlines()[d["line"] - 1]
    change(
        root / CATALOG,
        'return "wrong";',
        RETURN.replace("* quantity", "* quantity + 1"),
    )
    build(root, root / "mutated")
    node(root / "mutated", "shop", error="AssertionError")
    node(root / "build", "shop")


def test_shadowed_symbol_is_not_a_call(tmp_path):
    root = fixture(tmp_path)
    source = root / "src/ordering_application.s0ma"
    change(
        source,
        "const total_cents",
        "const price_of = (_: Product, q: number) => q;\n      const total_cents",
    )
    with pytest.raises(ValueError, match="missing symbol evidence"):
        compile_project(root)


def test_type_only_model_cannot_be_constructed(tmp_path):
    root = fixture(tmp_path)
    change(root / CATALOG, RETURN, "new Product(); " + RETURN)
    with pytest.raises(ValueError, match="only refers to a type"):
        compile_project(root)


def test_static_operations_do_not_run_initializers(tmp_path):
    root = fixture(tmp_path)
    source = root / CATALOG
    with source.open("a") as f:
        f.write("""
cell SENTINEL :: DOMAIN
    kind: CONSTANT
    visibility: INTERNAL
    intent: "Fail at module load."
    schema: "string"
    invariants: none
    covered_by: none
    ---
    const SENTINEL = (() => { throw Error("sentinel executed"); })();
""")
    dest = root / "build"
    compile_project(root)
    build(root, dest)
    graph(dest)
    check_inspection(dest)
    node(dest, "start", error="sentinel executed")
    # Drift must be rejected before the sentinel can run.
    change(dest / "self_context.json", "untrusted_project_data", "changed")
    node(dest, "start", error="artifact drift")


def test_reject_unregistered_export_and_path_escape(tmp_path):
    root = fixture(tmp_path)
    dest = root / "build"
    manifest = build(root, dest)
    path = dest / "catalog_domain.mjs"
    with path.open("a") as f:
        f.write("\nexport function unexpected() {}\n")
    node(dest, "start", error="artifact drift")
    # Simulate an internally consistent emitter defect, not just a stale file.
    digest = compute_file_hash(path.read_bytes())
    manifest["hashes"][path.name] = digest
    for entry in manifest["modules"]:
        if entry["name"] == "catalog_domain":
            entry["output_hash"] = digest
    meta = dest / "build.s0ma.json"
    meta.write_text(encoded(manifest))
    node(dest, "start", error="unregistered export")
    manifest["hashes"]["../escape"] = digest
    meta.write_text(encoded(manifest))
    node(dest, "inspect", stdin="[]", error="unsafe artifact path")


def test_changed_request_id_cannot_hide_an_attempt(tmp_path):
    root = fixture(tmp_path, "refund")
    change(
        root / "src/refunds.s0ma",
        'return "denied";',
        'await host.pay({...request, id: request.id + "-different"}); return "refunded";',
    )
    build(root, root / "build")
    node(root / "build", "refund", error="AssertionError")
    info = json.loads(node(root / "build", "changed-id"))
    assert info["breaches"] == 6


@pytest.mark.parametrize(
    "old,new",
    [
        ("[Attempt, Host]", "[Host, Attempt]"),
        ("function watch_refund", "async function watch_refund"),
        ("return attempts.length", "attempts.length"),
    ],
)
def test_invalid_watcher_signatures(tmp_path, old, new):
    root = fixture(tmp_path, "refund")
    change(root / "src/refunds.s0ma", old, new)
    with pytest.raises(ValueError) as exc:
        compile_project(root)
    diagnostics = json.loads(str(exc.value))
    assert any(d["code"] in (2322, 2345) and d["generated"] for d in diagnostics)


@pytest.mark.parametrize(
    "before,after",
    [
        ("quantity: number", "quantity: number = SCALE"),
        (RETURN, "const config = { SCALE }; " + RETURN),
    ],
)
def test_symbol_reads(tmp_path, before, after):
    root = fixture(tmp_path)
    source = root / CATALOG
    change(source, before, after)
    with source.open("a") as f:
        f.write("""
cell SCALE :: DOMAIN
    kind: CONSTANT
    visibility: INTERNAL
    intent: "Multiplier for symbol resolution."
    schema: "integer"
    invariants: none
    covered_by: none
    ---
    const SCALE = 1;
""")
    entries, files = compile_project(root)
    doc = json.loads(files["catalog_domain.s0ma.json"])["model"]
    assert [
        e["target"] for e in doc["edges"]["derived"] if e["relation"] == "READS"
    ] == ["catalog_domain::SCALE"]


def test_paired_standalone_example(tmp_path):
    python = tmp_path / "python"
    run(CLI, "new", "project", python, "--template", "service", PATH=str(CLI.parent))
    guide = python / "src/app_map.s0ma"
    change(guide, "    examples: []", "    examples: [example::place_order]")
    with guide.open("a", encoding="utf-8") as out:
        out.write("""
example place_order
    intent: "Order three widgets and verify the price."
    demonstrates: [nerve::submit_order]
    runs_in: standalone
    ---
    from catalog_domain import Product
    from ordering_application import submit_order
    widget = Product(sku="W1", name="Widget", unit_price_cents=250)
    order = submit_order(widget, 3)
    assert order["total_cents"] == 750
    print(order["total_cents"])
""")
    run(
        CLI,
        "--project-root",
        python,
        "build",
        python,
        "--no-cache",
        PATH=str(CLI.parent),
    )
    [result] = json.loads(
        run(
            CLI,
            "--project-root",
            python,
            "examples",
            "run",
            python / "src",
            "place_order",
            "--format",
            "json",
            PATH=str(CLI.parent),
        )
    )
    assert result["passed"] and result["stdout"].strip() == "750"
    root = fixture(tmp_path)
    dest = root / "build"
    build(root, dest)
    [example] = read(dest / "app_map.s0ma.json")["model"]["examples"]
    [original] = read(python / "build/app_map.s0ma.json")["examples"]
    for key in ("intent", "demonstrates", "runs_in", "name"):
        assert original[key] == example[key]
    assert node(dest, "start") == ""
    assert run("node", dest / "app_map.example.place_order.mjs") == result["stdout"]
    change(root / "src/app_map.s0ma", "!== 750", "!== 751")
    build(root, root / "bad")
    run(
        "node",
        root / "bad/app_map.example.place_order.mjs",
        error="incorrect order total",
    )


def test_nearest_explicit_project_and_conflicts(tmp_path):
    root = fixture(tmp_path)
    leaf = root / CATALOG
    nested = leaf.parent / "package.json"
    nested.write_text('{"private":true}')
    assert project(leaf) == root
    nested.write_text('{"s0ma":{"language":"unsupported"}}')
    with pytest.raises(ValueError, match="unsupported"):
        project(leaf)
    shutil.copyfile(root / "package.json", nested)
    assert project(leaf) == leaf.parent
    (nested.parent / "pyproject.toml").write_text("[tool.s0ma]")
    with pytest.raises(ValueError, match="conflicting"):
        project(leaf)
    nested.write_text("{}")
    with pytest.raises(ValueError, match="Python project"):
        project(leaf)


def test_alias_resolves_to_the_same_export(tmp_path):
    root = fixture(tmp_path)
    ordering = root / "src/ordering_application.s0ma"
    change(ordering, "catalog_domain.price_of]", "catalog_domain.price_of as cost]")
    change(ordering, "= price_of(product, quantity)", "= cost(product, quantity)")
    dest = root / "build"
    build(root, dest)
    assert (
        read(dest / "ordering_application.s0ma.json")["model"]["edges"]["authored"][0][
            "target"
        ]
        == "catalog_domain::price_of"
    )
    node(dest, "shop")


def test_legacy_and_foreign_targets_are_rejected(tmp_path):
    root = fixture(tmp_path)
    dest = root / "build"
    manifest = build(root, dest)
    meta = dest / "build.s0ma.json"
    for key, value in (
        ("schema", "s0ma-build-manifest@1"),
        ("runtime", "python"),
        ("language", "python"),
    ):
        meta.write_text(encoded({**manifest, key: value}))
        node(dest, "start", error="wrong target")
        with pytest.raises(ValueError, match="wrong target"):
            view(root, dest)
    manifest["modules"][0]["source"] = "../outside.s0ma"
    meta.write_text(encoded(manifest))
    with pytest.raises(ValueError, match="source path"):
        view(root, dest)


def test_generated_app_runs_without_python_or_authoring_packages(tmp_path):
    root = fixture(tmp_path)
    dest = tmp_path / "deployed"
    build(root, dest)
    executable = shutil.which("node")
    assert executable
    answer = run(
        executable,
        "--input-type=module",
        "-e",
        f"""
        import {{start}} from {json.dumps((dest / "host.mjs").as_uri())};
        const {{registry}} = await start();
        const price = registry.get("catalog_domain::price_of").value;
        console.log(price({{unit_price_cents: 250}}, 3));
    """,
        PATH="",
        NODE_PATH="",
    )
    assert answer.strip() == "750"


def test_both_parser_entry_points_keep_bindings_local(tmp_path):
    from probe import TYPESCRIPT
    from s0ma_dsl.errors import S0maParseError, S0maSemanticError
    from s0ma_dsl.parser.s0ma_parser import parse_s0ma, parse_s0ma_with_warnings

    source = (fixture(tmp_path) / CATALOG).read_text(encoding="utf-8")
    source = source.replace(RETURN, "// 🍎\n      " + RETURN)
    first = parse_s0ma(source, _binding=TYPESCRIPT)
    second, warnings = parse_s0ma_with_warnings(source, _binding=TYPESCRIPT)
    assert not warnings and first == second
    assert "// 🍎" in first.nerves[0].body
    for entry in (parse_s0ma, parse_s0ma_with_warnings):
        with pytest.raises((S0maParseError, S0maSemanticError)):
            entry(source)


def test_packed_runtime_offline_consumer(tmp_path):
    from probe import RUNTIME

    client = tmp_path / "installed client"
    client.mkdir()
    (client / "package.json").write_text(
        '{"private":true,"type":"module"}', encoding="utf-8"
    )
    npm = shutil.which("npm")
    node_bin = shutil.which("node")
    assert npm and node_bin

    def offline(*args):
        return subprocess.run(
            [npm, *args, "--offline", "--ignore-scripts", "--no-audit", "--no-fund"],
            cwd=client,
            capture_output=True,
            text=True,
            check=True,
            timeout=40,
            env={**os.environ, "npm_config_cache": str(client / "empty cache")},
        ).stdout

    packed = json.loads(offline("pack", str(RUNTIME), "--json"))
    [archive] = packed
    names = {f["path"] for f in archive["files"]}
    assert {"host.mjs", "host.d.mts", "LICENSE", "NOTICE"} <= names
    assert not any(name.endswith(".test.mjs") for name in names)
    offline("install", "./" + archive["filename"])
    dest = client / "app"
    build(fixture(tmp_path), dest)
    source = client / "consumer.mjs"
    source.write_text(
        """import assert from 'node:assert/strict';
import { start, verify } from 's0ma-core-ts-local';
const root = new URL('./app/', import.meta.url);
assert.equal(verify(root).byName.size, 7);
const {registry, inspect} = await start({root});
assert.equal(registry.size, 4);
assert.equal(registry.get('catalog_domain::Product').value, undefined);
const price = registry.get('catalog_domain::price_of').value;
assert.equal(price({unit_price_cents: 250}, 3), 750);
assert.equal(inspect('component catalog_domain::price_of').ok, true);
assert.equal(inspect('component missing').ok, false);
""",
        encoding="utf-8",
    )
    run(node_bin, source, PATH="", NODE_PATH="", NODE_OPTIONS="")
    (dest / "catalog_domain.mjs").write_text(
        "throw Error('should never load')", encoding="utf-8"
    )
    run(
        node_bin, source, error="artifact drift", PATH="", NODE_PATH="", NODE_OPTIONS=""
    )


def test_standalone_typescript_ir_requires_opt_in(tmp_path):
    from s0ma_dsl.ir.inspection import inspection_model
    from s0ma_dsl.ir.schema import IRSchemaVersionError, validate_ir_schema_version

    root = fixture(tmp_path)
    dest = root / "build"
    build(root, dest)
    document = read(dest / "app_map.s0ma.json")
    with pytest.raises(IRSchemaVersionError):
        validate_ir_schema_version(document)
    assert document["language"] == "typescript"
    assert "submit_order" in inspection_model(document)["examples"][0]["body"]["value"]
    for key, value in [("runtime", "python"), ("language", "python"), ("model", {})]:
        with pytest.raises(IRSchemaVersionError):
            inspection_model({**document, key: value})


def test_build_preflight_and_changes_to_inventory(tmp_path, monkeypatch):
    root = fixture(tmp_path)
    # Preloads are application code even if the CLI only asks for an AST.
    monkeypatch.setenv("NODE_OPTIONS", "--require=never-load-user-code")
    dest = root / "build"
    manifest = build(root, dest)
    monkeypatch.delenv("NODE_OPTIONS")
    order = manifest["topological_import_order"]
    assert order.index("catalog_domain") < order.index("ordering_application")
    assert manifest["toolchain"]["typescript"] == "7.1.2"
    assert "catalog_domain.d.mts" in manifest["hashes"]
    assert "app_map.example.place_order.s0ma.map" in manifest["hashes"]
    assert view(root, dest)["freshness"]["status"] == "fresh"
    added = root / "src" / "extra.s0ma"
    added.write_text("module extra", encoding="utf-8")
    assert view(root, dest)["freshness"]["stale_modules"] == ["extra"]
    added.unlink()
    (root / CATALOG).rename(root / "src" / "moved.s0ma")
    stale = view(root, dest)["freshness"]
    assert stale["status"] == "stale"
    assert stale["stale_modules"] == ["catalog_domain", "moved"]
    with pytest.raises(ValueError, match="stem"):
        compile_project(root)
    with pytest.raises(FileExistsError):
        build(root, dest)
    assert read(dest / "build.s0ma.json") == manifest


def test_staged_output_rejected_before_publication(tmp_path, monkeypatch):
    from s0ma_dsl.typescript import compiler as probe

    root = fixture(tmp_path)
    dest = root / "build"
    original = probe.write_build

    def write_broken(entries, files, path, **kwargs):
        result = original(entries, files, path, **kwargs)
        (path / "catalog_domain.d.mts").unlink()
        return result

    monkeypatch.setattr(probe, "write_build", write_broken)
    with pytest.raises(ValueError, match="catalog_domain.d.mts"):
        build(root, dest)
    assert not dest.exists()


def test_preview_cli_from_empty_directory(tmp_path):
    dest = tmp_path / "my shop"
    cli = [sys.executable, HERE / "probe.py"]
    assert "Created" in run(*cli, "new", dest)
    run(*cli, "new", dest, error="already exists")
    run(*cli, "check", dest, PATH="", error="Node is missing")
    assert "Checked 7" in run(*cli, "check", dest / CATALOG)
    assert not (dest / "build").exists()
    assert "Built 7" in run(*cli, "build", dest)
    assert json.loads(run(*cli, "view", dest))["freshness"]["status"] == "fresh"
    run(*cli, "build", dest, error="choose a new build directory")
    source = dest / CATALOG
    text = source.read_text().replace(RETURN, 'const label = "🍎"; return label;')
    source.write_bytes(text.replace("\n", "\r\n").encode())
    line, prefix = next(
        (i, row.split("return label")[0])
        for i, row in enumerate(text.splitlines(), 1)
        if "return label" in row
    )
    column = len(prefix.encode("utf-16-le")) // 2 + 1
    run(*cli, "check", dest, error=f"{CATALOG}:{line}:{column}: TS2322")


def test_config_and_semantic_field_state(tmp_path):
    root = fixture(tmp_path)
    config = root / "tsconfig.json"
    for settings in [
        {"extends": "./untrusted"},
        {"compilerOptions": {"plugins": [{"name": "untrusted"}]}},
        {"compilerOptions": {"strict": False}},
    ]:
        config.write_text(json.dumps(settings), encoding="utf-8")
        with pytest.raises(ValueError, match="tsconfig.json"):
            compile_project(root)
    config.write_text(
        '{"compilerOptions":{"module":"nodenext","strict":true}}', encoding="utf-8"
    )
    change(
        root / CATALOG, "    requires: none", '    requires: pending("review imports")'
    )
    _, files = compile_project(root)
    ir = json.loads(files["catalog_domain.s0ma.json"])["model"]
    assert ir["imports"]["requires"] == {"state": "pending", "reason": "review imports"}
    assert ir["imports"]["soft_requires"] == {"state": "none"}
    assert ir["exports"]["state"] == "value"
    change(
        root / CATALOG, "expected_exceptions: none", "expected_exceptions: [ValueError]"
    )
    with pytest.raises(
        ValueError, match="unsupported TypeScript field expected_exceptions"
    ):
        compile_project(root)


def test_reuse_requires_unchanged_verified_program(tmp_path, monkeypatch):
    from s0ma_dsl.typescript import compiler

    root = fixture(tmp_path)
    dest = root / "build"
    original = build(root, dest)
    calls = []
    before = compiler.compile_project

    def record(*args, **kwargs):
        calls.append(args[0])
        return before(*args, **kwargs)

    monkeypatch.setattr(compiler, "compile_project", record)
    assert build(root, dest, replace=True) == original
    assert calls == []
    lock = root / ".build.s0ma-lock"
    lock.mkdir()
    with pytest.raises(ValueError, match="lock"):
        build(root, dest, replace=True)
    lock.rmdir()
    assert build(root, dest, replace=True, no_cache=True) == original
    assert calls == [root]
    versions = dict(original["toolchain"], binding="changed")
    monkeypatch.setattr(compiler, "tool_versions", lambda: versions)
    changed = build(root, dest, replace=True)
    assert calls == [root, root]
    assert changed["toolchain"] == versions
    (root / "tests/catalog_domain_tests.s0ma").unlink()
    updated = build(root, dest, replace=True)
    assert calls == [root, root, root]
    assert len(updated["modules"]) == 6
    assert not (dest / "catalog_domain_tests.mjs").exists()
    assert view(root, dest)["freshness"]["status"] == "fresh"


def test_source_edit_during_compilation_preserves_old_output(tmp_path, monkeypatch):
    from s0ma_dsl.typescript import compiler

    root = fixture(tmp_path)
    dest = root / "build"
    previous = build(root, dest)
    before = compiler.write_build

    def concurrent(*args, **kwargs):
        manifest = before(*args, **kwargs)
        change(root / CATALOG, "Compute the line price", "Calculate the line price")
        return manifest

    monkeypatch.setattr(compiler, "write_build", concurrent)
    with pytest.raises(ValueError, match="changed during compilation"):
        build(root, dest, replace=True, no_cache=True)
    assert read(dest / "build.s0ma.json") == previous
    assert view(root, dest)["freshness"]["status"] == "stale"


def test_refund_watchers_are_source_evidence_only(tmp_path):
    root = fixture(tmp_path, "refund")
    dest = root / "build"
    build(root, dest)
    watched = graph(root)["ganglion_watchers"]
    assert watched["reported"] and watched["counts"]["watched"] == 1
    assert watched["ganglia"][0]["wired"]
    current = json.loads(
        run(CLI, "check", root, "--report-unwatched", "--format", "json")
    )
    assert current["ganglion_watchers"] == watched
    assert "refund watched" in run(CLI, "check", root, "--report-unwatched")
    change(root / "src/refunds.s0ma", "Issue a refund", "Issue one refund")
    stale = studi0_state.read_graph(root)["ganglion_watchers"]
    assert not stale["reported"] and not stale["parts"] and not stale["ganglia"]


def test_watcher_cannot_claim_a_missing_prohibition(tmp_path):
    root = fixture(tmp_path, "refund")
    change(
        root / "src/refunds.s0ma",
        'forbids: "Never issue a refund without human approval for this order and amount."',
        "forbids: none",
    )
    run(CLI, "check", root, error="WATCH_TARGET_INVALID")
    run(CLI, "build", root, error="WATCH_TARGET_INVALID")
    assert not (root / "build").exists()
