"""Counterfactual rebuild, confined to the test process.

Keep the production Python compiler unchanged. Test whether supplying known
cell kinds from the project resolves the observed inspection discrepancy.
"""

import sys
from pathlib import Path
from unittest.mock import patch

from s0ma_dsl.ast_nodes.enums import Kind
from s0ma_dsl.cli.main import S0maCLI
from s0ma_dsl.parser.s0ma_parser import parse_s0ma
from s0ma_dsl.semantic import derived_edges

CONSTRUCTABLE = {Kind.MODEL, Kind.EXCEPTION, Kind.ENUM, Kind.CONFIG}


def main(root):
    known = set()
    for folder in ("src", "tests"):
        for source in (root / folder).rglob("*.s0ma"):
            mod = parse_s0ma(source.read_text(encoding="utf-8"), str(source))
            known.update(
                f"{mod.module.name}.{cell.name}"
                for cell in mod.cells
                if cell.kind in CONSTRUCTABLE
            )

    def names(module):
        local = {cell.name for cell in module.cells if cell.kind in CONSTRUCTABLE}
        imported = {
            use.alias or use.qualified_name.rsplit(".", 1)[-1]
            for use in module.module.uses
            if use.qualified_name in known
        }
        return local | imported

    with patch.object(derived_edges, "_collect_cell_names", names):
        return S0maCLI().run(
            ["--project-root", str(root), "build", str(root), "--no-cache"]
        )


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]).resolve()))
