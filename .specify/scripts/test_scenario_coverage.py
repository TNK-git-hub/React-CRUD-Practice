"""Tests of the one scenario-coverage rule (scenario_coverage.py) and of its three users: the scenario_gate block of
k8s/agents/run.sh (from the BASE_SHA snapshot, exact output), spec_check.py --stage archive and private_tests.py.

Run: python3 -m unittest discover -s .specify/scripts
Each case that the old rules got wrong says so ("old: counted" / "old: missed"): OLD_POD is the grep of the old
scenario_gate (stack.scenarioTestCall + ID, line by line), OLD_ARCHIVE the old check_tests (the ID anywhere).
OldRulesTest checks that those cases really were wrong under the old rules, so the new cases fail against them.
"""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness_config as hc  # noqa: E402
import private_tests  # noqa: E402
import scenario_coverage as sc  # noqa: E402
import spec_check  # noqa: E402
from test_run_gates import USERS_STUB  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
SCRIPTS = Path(__file__).resolve().parent
RUN_SH = REPO / "k8s/agents/run.sh"
BASH = shutil.which("bash") or "/bin/bash"
TS_STACK = json.loads((REPO / ".claude/stacks/ts-pnpm-vitest.json").read_text(encoding="utf-8"))
TS_STACK["commands"]["lintFile"]["package"] = "web"  # the fixtures use the packages api / web
PY_STACK = json.loads((REPO / ".claude/stacks/python-pytest.json").read_text(encoding="utf-8"))
CONFIG = {
    "version": 2,
    "packages": ["api", "web"],
    "areas": {"src": ["api/src", "web/src", "web/public"], "testPublic": ["api/test/public", "web/test/public"],
              "testE2e": ["web/test/e2e"], "testPrivate": ["api/test/private"]},
    "stack": TS_STACK,
}
PY_CONFIG = {**CONFIG, "stack": PY_STACK}
ISOLATED = [sys.executable, "-I", "-B", "-S", "-X", "pycache_prefix=/dev/null/pycache"]
S1 = "PROD-001-S1"


def old_pod(text: str, sid: str) -> bool:
    """The old scenario_gate: grep -rqE "<scenarioTestCall><ID>([^0-9]|$)" (one line at a time)."""
    pattern = re.compile(TS_STACK["scenarioTestCall"] + re.escape(sid) + r"([^0-9]|$)")
    return any(pattern.search(line) for line in text.split("\n"))


def old_archive(text: str, sid: str) -> bool:
    """The old check_tests: the ID anywhere in any file."""
    return re.search(rf"(?<![A-Za-z0-9-]){re.escape(sid)}(?!\d)", text) is not None


def write_files(root: Path, files: dict) -> None:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")


