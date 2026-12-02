"""The shared edge-case catalog exists in the repo and keeps the shape its readers parse.

Run: python3 -m unittest discover -s .specify/scripts

specs/_system/edge-case-catalog.md is read by spec_check.scenario_types() (the allowed scenario types), by the skills
spec-bootstrap, spec-edge-cases and speckit-specify, and by the plan template. When the file is missing,
scenario_types() returns an empty set and the scenario-type check is silently skipped: these tests fail instead.
They read the REAL file of the repo (not a fixture), so a branch that loses the file, or brings back a dimension
list of another shape, is caught. Section 13 must hold the placeholder "- _(none yet)_" only when the base branch is
harness-base: domain-specific items belong to an app's branch (intro of section 13), so on any other base branch only
the section 13 heading is required. The base branch is read from the root CLAUDE.md as k8s/agents/dispatch.sh reads it:
the one line "- Base branch: `<name>`" (none, or more than one, is an error).
"""

from __future__ import annotations

import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spec_check  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
CATALOG = REPO / "specs/_system/edge-case-catalog.md"

# The scenario types of the catalog, written out by hand (not read from the file under test).
EXPECTED_TYPES = {
    "happy", "input", "boundary", "missing", "collection", "state", "permission", "concurrency",
    "time", "dependency", "resource", "data", "domain",
}
# The 13 dimension headings, in order, written out by hand.
EXPECTED_DIMENSIONS = [
    "## 1. Input and string format",
    "## 2. Numbers and boundary values",
    "## 3. Missing and empty",
    "## 4. Collections, lists and pagination",
    "## 5. Existence and state",
    "## 6. Permissions and identity",
    "## 7. Concurrency and ordering",
    "## 8. Time",
    "## 9. External dependencies and infrastructure",
    "## 10. Resource limits",
    "## 11. Data and deletion",
    "## 12. Error messages and recovery paths",
    "## 13. Domain-specific",
]
HARNESS_BASE = "harness-base"
DOMAIN_HEADING = "## 13. Domain-specific"
PLACEHOLDER = "- _(none yet)_"
# Same pattern as dispatch.sh: sed -nE 's/^- Base branch: `([^`]+)`.*/\1/p' "$ROOT/CLAUDE.md"
BASE_LINE = re.compile(r"^- Base branch: `([^`]+)`")


def base_branch(root: Path) -> str:
    """The base branch named by the one "- Base branch: `<name>`" line of root/CLAUDE.md."""
    names = [m.group(1) for line in (root / "CLAUDE.md").read_text(encoding="utf-8").split("\n")
             if (m := BASE_LINE.match(line))]
    if len(names) != 1:
        raise ValueError(f"CLAUDE.md must have exactly one '- Base branch: `<name>`' line, found {len(names)}")
    return names[0]


def domain_section_problems(root: Path) -> list[str]:
    """Problems of section 13 of root's catalog, for the base branch named in root's CLAUDE.md."""
    lines = (root / "specs/_system/edge-case-catalog.md").read_text(encoding="utf-8").split("\n")
    if DOMAIN_HEADING not in lines:
        return [f"missing heading '{DOMAIN_HEADING}'"]
    base = base_branch(root)
    if base != HARNESS_BASE:
        return []
    start = lines.index(DOMAIN_HEADING)
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ") or lines[i] == "---"),
               len(lines))
    if PLACEHOLDER not in lines[start + 1:end]:
        return [f"base branch is {HARNESS_BASE}: section 13 must hold '{PLACEHOLDER}'"]
    return []


