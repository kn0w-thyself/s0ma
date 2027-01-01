"""Black-box checks of s0ma score with pending debt and with no public nerves."""

import os
import re

import pytest
from test_installed import CATALOG, CLI, JSON, create, s0ma, tree
from test_score_parity import PERCENT, RELEASE, dropped, metrics, no_host_claims, score

PATH = os.pathsep.join((str(CLI.parent), os.environ.get("PATH", "")))
GUARANTEE = re.compile(r'guarantees: "[^"]*"')
PENDING = 'guarantees: pending("Review this promise")'


def build(root, mode, **options):
    return s0ma(root, "build", "--mode", mode, PATH=PATH, **options)


def add_debt(root):
    path = next((root / "src").rglob("catalog_domain.s0ma"))
    text, count = GUARANTEE.subn(PENDING, path.read_text(encoding="utf-8"), count=1)
    assert count == 1
    path.write_bytes(text.encode())


def refuse_release(root):
    before = tree(root)
    output = s0ma(root, "score", ".", *RELEASE, *JSON, fails=True)
    assert '"passes":true' not in "".join(output.split())
    assert tree(root) == before
    return output


@pytest.fixture
def services(tmp_path):
    python, node = tmp_path / "python/shop", tmp_path / "node/shop"
    for root in (python, node):
        root.parent.mkdir()
    s0ma(python.parent, "new", "project", python, "--template", "service", PATH=PATH)
    create(node.parent, node)
    return python, node


@pytest.fixture
def model_only(tmp_path):
    root = tmp_path / "models"
    create(tmp_path, root)
    text = (root / CATALOG).read_text(encoding="utf-8")
    for folder in ("src", "tests"):
        for path in (root / folder).rglob("*.s0ma"):
            path.unlink()
    model, nerve, _ = text.partition("nerve price_of")
    assert nerve and model.count("[Product, price_of]") == 1
    model = model.replace("[Product, price_of]", "[Product]")
    (root / CATALOG).write_bytes(model.encode())
    build(root, "dev")
    return root


@pytest.mark.parametrize("mode", ["dev", "migration"])
def test_pending_guarantee_lowers_both_scores_equally(services, mode):
    reports = []
    for root in services:
        build(root, mode)
        clean = score(root)
        add_debt(root)
        if root == services[0]:
            # A Python service scaffold records a clean check baseline.
            assert "pending" in build(root, mode, fails=True).lower()
            s0ma(root, "build", "--mode", mode, "--allow-new-errors", PATH=PATH)
        else:
            build(root, mode)
        debt = score(root)
        # The authoring mode may accept the debt, but the score must show it.
        assert debt["overall"] < clean["overall"]
        assert debt["gate"]["passes"] is not True
        refuse_release(root)
        build(root, "release", fails=True)
        reports.append((clean, debt))
    python, node = reports
    assert node[1]["pending"]
    assert node[1]["overall"] == pytest.approx(python[1]["overall"])
    assert metrics(node[1]) == pytest.approx(metrics(python[1]))
    assert dropped(*node) == dropped(*python) != set()
    no_host_claims(node[1])


def test_model_only_project_has_empty_denominators(model_only):
    report = score(model_only)
    assert (report["module_count"], report["public_nerves"]) == (1, 0)
    assert report["doc_ref_covered"] == report["declared_test_evidence"] == 0
    found = report["faculties"]["metacognition"]["metrics"]
    for name in ("doc_ref_coverage", "declared_test_evidence"):
        counts = {
            key: value
            for key, value in found[name].items()
            if type(value) is int and not PERCENT.search(key)
        }
        # Covered and its denominator are both zero: nothing needs evidence.
        assert len(counts) > 1 and not any(counts.values()), found[name]
    assert report["gate"]["passes"] is None
    no_host_claims(report)
    assert "release build" in refuse_release(model_only)