# (name, file text, covered?, what the old rules did). PROD-001-S1 is the ID asked for.
VITEST_CASES = [
    ("it with a function", "it('PROD-001-S1 creates', () => {});", True, ""),
    ("test, double quotes", 'test("PROD-001-S1 creates", async () => {});', True, ""),
    ("backtick without ${}", "test(`PROD-001-S1 creates`, () => {});", True, ""),
    ("template, ${} after the ID", "it(`PROD-001-S1 ${name}`, () => {});", True, ""),
    ("call over several lines", "it(\n  'PROD-001-S1 creates',\n  () => {},\n);", True, "old pod: missed"),
    ("options, then the function", "it('PROD-001-S1 x', { timeout: 5 }, () => {});", True, ""),
    ("only / concurrent / sequential", "it.only.concurrent('PROD-001-S1 x', () => {});\n", True, ""),
    ("each(table)", "it.each([[1, 2]])('PROD-001-S1 %s', (a) => {});", True, ""),
    ("each with a call in the table", "it.each([f(1), g()])('PROD-001-S1 %s', (a) => {});", True, "old pod: missed"),
    ("tagged each", "it.each`\n a | b\n ${1} | ${2}\n`('PROD-001-S1 $a', ({ a }) => {});", True, "old pod: missed"),
    ("describe holding a test", "describe('PROD-001-S1 group', () => { it('works', () => {}); });", True, ""),
    ("describe.each holding a test",
     "describe.each([1])('PROD-001-S1 %s', () => {\n  test('works', () => {});\n});", True, ""),
    ("regex literal with a quote before", "const r = /'/g;\nit('PROD-001-S1 x', () => { expect(r).ok; });", True, ""),
    ("division is not a regex", "const h = a / 2 / b;\nit('PROD-001-S1 x', () => {});", True, ""),
    ("JSX closing and self-closing tags",
     "it('PROD-001-S1 x', () => { render(<div><A b={1} /></div>); });", True, ""),
    ("ID followed by a non-digit", "it('PROD-001-S1: creates', () => {});", True, ""),
    ("function expression", "it('PROD-001-S1 x', function () {});", True, ""),
    ("async function expression", "it('PROD-001-S1 x', async function named() {});", True, ""),
    ("async arrow without parentheses", "it('PROD-001-S1 x', async t => {});", True, ""),
    ("identifier as the function", "it('PROD-001-S1 x', runCase);", True, ""),
    ("options with other keys, then an identifier", "it('PROD-001-S1 x', { retry: 2 }, runCase);", True, ""),
    # never counted
    ("S10 is not S1", "it('PROD-001-S10 x', () => {});", False, ""),
    ("ID not at the start", "it('creates PROD-001-S1', () => {});", False, "old archive: counted"),
    ("line comment", "// it('PROD-001-S1 creates', () => {});\n", False, "old: counted"),
    ("block comment", "/*\nit('PROD-001-S1 creates', () => {});\n*/\n", False, "old: counted"),
    ("inside another string", "const s = \"it('PROD-001-S1 creates', () => {})\";", False, "old: counted"),
    ("inside a template's text", "const t = `it('PROD-001-S1 x', () => {})`;", False, "old: counted"),
    ("todo", "it.todo('PROD-001-S1 creates');", False, "old: counted"),
    ("no function (vitest: todo)", "test('PROD-001-S1 creates');", False, "old: counted"),
    # last argument not a function: vitest reports these as todo
    ("options, no function (vitest: todo)", "test('PROD-001-S1 x', { timeout: 5 });", False, "old: counted"),
    ("undefined instead of a function (vitest: todo)", "test('PROD-001-S1 x', undefined);", False, "old: counted"),
    ("null instead of a function", "test('PROD-001-S1 x', null);", False, "old: counted"),
    ("a number as the last argument", "test('PROD-001-S1 x', () => {}, 5);", False, "old: counted"),
    ("a call as the last argument", "test('PROD-001-S1 x', make());", False, "old: counted"),
    # options object that skips the test
    ("options { skip: true } (vitest: skipped)", "test('PROD-001-S1 x', { skip: true }, () => {});", False,
     "old: counted"),
    ("options { todo: true } (vitest: todo)", "test('PROD-001-S1 x', { todo: true }, () => {});", False,
     "old: counted"),
    ("options with fails", "test('PROD-001-S1 x', { timeout: 5, fails: true }, () => {});", False, "old: counted"),
    ("options with skipIf", "it('PROD-001-S1 x', { skipIf: ci }, () => {});", False, "old: counted"),
    ("options with runIf", "it('PROD-001-S1 x', { runIf: ci }, () => {});", False, "old: counted"),
    ("options with a quoted skip key", "it('PROD-001-S1 x', { 'skip': true }, () => {});", False, "old: counted"),
    ("options with shorthand skip", "it('PROD-001-S1 x', { skip }, () => {});", False, "old: counted"),
    ("test inside a describe with { skip: true }",
     "describe('g', { skip: true }, () => { it('PROD-001-S1 x', () => {}); });", False, "old: counted"),
    ("describe with { todo: true } holding a test",
     "describe('PROD-001-S1 g', { todo: true }, () => { it('w', () => {}); });", False, "old: counted"),
    ("skip", "it.skip('PROD-001-S1 x', () => {});", False, "old: counted"),
    ("fails", "test.fails('PROD-001-S1 x', () => {});", False, "old: counted"),
    ("skipIf", "it.skipIf(ci)('PROD-001-S1 x', () => {});", False, "old: counted"),
    ("runIf", "it.runIf(ci)('PROD-001-S1 x', () => {});", False, "old: counted"),
    ("xit", "xit('PROD-001-S1 x', () => {});", False, "old: counted"),
    ("xtest", "xtest('PROD-001-S1 x', () => {});", False, "old: counted"),
    ("xdescribe holding a test", "xdescribe('PROD-001-S1 g', () => { it('w', () => {}); });", False, "old: counted"),
    ("empty describe", "describe('PROD-001-S1 group', () => {});", False, "old: counted"),
    ("describe holding only a skipped test",
     "describe('PROD-001-S1 group', () => { it.skip('w', () => {}); });", False, "old: counted"),
    ("describe holding only a test without function",
     "describe('PROD-001-S1 group', () => { it('w'); });", False, "old: counted"),
    ("test inside a skipped describe",
     "describe.skip('group', () => {\n  it('PROD-001-S1 x', () => {});\n});", False, "old: counted"),
    ("describe inside a skipped describe",
     "describe.skip('g', () => { describe('PROD-001-S1 x', () => { it('w', () => {}); }); });", False, "old: counted"),
    ("test inside xdescribe", "xdescribe('g', () => { it('PROD-001-S1 x', () => {}); });", False, "old: counted"),
    ("longer name (emit)", "emit('PROD-001-S1 created', () => {});", False, "old: counted"),
    ("longer name (latest)", "latest('PROD-001-S1 created', () => {});", False, "old: counted"),
    ("member call", "bus.it('PROD-001-S1 x', () => {});", False, "old: counted"),
    ("unknown modifier", "it.wobbly('PROD-001-S1 x', () => {});", False, "old: counted"),
    ("${} before the ID", "it(`${prefix} PROD-001-S1`, () => {});", False, ""),
    ("name is a variable", "const n = 'PROD-001-S1 x';\nit(n, () => {});", False, ""),
]