class EdgeCaseCatalogTest(unittest.TestCase):
    def setUp(self) -> None:
        self.assertTrue(CATALOG.is_file(), f"missing shared file {CATALOG.relative_to(REPO)}")
        self.lines = CATALOG.read_text(encoding="utf-8").split("\n")

    def test_real_file_exists(self) -> None:
        # Bug caught: the base branch loses the catalog (only .gitkeep left in specs/_system/).
        self.assertTrue(CATALOG.is_file())

    def test_scenario_types_parsed_from_real_file(self) -> None:
        # Bug caught: the "### Scenario types" paragraph is renamed or reformatted, so scenario_types() returns an
        # empty or partial set and spec_check stops rejecting unknown scenario types.
        self.assertIn("### Scenario types (in parentheses after the ID)", self.lines)
        types = spec_check.scenario_types(REPO)
        missing = EXPECTED_TYPES - types
        self.assertEqual(missing, set(), f"scenario types not parsed from the catalog: {sorted(missing)}")

    def test_thirteen_numbered_dimension_headings_in_order(self) -> None:
        # Bug caught: a dimension is dropped, renumbered or renamed, so the coverage table of spec-edge-cases
        # (dimensions 1-11 and 13) no longer matches the catalog.
        headings = [line for line in self.lines if re.match(r"^## \d+\. ", line)]
        self.assertEqual(headings, EXPECTED_DIMENSIONS)

    def test_domain_specific_section_fits_base_branch(self) -> None:
        # Bug caught: domain items of an old app (products, prices, caches) leak into the harness base branch.
        self.assertEqual(domain_section_problems(REPO), [])


class DomainSectionByBaseBranchTest(unittest.TestCase):
    """Section 13 rule on temp copies of the real CLAUDE.md and catalog (the real files are never changed)."""

    APP_ITEM = "- Which price does a price rule use: the stored price or the struck-through one?"

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "specs/_system").mkdir(parents=True)
        shutil.copyfile(REPO / "CLAUDE.md", self.root / "CLAUDE.md")
        shutil.copyfile(CATALOG, self.root / "specs/_system/edge-case-catalog.md")
        self.normalise_domain_section()

    def normalise_domain_section(self) -> None:
        """Make section 13 of the copied catalog hold exactly the placeholder, whatever the real catalog holds.

        The real section 13 holds the placeholder on harness-base but domain items on an app's base branch; each test
        then applies its own change on top of this known starting point. Everything between the "## 13." heading and
        the next level-1/2 heading (or end of file) is replaced.
        """
        path = self.root / "specs/_system/edge-case-catalog.md"
        lines = path.read_text(encoding="utf-8").split("\n")
        starts = [i for i, line in enumerate(lines) if line.startswith("## 13.")]
        self.assertEqual(len(starts), 1, "copied catalog must have exactly one '## 13.' heading")
        start = starts[0]
        end = next((i for i in range(start + 1, len(lines)) if re.match(r"#{1,2} ", lines[i])), len(lines))
        path.write_text("\n".join(lines[:start + 1] + ["", PLACEHOLDER, ""] + lines[end:]), encoding="utf-8")

    def set_base(self, name: str) -> None:
        path = self.root / "CLAUDE.md"
        text = path.read_text(encoding="utf-8")
        new, count = re.subn(r"^- Base branch: `[^`]+`", f"- Base branch: `{name}`", text, flags=re.M)
        self.assertEqual(count, 1, "copied CLAUDE.md must have exactly one '- Base branch:' line")
        path.write_text(new, encoding="utf-8")
        self.assertEqual(base_branch(self.root), name)

    def replace_in_catalog(self, old: str, new: str) -> None:
        path = self.root / "specs/_system/edge-case-catalog.md"
        text = path.read_text(encoding="utf-8")
        self.assertEqual(text.count(old), 1, f"copied catalog must hold {old!r} once")
        path.write_text(text.replace(old, new), encoding="utf-8")

    def test_harness_base_requires_placeholder(self) -> None:
        # Bug caught: on harness-base, an app's domain item replacing the placeholder is not rejected.
        self.set_base("harness-base")
        self.assertEqual(domain_section_problems(self.root), [])
        self.replace_in_catalog(PLACEHOLDER + "\n", self.APP_ITEM + "\n")
        self.assertEqual(domain_section_problems(self.root),
                         ["base branch is harness-base: section 13 must hold '- _(none yet)_'"])

    def test_other_base_branch_requires_only_heading(self) -> None:
        # Bug caught: an app branch with its own domain items fails, or one that lost section 13 passes.
        self.set_base("new-project")
        self.replace_in_catalog(PLACEHOLDER + "\n", self.APP_ITEM + "\n")
        self.assertEqual(domain_section_problems(self.root), [])
        self.replace_in_catalog("## 13. Domain-specific\n", "## 13. Other\n")
        self.assertEqual(domain_section_problems(self.root), ["missing heading '## 13. Domain-specific'"])


if __name__ == "__main__":
    unittest.main()
