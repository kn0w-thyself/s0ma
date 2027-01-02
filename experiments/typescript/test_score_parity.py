"""Black-box parity of s0ma score between the Python and TypeScript services."""

import json
import os
import re

import pytest
from test_installed import CLI, JSON, create, digest, s0ma, tree

SCHEMA = "s0ma-typescript-score@2-experiment"
FACULTIES = {"proprioception", "interoception", "metacognition"}
RELEASE = ("--gate-mode", "release", "--gate")
DOCS = "src/app_map.s0ma"
TESTS = "tests/catalog_domain_tests.s0ma"
# Raw counts legitimately differ between languages; only these are compared.
PERCENT = re.compile(r"(score|pct|percent|percentage|coverage|ratio)$")


def score(root, *args):
    before = tree(root)
    report = json.loads(s0ma(root, "score", ".", *args, *JSON))
    assert tree(root) == before
    return report


def percentages(node, path=()):
    if isinstance(node, dict):
        items = node.items()
    elif isinstance(node, list):
        items = (
            (item.get("name", i) if isinstance(item, dict) else i, item)
            for i, item in enumerate(node)
        )
    else:
        number = isinstance(node, (int, float)) and not isinstance(node, bool)
        # A faculty may itself be a bare score. None means not measured.
        named = len(path) == 1 or PERCENT.search(str(path[-1]))
        return {path: node} if named and (number or node is None) else {}
    return {
        found: value
        for key, item in items
        for found, value in percentages(item, (*path, key)).items()
    }


def metrics(report):
    found = percentages(report["faculties"])
    assert {path[0] for path in found} == FACULTIES
    # Guard against silently comparing nothing but the three faculty scores.
    assert len(found) > len(FACULTIES), report["faculties"]
    return found


def dropped(full, partial):
    before, after = metrics(full), metrics(partial)
    return {
        path
        for path, value in before.items()
        if value is not None and after.get(path) is not None and after[path] < value
    }


def no_host_claims(report):
    assert not report.get("host_verified")
    assert not {"host", "registrations", "stdout"} & set(report)


def typescript(tmp_path, name, *missing, mode="dev"):
    root = tmp_path / name
    create(tmp_path, root)
    for path in missing:
        (root / path).unlink()
    s0ma(root, "build", "--mode", mode)
    return root


@pytest.fixture
def shop(tmp_path):
    return typescript(tmp_path, "shop")


@pytest.fixture
def python_shop(tmp_path):
    root = tmp_path / "python" / "shop"
    root.parent.mkdir()
    path = os.pathsep.join((str(CLI.parent), os.environ.get("PATH", "")))
    # Creating a Python service also builds it.
    s0ma(root.parent, "new", "project", root, "--template", "service", PATH=path)
    assert (root / "build").is_dir()
    return root


def test_scores_match_python(python_shop, shop):
    python, node = score(python_shop), score(shop)
    assert node["schema"] == SCHEMA
    assert node["build"] == "sha256:" + digest(shop)
    assert set(node["faculties"]) == set(python["faculties"]) == FACULTIES
    assert set(node["gate"]) == set(python["gate"])
    assert node["overall"] == pytest.approx(python["overall"])
    assert metrics(node) == pytest.approx(metrics(python))
    no_host_claims(node)
    assert "metacognition" in s0ma(shop, "score", ".")


def test_missing_docs_and_tests_lower_different_metrics(tmp_path, shop):
    full = score(shop)
    no_docs = score(typescript(tmp_path, "undocumented", DOCS))
    no_tests = score(typescript(tmp_path, "untested", TESTS))
    for partial in (no_docs, no_tests):
        assert partial["schema"] == SCHEMA
        assert partial["overall"] < full["overall"]
        no_host_claims(partial)
    docs, tests = dropped(full, no_docs), dropped(full, no_tests)
    assert docs and tests
    assert docs != tests


def test_release_gate_passes_with_full_evidence(tmp_path):
    report = score(typescript(tmp_path, "release", mode="release"), *RELEASE)
    assert report["schema"] == SCHEMA
    assert report["gate"]["passes"] is True
    no_host_claims(report)


@pytest.mark.parametrize("missing", [DOCS, TESTS])
def test_release_gate_refuses_missing_evidence(tmp_path, missing):
    root = typescript(tmp_path, "partial", missing)
    score(root)
    before = tree(root)
    assert "release build" in s0ma(root, "score", ".", *RELEASE, *JSON, fails=True)
    failure = s0ma(root, "build", "--mode", "release", fails=True)
    assert ("MISSING_PUBLIC_DOC_REF" if missing == DOCS else "no test coverage") in failure
    assert tree(root) == before