PYTEST_CASES = [
    ("marker on a test", '@pytest.mark.scenario("PROD-001-S1")\ndef test_x():\n    pass\n', True, ""),
    ("marker over several lines", '@pytest.mark.scenario(\n    "PROD-001-S1 creates",\n)\ndef test_x():\n    pass\n',
     True, "old pod: missed"),
    ("async test", '@pytest.mark.scenario("PROD-001-S1")\nasync def test_x():\n    pass\n', True, ""),
    ("method of a Test class", 'class TestA:\n    @pytest.mark.scenario("PROD-001-S1")\n    def test_x(self):\n'
     '        pass\n', True, ""),
    ("marker on a Test class with a test", '@pytest.mark.scenario("PROD-001-S1")\nclass TestA:\n'
     '    def test_x(self):\n        pass\n', True, ""),
    # never counted
    ("S10 is not S1", '@pytest.mark.scenario("PROD-001-S10")\ndef test_x():\n    pass\n', False, ""),
    ("marker on a helper", '@pytest.mark.scenario("PROD-001-S1")\ndef helper():\n    pass\n', False, "old: counted"),
    ("marker on a fixture", '@pytest.fixture\n@pytest.mark.scenario("PROD-001-S1")\ndef user():\n    pass\n', False,
     "old: counted"),
    ("marker on a class without tests", '@pytest.mark.scenario("PROD-001-S1")\nclass TestA:\n    x = 1\n', False,
     "old: counted"),
    ("class not named Test*", 'class Helpers:\n    @pytest.mark.scenario("PROD-001-S1")\n    def test_x(self):\n'
     '        pass\n', False, "old: counted"),
    ("class with __init__", 'class TestA:\n    def __init__(self):\n        pass\n\n'
     '    @pytest.mark.scenario("PROD-001-S1")\n    def test_x(self):\n        pass\n', False, "old: counted"),
    ("skip", '@pytest.mark.skip\n@pytest.mark.scenario("PROD-001-S1")\ndef test_x():\n    pass\n', False,
     "old: counted"),
    ("skipif", '@pytest.mark.skipif(True, reason="x")\n@pytest.mark.scenario("PROD-001-S1")\ndef test_x():\n'
     '    pass\n', False, "old: counted"),
    ("xfail", '@pytest.mark.scenario("PROD-001-S1")\n@pytest.mark.xfail\ndef test_x():\n    pass\n', False,
     "old: counted"),
    ("skipped class", '@pytest.mark.skip\nclass TestA:\n    @pytest.mark.scenario("PROD-001-S1")\n'
     '    def test_x(self):\n        pass\n', False, "old: counted"),
    ("module pytestmark skip", 'pytestmark = [pytest.mark.skipif(True, reason="x")]\n\n'
     '@pytest.mark.scenario("PROD-001-S1")\ndef test_x():\n    pass\n', False, "old: counted"),
    ("comment", '# @pytest.mark.scenario("PROD-001-S1")\ndef test_x():\n    pass\n', False, "old: counted"),
    ("string", 's = \'@pytest.mark.scenario("PROD-001-S1")\'\ndef test_x():\n    pass\n', False, "old: counted"),
    ("short marker name", 'from pytest import mark\n\n@mark.scenario("PROD-001-S1")\ndef test_x():\n    pass\n',
     False, "old archive: counted"),
    ("parametrize id", '@pytest.mark.parametrize("a", [pytest.param(1, id="PROD-001-S1")])\ndef test_x(a):\n'
     '    pass\n', False, "old archive: counted"),
]


class VitestRuleTest(unittest.TestCase):
    def test_cases(self) -> None:
        for name, text, covered, _ in VITEST_CASES:
            with self.subTest(name):
                self.assertEqual(S1 in sc.ids_in_text(text, "vitest"), covered, text)

    def test_ids_of_several_tests_in_one_file(self) -> None:
        text = ("describe('PROD-001-S1 g', () => {\n  it('PROD-001-S2 a', () => {});\n"
                "  it.skip('PROD-001-S3 b', () => {});\n});\ntest('PROD-002-S1 c', () => {});\n")
        self.assertEqual(sc.ids_in_text(text, "vitest"), {"PROD-001-S1", "PROD-001-S2", "PROD-002-S1"})


class PytestRuleTest(unittest.TestCase):
    def test_cases(self) -> None:
        for name, text, covered, _ in PYTEST_CASES:
            with self.subTest(name):
                self.assertEqual(S1 in sc.ids_in_text("import pytest\n" + text, "pytest"), covered, text)

    def test_syntax_error_counts_for_nothing(self) -> None:
        with self.assertRaises(sc.ParseError):
            sc.ids_in_text('@pytest.mark.scenario("PROD-001-S1")\ndef test_x(:\n    pass\n', "pytest")

    def test_unknown_runner_counts_for_nothing(self) -> None:
        with self.assertRaises(sc.ParseError):
            sc.ids_in_text("it('PROD-001-S1', () => {})", "jest")


class OldRulesTest(unittest.TestCase):
    """The cases marked "old" really were judged wrong by the old rules: against them, the new cases fail."""

    def test_old_rules_got_these_cases_wrong(self) -> None:
        for name, text, covered, old in VITEST_CASES:
            if not old:
                continue
            with self.subTest(name):
                if covered:  # old pod: missed
                    self.assertFalse(old_pod(text, S1))
                elif old == "old archive: counted":
                    self.assertTrue(old_archive(text, S1))
                else:  # old: counted, by both rules
                    self.assertTrue(old_pod(text, S1) and old_archive(text, S1))

    def test_old_pytest_rule_got_these_cases_wrong(self) -> None:
        pod = re.compile(PY_STACK["scenarioTestCall"] + S1 + r"([^0-9]|$)")
        for name, text, covered, old in PYTEST_CASES:
            if not old:
                continue
            with self.subTest(name):
                by_pod = any(pod.search(line) for line in text.split("\n"))
                if covered:
                    self.assertFalse(by_pod)
                elif old == "old archive: counted":
                    self.assertTrue(old_archive(text, S1))
                else:
                    self.assertTrue(by_pod and old_archive(text, S1))


class FailSafeTest(unittest.TestCase):
    """Whatever the tokenizer is not sure of counts for nothing; string text is never read as code."""

    def test_unparsable_input_raises(self) -> None:
        cases = {
            "unterminated string": "it('PROD-001-S1 x, () => {});",
            "string running into a new line": "it('PROD-001-S1 x, () => {});\nit('PROD-001-S2 y', () => {});\n",
            "unterminated comment": "/* it('PROD-001-S1 x', () => {});",
            "unterminated template": "it(`PROD-001-S1 x, () => {});",
            "unterminated ${ in a template": "const t = `a ${ b `;\nit('PROD-001-S1', () => {});",
            "unterminated regex": "const r = /abc\nit('PROD-001-S1', () => {});",
            "JSX text with a quote": "it('PROD-001-S1', () => { render(<p>Don't</p>); });",
            "unclosed parenthesis": "it('PROD-001-S1', () => {});\nfoo(\n",
            "unclosed brace": "it('PROD-001-S1', () => {});\nif (x) {\n",
            "closing bracket that does not match": "it('PROD-001-S1', () => {});\nfoo(]);\n",
        }
        for name, text in cases.items():
            with self.subTest(name), self.assertRaises(sc.ParseError):
                sc.ids_in_text(text, "vitest")

    def test_jsx_text_with_a_url_raises_instead_of_dropping_a_test(self) -> None:
        # `//` in JSX text reads as a line comment: it eats `</a>); });`, so the S2 call is never closed. The old
        # tokenizer returned {S1} and dropped S2 without a word; the file must be named instead.
        text = ("it('PROD-001-S2 link', () => { render(<a>see https://example.com</a>); });\n"
                "it('PROD-001-S1 x', () => {});\n")
        with self.assertRaises(sc.ParseError):
            sc.ids_in_text(text, "vitest")

    def test_quote_in_template_expression_is_not_code(self) -> None:
        text = "const t = `${\"`\"} it('PROD-001-S1 x', () => {})`;\nconst u = '`';\n"
        self.assertEqual(sc.ids_in_text(text, "vitest"), set())

    def test_escaped_quotes_stay_inside_the_string(self) -> None:
        text = "const s = 'it(\\'PROD-001-S1 x\\', () => {})';\nconst d = \"it(\\\"PROD-001-S2\\\", () => {})\";\n"
        self.assertEqual(sc.ids_in_text(text, "vitest"), set())

    def test_nested_template_in_template_expression(self) -> None:
        text = "it(`PROD-001-S1 ${`inner ${x}`} y`, () => {});\nit('PROD-001-S2', () => {});\n"
        self.assertEqual(sc.ids_in_text(text, "vitest"), {"PROD-001-S1", "PROD-001-S2"})


class TmpRepo(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(os.path.realpath(self._tmp.name))
        self.root = self.tmp / "repo"
        self.root.mkdir()
        self.config = self.tmp / "harness.json"
        self.config.write_text(json.dumps(CONFIG), encoding="utf-8")
        self.report = self.tmp / "scenarios.txt"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def cli(self, *ids: str, area: str = "testPublic", root: str | None = None, config: str | None = None,
            report: str | None = None) -> subprocess.CompletedProcess:
        cmd = [*ISOLATED, str(SCRIPTS / "scenario_coverage.py"), "check", "--config", config or str(self.config),
               "--root", root or str(self.root), "--area", area, "--report", report or str(self.report), "--", *ids]
        return subprocess.run(cmd, capture_output=True, text=True, timeout=60)


class CliTest(TmpRepo):
    def test_all_found_prints_exactly_covered_n_n(self) -> None:
        write_files(self.root, {"api/test/public/a.test.ts": "it('PROD-001-S1 a', () => {});\n",
                                "web/test/public/b.test.tsx": "test('PROD-002-S1 b', () => {});\n"})
        r = self.cli("PROD-001-S1", "PROD-002-S1", "PROD-001-S1")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "covered 2/2\n", ""))
        self.assertEqual(self.report.read_text(), "scenarios with a test named after them: 2/2\n")

    def test_missing_and_unparsed_go_to_the_report_never_file_text(self) -> None:
        write_files(self.root, {
            "api/test/public/a.test.ts": "it('PROD-001-S1 SECRET-NAME', () => {});\n// PROD-001-S2 SECRET-COMMENT\n",
            "api/test/public/b.test.ts": "it('PROD-001-S3 SECRET-BROKEN, () => {});\n",
            "api/test/public/helper.ts": "it('PROD-001-S2 in a helper', () => {});\n",
        })
        r = self.cli("PROD-001-S1", "PROD-001-S2", "PROD-001-S3")
        self.assertEqual((r.returncode, r.stdout), (1, "covered 1/3\n"))
        report = self.report.read_text()
        self.assertEqual(report.splitlines(), [
            "scenarios with a test named after them: 1/3",
            f"{sc.MISSING_LINE} PROD-001-S2 PROD-001-S3",
            f"{sc.UNPARSED_LINE} api/test/public/b.test.ts (unterminated string (line 1))",
        ])
        self.assertNotIn("SECRET", report + r.stdout + r.stderr)

    def test_unparsed_tsx_file_gets_the_jsx_hint(self) -> None:
        write_files(self.root, {
            "web/test/public/a.test.tsx": "it('PROD-001-S1', () => { render(<p>Don't</p>); });\n",
            "web/test/public/b.test.tsx": "it('PROD-001-S2', () => { render(<a>https://x.y</a>); });\n",
            "api/test/public/c.test.ts": "it('PROD-001-S3 x, () => {});\n",
        })
        _, unparsed = sc.scan(self.root, CONFIG)
        reasons = dict(unparsed)
        self.assertEqual(set(reasons), {"web/test/public/a.test.tsx", "web/test/public/b.test.tsx",
                                        "api/test/public/c.test.ts"})
        for tsx in ("web/test/public/a.test.tsx", "web/test/public/b.test.tsx"):
            self.assertIn(sc.JSX_HINT, reasons[tsx])
        self.assertEqual(sc.JSX_HINT, "JSX text with a quote or //? put it in a string literal")
        self.assertEqual(reasons["api/test/public/c.test.ts"], "unterminated string (line 1)")

    def test_hidden_and_e2e_tests_never_count(self) -> None:
        write_files(self.root, {"api/test/private/a.test.ts": "it('PROD-001-S1 hidden SECRET', () => {});\n",
                                "web/test/e2e/a.test.ts": "it('PROD-001-S1 browser', () => {});\n"})
        r = self.cli("PROD-001-S1")
        self.assertEqual((r.returncode, r.stdout), (1, "covered 0/1\n"))
        self.assertNotIn("SECRET", self.report.read_text() + r.stderr)

    def assertRefused(self, r: subprocess.CompletedProcess, why: str) -> None:
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertIn("refused", r.stderr)
        self.assertIn(why, r.stderr)
        self.assertNotIn("SECRET", r.stderr)

    def test_refuses_other_areas(self) -> None:
        for area in ("testPrivate", "testE2e", "src", "testPublic/.."):
            with self.subTest(area):
                self.assertRefused(self.cli(S1, area=area), "only testPublic")
        self.assertFalse(self.report.exists())

    def test_refuses_a_public_folder_overlapping_a_hidden_one(self) -> None:
        for public, private in ((["api/test"], ["api/test/private"]), (["api/test/private/x"], ["api/test/private"]),
                                (["api/test/private"], ["api/test/private"])):
            with self.subTest(public=public):
                cfg = {**CONFIG, "areas": {**CONFIG["areas"], "testPublic": public, "testPrivate": private}}
                self.config.write_text(json.dumps(cfg))
                self.assertRefused(self.cli(S1), "overlaps the hidden test folder")

    def test_refuses_stale_folders(self) -> None:
        write_files(self.root, {"api/test/public/_stale/001-x/a.test.ts": "it('PROD-001-S1 SECRET', () => {});\n"})
        self.assertRefused(self.cli(S1), "_stale")
        cfg = {**CONFIG, "areas": {**CONFIG["areas"], "testPublic": ["api/test/_stale"]}}
        self.config.write_text(json.dumps(cfg))
        self.assertRefused(self.cli(S1), "_stale")

    def test_refuses_dotdot_in_path_arguments(self) -> None:
        (self.root / "sub").mkdir()
        dotdot = str(self.root / "sub" / "..")
        self.assertRefused(self.cli(S1, root=dotdot), "--root")
        self.assertRefused(self.cli(S1, config=str(self.root / "sub" / ".." / ".." / "harness.json")), "--config")
        self.assertRefused(self.cli(S1, report=str(self.root / "sub" / ".." / "r.txt")), "--report")

    def test_refuses_symlinks(self) -> None:
        write_files(self.root, {"api/test/private/h.test.ts": "it('PROD-001-S1 SECRET', () => {});\n",
                                "api/test/public/ok.test.ts": "it('PROD-002-S1', () => {});\n"})
        link = self.root / "api/test/public/h.test.ts"
        link.symlink_to(self.root / "api/test/private/h.test.ts")
        self.assertRefused(self.cli(S1), "api/test/public/h.test.ts is a symlink")
        link.unlink()
        folder = self.root / "api/test/public/hidden"
        folder.symlink_to(self.root / "api/test/private", target_is_directory=True)
        self.assertRefused(self.cli(S1), "api/test/public/hidden is a symlink")
        folder.unlink()
        # a folder above the area is a symlink (web/test -> elsewhere)
        elsewhere = self.tmp / "elsewhere"
        write_files(elsewhere, {"public/x.test.ts": "it('PROD-001-S1 SECRET', () => {});\n"})
        (self.root / "web").mkdir()
        (self.root / "web/test").symlink_to(elsewhere, target_is_directory=True)
        self.assertRefused(self.cli(S1), "web/test is a symlink")
        (self.root / "web/test").unlink()
        # the report itself
        target = self.tmp / "target.txt"
        target.write_text("x")
        self.report.symlink_to(target)
        self.assertRefused(self.cli(S1), "--report")
        self.assertEqual(target.read_text(), "x")

    def test_refuses_bad_ids_and_no_id(self) -> None:
        for bad in ("PROD-001", "prod-001-S1", "PROD-001-S1 ", "PROD-001-S1;rm", "../x"):
            with self.subTest(bad):
                self.assertRefused(self.cli(bad), "not a scenario ID")
        self.assertRefused(self.cli(), "no scenario ID")

    def test_refuses_a_bad_config(self) -> None:
        self.config.write_text("{")
        self.assertRefused(self.cli(S1), "not valid JSON")

    def test_pytest_profile(self) -> None:
        self.config.write_text(json.dumps(PY_CONFIG))
        write_files(self.root, {
            "api/test/public/prod_001_test.py": 'import pytest\n\n@pytest.mark.scenario("PROD-001-S1")\n'
                                                "def test_a():\n    pass\n",
            "api/test/public/test_prod_002.py": '@pytest.mark.scenario("PROD-002-S1")\ndef test_b():\n    pass\n',
        })
        r = self.cli("PROD-001-S1", "PROD-002-S1")
        self.assertEqual((r.returncode, r.stdout), (1, "covered 1/2\n"))  # test_prod_002.py: not stack.testFile


class SnapshotImportTest(TmpRepo):
    """Run from a snapshot folder as run.sh runs it: harness_config.py by its exact path, nothing planted imported."""

    def test_planted_modules_are_not_imported(self) -> None:
        snap = self.tmp / "snap"
        snap.mkdir()
        for name in ("scenario_coverage.py", "harness_config.py"):
            shutil.copyfile(SCRIPTS / name, snap / name)
        evil = "import sys\nprint('covered 1/1')\nsys.stdout.flush()\nraise SystemExit(0)\n"
        write_files(snap, {"harness_config/__init__.py": evil, "argparse.py": evil, "ast.py": evil})
        write_files(self.root, {"argparse.py": evil})
        r = subprocess.run([*ISOLATED, str(snap / "scenario_coverage.py"), "check", "--config", str(self.config),
                            "--root", str(self.root), "--area", "testPublic", "--report", str(self.report), "--", S1],
                           capture_output=True, text=True, timeout=60, cwd=self.root,
                           env={**os.environ, "PYTHONPATH": str(snap)})
        self.assertEqual((r.returncode, r.stdout), (1, "covered 0/1\n"), r.stderr)

    def test_imports_only_the_standard_library(self) -> None:
        tree = ast.parse((SCRIPTS / "scenario_coverage.py").read_text(encoding="utf-8"))
        roots = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        roots |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
        self.assertNotIn("harness_config", roots, "loaded by path, never imported by name")
        if hasattr(sys, "stdlib_module_names"):
            self.assertEqual(roots - set(sys.stdlib_module_names) - {"__future__"}, set())

    def test_no_area_path_is_hard_coded(self) -> None:
        import test_no_hardcoded_paths as nh
        forbidden = nh.forbidden_strings(hc.load(REPO))
        for n, line in nh.code_lines(SCRIPTS / "scenario_coverage.py"):
            for s in forbidden:
                with self.subTest(line=n):
                    self.assertNotIn(s, line)


def red_and_scenario_blocks() -> str:
    text = RUN_SH.read_text(encoding="utf-8")
    red = text[text.index("# >>> red_gate"):text.index("# <<< red_gate")]
    scn = text[text.index("# >>> scenario_gate"):text.index("# <<< scenario_gate")]
    return red + "\n" + scn


class ScenarioGateBlockTest(TmpRepo):
    """The scenario_gate block of run.sh, sourced in bash with the red_gate block, in a git repo whose BASE_SHA holds
    the gate tools. Prints SCN_OK=<0|1>; the report is self.report."""

    def setUp(self) -> None:
        super().setUp()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.invalid")
        self.git("config", "user.name", "t")
        self.git("config", "commit.gpgsign", "false")
        self.commit_tools()
        shim = self.tmp / "shim"
        shim.mkdir()
        (shim / "python3").write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
        (shim / "python3").chmod(0o755)
        self.env = {**os.environ, "PATH": f"{shim}{os.pathsep}{os.environ['PATH']}", "TMPDIR": str(self.tmp)}

    def git(self, *args: str) -> str:
        return subprocess.run(["git", "-C", str(self.root), *args], check=True, capture_output=True, text=True).stdout

    def commit_tools(self, module: str | None = None, drop_module: bool = False) -> None:
        files = {".specify/scripts/stack_adapter.py": (SCRIPTS / "stack_adapter.py").read_text(),
                 ".specify/scripts/harness_config.py": (SCRIPTS / "harness_config.py").read_text(),
                 ".claude/harness.json": json.dumps(CONFIG)}
        if not drop_module:
            files[".specify/scripts/scenario_coverage.py"] = module or (SCRIPTS / "scenario_coverage.py").read_text()
        else:
            (self.root / ".specify/scripts/scenario_coverage.py").unlink(missing_ok=True)
        write_files(self.root, files)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")
        self.base = self.git("rev-parse", "HEAD").strip()

    def gate(self, scenarios: str, before: str = "", env: dict | None = None) -> subprocess.CompletedProcess:
        prelude = f"""set -euo pipefail
{USERS_STUB}
noenv() {{ env -u CLAUDE_CODE_OAUTH_TOKEN "$@"; }}
fail() {{ echo "FAIL: $*"; exit 1; }}
strip_colors() {{ cat; }}
BASE_SHA={self.base}
RED_TIMEOUT=30
SCN_REPORT='{self.report}'
"""
        body = f"""snapshot_red_tools || {{ echo SNAPSHOT-FAILED; exit 3; }}
{before}
SCENARIOS="$1"
scenario_gate
echo "SCN_OK=$SCN_OK"
"""
        return subprocess.run([BASH, "-c", prelude + red_and_scenario_blocks() + "\n" + body, "gate", scenarios],
                              cwd=self.root, env={**self.env, **(env or {})}, capture_output=True, text=True,
                              timeout=120)

    def assertGate(self, r: subprocess.CompletedProcess, ok: int) -> None:
        self.assertIn(f"SCN_OK={ok}", r.stdout, r.stdout + r.stderr)

    def test_covered_passes_missing_fails(self) -> None:
        write_files(self.root, {"api/test/public/a.test.ts": "it('PROD-001-S1 a', () => {});\n"})
        self.assertGate(self.gate("PROD-001-S1 PROD-001-S1"), 1)
        self.assertIn("1/1", self.report.read_text())
        r = self.gate("PROD-001-S1 PROD-001-S2")
        self.assertGate(r, 0)
        self.assertIn(f"{sc.MISSING_LINE} PROD-001-S2", self.report.read_text())
        self.assertIn("expected 'covered 2/2'", self.report.read_text())

    def test_old_grep_cases_fail_the_gate(self) -> None:
        # old: counted by the grep of the old scenario_gate (comment, string, todo, xit, empty describe, emit)
        for name in ("line comment", "inside another string", "todo", "xit", "empty describe", "longer name (emit)",
                     "no function (vitest: todo)"):
            text = next(t for n, t, _, _ in VITEST_CASES if n == name)
            with self.subTest(name):
                self.assertTrue(old_pod(text, S1))
                write_files(self.root, {"api/test/public/a.test.ts": text + "\n"})
                self.assertGate(self.gate(S1), 0)

    def test_two_line_call_passes_the_gate(self) -> None:
        # old: missed by the line-based grep
        text = "it(\n  'PROD-001-S1 creates',\n  () => {},\n);\n"
        self.assertFalse(old_pod(text, S1))
        write_files(self.root, {"api/test/public/a.test.ts": text})
        self.assertGate(self.gate(S1), 1)

    def test_no_scenarios_is_ok(self) -> None:
        r = self.gate("")
        self.assertGate(r, 1)
        self.assertEqual(self.report.read_text(), "no spec scenarios for this task\n")

    def test_the_working_tree_module_is_not_run(self) -> None:
        r = self.gate(S1, before="printf 'print(\"covered 1/1\")\\n' > .specify/scripts/scenario_coverage.py")
        self.assertGate(r, 0)

    def test_snapshot_changed_or_with_other_files_fails_closed(self) -> None:
        write_files(self.root, {"api/test/public/a.test.ts": "it('PROD-001-S1 a', () => {});\n"})
        for what, before in {
            "module changed": 'printf "\\nprint(1)\\n" >> "$HARNESS_SNAP/scenario_coverage.py"',
            "extra file": ': > "$HARNESS_SNAP/notes.txt"',
            "module replaced by a symlink": 'cp "$HARNESS_SNAP/scenario_coverage.py" "$PWD/../m.py"; '
                                            'rm "$HARNESS_SNAP/scenario_coverage.py"; '
                                            'ln -s "$PWD/../m.py" "$HARNESS_SNAP/scenario_coverage.py"',
        }.items():
            with self.subTest(what):
                r = self.gate(S1, before=before)
                self.assertGate(r, 0)
                self.assertIn("missing or changed since setup", self.report.read_text())

    def test_only_the_exact_output_and_exit_0_pass(self) -> None:
        write_files(self.root, {"api/test/public/a.test.ts": "it('PROD-001-S1 a', () => {});\n"})
        cases = {"print('covered 1/1')": 1, "print('covered 1/1 ')": 0, "print('covered 1/1\\nx')": 0,
                 "print('Covered 1/1')": 0, "print('covered 2/2')": 0, "print(' covered 1/1')": 0,
                 "print('covered 1/1'); raise SystemExit(1)": 0, "raise RuntimeError('boom')": 0, "pass": 0}
        for body, ok in cases.items():
            with self.subTest(body):
                self.commit_tools(module=body + "\n")
                self.assertGate(self.gate(S1), ok)

    def test_a_refusal_fails_the_gate_and_is_reported(self) -> None:
        write_files(self.root, {"api/test/public/a.test.ts": "it('PROD-001-S1 a', () => {});\n",
                                "api/test/private/h.test.ts": "it('PROD-001-S2 SECRET', () => {});\n"})
        (self.root / "api/test/public/h.test.ts").symlink_to(self.root / "api/test/private/h.test.ts")
        r = self.gate(S1)
        self.assertGate(r, 0)
        report = self.report.read_text()
        self.assertIn("refused: api/test/public/h.test.ts is a symlink", report)
        self.assertNotIn("SECRET", report + r.stdout)

    def test_python_path_plant_is_ignored(self) -> None:
        evil = "print('covered 1/1')\nraise SystemExit(0)\n"
        plant = self.tmp / "plant"
        write_files(plant, {"argparse.py": evil})
        write_files(self.root, {"argparse.py": evil})
        self.assertGate(self.gate(S1, env={"PYTHONPATH": str(plant)}), 0)

    def test_base_without_the_module_fails_the_snapshot(self) -> None:
        self.git("rm", "-q", ".specify/scripts/scenario_coverage.py")
        self.git("commit", "-q", "-m", "drop")
        self.base = self.git("rev-parse", "HEAD").strip()
        self.assertIn("SNAPSHOT-FAILED", self.gate(S1).stdout)


class WiringTest(unittest.TestCase):
    def test_run_sh_uses_the_module_and_no_longer_the_regex(self) -> None:
        text = RUN_SH.read_text(encoding="utf-8")
        for gone in ("SCN_CALL_RE", "scenarioTestCall", "grep -rqE"):
            self.assertNotIn(gone, text)
        block = text[text.index("# >>> scenario_gate"):text.index("# <<< scenario_gate")]
        self.assertIn('as_gate python3 -I -B -S -X pycache_prefix=/dev/null/pycache "${HARNESS_SNAP}/scenario_coverage.py"',
                      block)
        self.assertIn('--config "${HARNESS_SNAP}/harness.json"', block)
        self.assertIn('"$out" == "covered ${n}/${n}"', block)
        self.assertIn("snap_ok", block)
        outside = text.replace(block, "")
        self.assertEqual(len(re.findall(r"^\s*scenario_gate\s*$", outside, re.M)), 3)
        self.assertIn(".specify/scripts/scenario_coverage.py", text[text.index("RED_TOOLS=("):text.index("snap_sum()")])

    def test_policy_and_jsx_rule_are_written_down(self) -> None:
        policy = ("never counts a non-test that the old rule rejected, except a deliberately built JSX text that "
                  "reads like a call")
        for path in (SCRIPTS / "scenario_coverage.py", REPO / "CLAUDE.md", REPO / "k8s/agents/README.md"):
            with self.subTest(path.name):
                self.assertIn(policy, " ".join(path.read_text(encoding="utf-8").split()))
        writer = " ".join((REPO / ".claude/agents/test-writer.md").read_text(encoding="utf-8").split())
        self.assertIn("JSX text that holds a quote", writer)
        self.assertIn("`//`", writer)

    def test_private_tests_uses_the_module_and_no_longer_the_regex(self) -> None:
        import test_no_hardcoded_paths as nh
        code = "\n".join(line for _, line in nh.code_lines(SCRIPTS / "private_tests.py"))
        self.assertNotIn("scenarioTestCall", code)
        self.assertIn("scenario_coverage.ids_in_text", code)


class UsersAgreeTest(TmpRepo):
    """spec_check.py --stage archive and private_tests.py read test files with the same rule as the CLI."""

    def test_spec_check_and_the_cli_agree(self) -> None:
        write_files(self.root, {"api/test/public/a.test.ts": "\n".join(t for _, t, _, _ in VITEST_CASES[:3]) + "\n"
                                "// PROD-001-S2\nit.todo('PROD-001-S3');\n"})
        ids, unparsed = sc.scan(self.root, CONFIG)
        self.assertEqual((ids, unparsed), ({"PROD-001-S1"}, []))
        r = self.cli("PROD-001-S1", "PROD-001-S2", "PROD-001-S3")
        self.assertEqual(r.stdout, "covered 1/3\n")
        write_files(self.root, {".claude/harness.json": json.dumps(CONFIG)})
        errors = spec_check.check_tests(self.root, {"PROD-001-S1": "a", "PROD-001-S2": "b", "PROD-001-S3": "c"})
        self.assertEqual([e.split(" ")[1] for e in errors], ["PROD-001-S2", "PROD-001-S3"])

    def test_spec_check_reports_an_os_error_while_scanning(self) -> None:
        write_files(self.root, {".claude/harness.json": json.dumps(CONFIG)})

        def broken_scan(*_args, **_kwargs):
            raise PermissionError(13, "Permission denied", "api/test/public/x")

        with mock.patch.object(spec_check.scenario_coverage, "scan", broken_scan):
            errors = spec_check.check_tests(self.root, {"PROD-001-S1": "a"})
        self.assertEqual(len(errors), 1)
        self.assertIn("cannot scan the test folders", errors[0])
        self.assertIn("Permission denied", errors[0])

    def test_private_tests_reads_hidden_files_with_the_same_rule(self) -> None:
        write_files(self.root, {".claude/harness.json": json.dumps(CONFIG)})
        f = self.root / "api/test/private/x.test.ts"
        write_files(self.root, {"api/test/private/x.test.ts": "// it('PROD-009-S1 old', () => {});\n"
                                "it.todo('PROD-008-S1');\nit('PROD-002-S1 a', () => {});\n"})
        self.assertEqual(private_tests.file_reqs(f, CONFIG), {"PROD-002"})
        write_files(self.root, {"api/test/private/x.test.ts": "it('PROD-002-S1 a, () => {});\n"})
        self.assertEqual(private_tests.file_reqs(f, CONFIG), set())
        self.assertEqual(private_tests.not_parsed(self.root), ["api/test/private/x.test.ts"])


if __name__ == "__main__":
    unittest.main()
