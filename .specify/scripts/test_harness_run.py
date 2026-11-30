"""Tests for harness_run.py: argument checks, the argv it builds from each stack profile, and real pytest runs.

Run: python3 -m unittest discover -s .specify/scripts
Each test builds a throwaway project (a copy of harness_run.py, harness_config.py and stack_adapter.py in
<tmp>/.specify/scripts, a harness.json with the repo's areas and one library profile) and runs the copied script with
`python3 -I` as a subprocess, so its root is the throwaway project. ts-pnpm-vitest: a fake `pnpm` on PATH logs every
call (argv, cwd, the names of its environment variables) to a file named in the fake itself (the runner environment is
an allow-list) and writes a vitest JSON report. python-pytest: real pytest through a `python3` shim (skipped without
pytest, a failure with HARNESS_REQUIRE_PYTEST=1). Never touches the repo's test folders.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_stack_adapter as tsa  # noqa: E402  (pytest helpers: require_pytest, python3_shim, write_project)

REPO = Path(__file__).resolve().parents[2]
SCRIPTS = ("harness_run.py", "harness_config.py", "stack_adapter.py")
PROFILE = {n: json.loads((REPO / f".claude/stacks/{n}.json").read_text(encoding="utf-8"))
           for n in ("ts-pnpm-vitest", "python-pytest")}
PRIV = "/".join(["test", "private"])  # the hidden-test folder inside a package of the repo's harness.json

FAKE_PNPM = """#!{python}
import json, os, sys
argv = sys.argv[1:]
with open({log!r}, "a") as f:
    f.write(json.dumps({{"argv": argv, "cwd": os.getcwd(), "env": sorted(os.environ)}}) + "\\n")
for a in argv:
    if a.startswith("--outputFile.json="):
        with open(a.split("=", 1)[1], "w") as r:
            json.dump({{"numFailedTests": 0, "numPassedTests": 1,
                       "testResults": [{{"name": "x", "status": "passed", "assertionResults": [{{"status": "passed"}}]}}]}}, r)
fail = open({fail!r}).read().split() if os.path.exists({fail!r}) else []
sys.exit(3 if any(a in fail for a in argv) else 0)
"""


class Base(unittest.TestCase):
    profile = "ts-pnpm-vitest"

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()
        self.root = self.tmp / "proj"
        scripts = self.root / ".specify/scripts"
        scripts.mkdir(parents=True)
        for s in SCRIPTS:
            shutil.copy(REPO / ".specify/scripts" / s, scripts / s)
        config = json.loads((REPO / ".claude/harness.json").read_text(encoding="utf-8"))
        config["stack"] = PROFILE[self.profile]
        self.config = config
        (self.root / ".claude").mkdir()
        (self.root / ".claude/harness.json").write_text(json.dumps(config), encoding="utf-8")
        (self.root / config["stack"]["appMarker"]).write_text("")
        for area in config["areas"]["testPublic"] + config["areas"]["testPrivate"]:
            (self.root / area).mkdir(parents=True, exist_ok=True)
        self.log = self.tmp / "calls.jsonl"
        self.fail_file = self.tmp / "fail.txt"
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        pnpm = bin_dir / "pnpm"
        pnpm.write_text(FAKE_PNPM.format(python=sys.executable, log=str(self.log), fail=str(self.fail_file)))
        pnpm.chmod(0o755)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST")}
        self.env.update(PATH=f"{bin_dir}{os.pathsep}{self.env.get('PATH', '')}", CLAUDE_CODE_OAUTH_TOKEN="secret")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def put(self, rel: str, text: str = "") -> Path:
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        return p

    def fail_on(self, *args: str) -> None:
        self.fail_file.write_text("\n".join(args))

    def hr(self, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
        # -I, as guard.mjs requires: isolated mode, the script finds its sibling modules by its own path
        return subprocess.run([sys.executable, "-I", str(self.root / ".specify/scripts/harness_run.py"), *args],
                              cwd=self.root, env=env or self.env, capture_output=True, text=True)

    def calls(self) -> list[dict]:
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def abs(self, rel: str) -> str:
        return str((self.root / rel).resolve())


class TsProfileTest(Base):
    def test_no_path_runs_the_exact_public_test_files_with_the_hidden_tests_excluded(self) -> None:
        self.put("backend/test/public/a.test.ts")
        self.put("backend/test/public/sub/b.test.ts")
        self.put("backend/test/public/helper.ts")  # not a test file: not passed
        self.put("frontend/test/public/c.test.tsx")
        self.put(f"backend/{PRIV}/h.test.ts")
        r = self.hr("test")
        self.assertEqual(r.returncode, 0, r.stderr)
        calls = self.calls()
        self.assertEqual([Path(c["cwd"]).name for c in calls], ["backend", "frontend"])
        self.assertEqual(calls[0]["argv"][:7], ["exec", "vitest", "run", "--exclude", f"**/{PRIV}/**",
                                                self.abs("backend/test/public/a.test.ts"),
                                                self.abs("backend/test/public/sub/b.test.ts")])
        self.assertTrue(calls[0]["argv"][7].startswith("--reporter"))  # no folder, no other file
        self.assertEqual(calls[1]["argv"][5], self.abs("frontend/test/public/c.test.tsx"))
        self.assertIn("▷ backend: exit 0; files 1, load errors 0, tests 0 fail / 1 pass", r.stdout)

    def test_runner_environment_is_an_allow_list(self) -> None:
        self.put("backend/test/public/a.test.ts")
        env = {**self.env, "NODE_OPTIONS": "--require=/tmp/evil.js", "PYTEST_ADDOPTS": "-p evil", "npm_config_registry": "x",
               "NPM_CONFIG_USERCONFIG": "/tmp/npmrc", "PYTHONPATH": "/tmp/evil", "PYTHONSTARTUP": "/tmp/evil.py",
               "GITHUB_TOKEN": "t", "AWS_SECRET_ACCESS_KEY": "s", "DB_PASSWORD": "p", "SOME_API_KEY": "k", "BASH_ENV": "/tmp/e",
               "DYLD_LIBRARY_PATH": "/nonexistent", "LD_LIBRARY_PATH": "/nonexistent", "DATABASE_URL": "postgres://x",
               "LANG": "en_US.UTF-8", "LC_ALL": "C", "CI": "1", "NO_COLOR": "1"}
        self.assertEqual(self.hr("test", env=env).returncode, 0)
        (call,) = self.calls()
        for gone in ("NODE_OPTIONS", "PYTEST_ADDOPTS", "npm_config_registry", "NPM_CONFIG_USERCONFIG", "PYTHONPATH",
                     "PYTHONSTARTUP", "GITHUB_TOKEN", "AWS_SECRET_ACCESS_KEY", "DB_PASSWORD", "SOME_API_KEY", "BASH_ENV",
                     "DYLD_LIBRARY_PATH", "LD_LIBRARY_PATH", "DATABASE_URL", "CLAUDE_CODE_OAUTH_TOKEN"):
            self.assertNotIn(gone, call["env"])
        for kept in ("PATH", "HOME", "LANG", "LC_ALL", "CI", "NO_COLOR"):
            self.assertIn(kept, call["env"])

    def test_isolated_mode_ignores_a_planted_sibling_module(self) -> None:
        # a harness_config.py on PYTHONPATH (or in the cwd) is never imported: harness_run loads its siblings by path
        evil = self.tmp / "evil"
        evil.mkdir()
        (evil / "harness_config.py").write_text("raise SystemExit('planted harness_config imported')\n")
        (evil / "stack_adapter.py").write_text("raise SystemExit('planted stack_adapter imported')\n")
        shutil.copy(evil / "harness_config.py", self.root / "harness_config.py")
        self.put("backend/test/public/a.test.ts")
        r = self.hr("test", env={**self.env, "PYTHONPATH": str(evil)})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("planted", r.stdout + r.stderr)
        # and without -I too (sys.path order does not matter: the siblings are loaded by explicit path)
        r = subprocess.run([sys.executable, str(self.root / ".specify/scripts/harness_run.py"), "test"], cwd=self.root,
                           env={**self.env, "PYTHONPATH": str(evil)}, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_pkg_and_a_file_path(self) -> None:
        self.put("backend/test/public/a.test.ts")
        self.put("backend/test/public/a.test.tsx")
        self.put("frontend/test/public/f.test.ts")
        r = self.hr("test", "--pkg", "backend", "backend/test/public/a.test.ts")
        self.assertEqual(r.returncode, 0, r.stderr)
        (call,) = self.calls()
        self.assertEqual(Path(call["cwd"]).name, "backend")
        self.assertEqual(call["argv"][3:7], ["--exclude", f"**/{PRIV}/**", self.abs("backend/test/public/a.test.ts"),
                                             "--reporter=default"])
        self.assertEqual(self.hr("test", "--pkg=frontend").returncode, 0)
        self.assertEqual(Path(self.calls()[-1]["cwd"]).name, "frontend")

    def test_runner_exit_code_comes_back(self) -> None:
        self.put("backend/test/public/a.test.ts")
        self.fail_on(self.abs("backend/test/public/a.test.ts"))
        self.assertEqual(self.hr("test", "backend/test/public/a.test.ts").returncode, 3)

    def test_scenario_selects_the_files_and_the_test_name(self) -> None:
        self.put("backend/test/public/a.test.ts", "it('ABC-003-S2 caps the price', () => {});\n")
        self.put("backend/test/public/b.test.ts", "it('ABC-003-S21 other', () => {});\n")
        self.put("frontend/test/public/c.test.tsx", "describe('x', () => { test(\"ABC-003-S2 shows it\", () => {}); });\n")
        r = self.hr("test", "--scenario", "ABC-003-S2")
        self.assertEqual(r.returncode, 0, r.stderr)
        calls = self.calls()
        self.assertEqual([Path(c["cwd"]).name for c in calls], ["backend", "frontend"])
        self.assertEqual(calls[0]["argv"][3:9], ["--exclude", f"**/{PRIV}/**", "-t", "ABC-003-S2(?![0-9])",
                                                 self.abs("backend/test/public/a.test.ts"), "--reporter=default"])
        self.assertEqual(calls[1]["argv"][7], self.abs("frontend/test/public/c.test.tsx"))

    def test_scenario_without_a_test_runs_nothing(self) -> None:
        self.put("backend/test/public/a.test.ts", "it('ABC-003-S21 x', () => {});\n")
        r = self.hr("test", "--scenario", "ABC-003-S2")
        self.assertEqual(r.returncode, 66)
        self.assertIn("no public test of scenario ABC-003-S2", r.stderr)
        self.assertEqual(self.calls(), [])

    def test_no_test_file_runs_nothing(self) -> None:
        self.put("backend/test/public/helper.ts")
        r = self.hr("test")
        self.assertEqual(r.returncode, 66)
        self.assertIn("no public test file", r.stderr)
        self.assertEqual(self.calls(), [])

    def test_arguments_that_fail_the_checks(self) -> None:
        self.put("backend/src/app.ts")
        self.put("backend/test/public/a.test.ts")
        self.put("backend/test/public/helper.ts")
        self.put(f"backend/{PRIV}/h.test.ts")
        self.put("backend/test/public/x/test/private/n.test.ts")  # through a folder named like the hidden one
        cases = [
            (["test", "backend/src"], "not inside a public test area"),
            (["test", "backend/src/app.ts"], "not inside a public test area"),
            (["test", f"backend/{PRIV}"], "not inside a public test area"),
            (["test", f"backend/{PRIV}/h.test.ts"], "not inside a public test area"),
            (["test", "backend/test/public/x/test/private/n.test.ts"], "hidden-test folder"),
            (["test", "backend/test/public/../private"], "may not hold '..'"),
            (["test", "backend/test/public/nope.test.ts"], "no such file"),
            (["test", "backend/test/public/helper.ts"], "not a test file"),
            (["test", "backend/test/public/a.test.ts::x"], "may hold only"),
            (["test", "-t", "ABC-003-S2"], "unrecognized arguments"),
            (["test", "--", "backend/test/public"], '"--" is not accepted'),
            (["test", "--sc", "ABC-003-S2"], "unrecognized arguments"),  # no abbreviation
            (["test", "--scenario", "abc-003-s2"], "not a scenario ID"),
            (["test", "--scenario", "ABC-003"], "not a scenario ID"),
            (["test", "--scenario", "ABC-003-S2", "--scenario", "ABC-003-S3"], "only once"),
            (["test", "--pkg", "backend", "--pkg", "frontend"], "only once"),
            (["test", "--pkg", "docs"], "not a package with a public test area"),
            (["test", "--pkg", "frontend", "backend/test/public/a.test.ts"], "not in package frontend"),
            (["test", "/usr"], "not inside a public test area"),
            (["lint"], "invalid choice"),
            (["typecheck-tests", "backend"], "unrecognized arguments"),
        ]
        for args, message in cases:
            with self.subTest(args=args):
                r = self.hr(*args)
                self.assertEqual(r.returncode, 64, r.stdout + r.stderr)
                self.assertIn(message, r.stderr)
        self.assertEqual(self.calls(), [])  # no runner started for any of them

    def test_absolute_path_outside_the_project(self) -> None:
        outside = self.tmp / "elsewhere/test/public"
        outside.mkdir(parents=True)
        r = self.hr("test", os.path.relpath(outside, self.root))
        self.assertEqual(r.returncode, 64)
        self.assertEqual(self.calls(), [])

    def test_symlink_into_the_hidden_tests_is_refused(self) -> None:
        hidden = self.put(f"backend/{PRIV}/h.test.ts", "it('ABC-003-S2 hidden', () => {});\n")
        self.put("backend/test/public/a.test.ts", "it('ABC-003-S2 public', () => {});\n")
        link_file = self.root / "backend/test/public/l.test.ts"
        link_file.symlink_to(hidden)
        # a path argument that is the symlink: refused
        r = self.hr("test", "backend/test/public/l.test.ts")
        self.assertEqual(r.returncode, 64)
        self.assertIn("symlink", r.stderr)
        # the folder that holds it: refused by the walk, without and with --scenario, and by the default run
        for args in (["test", "backend/test/public"], ["test", "--scenario", "ABC-003-S2"], ["test"]):
            with self.subTest(args=args):
                r = self.hr(*args)
                self.assertEqual(r.returncode, 64)
                self.assertIn("is a symlink", r.stderr)
        link_file.unlink()
        # a symlinked folder into the hidden tests (vitest would follow it, and its path does not hold test/private)
        (self.root / "backend/test/public/sub").symlink_to(self.root / f"backend/{PRIV}", target_is_directory=True)
        for args in (["test", "--pkg", "backend"], ["test", "--scenario", "ABC-003-S2"], ["test", "backend/test/public/sub"]):
            with self.subTest(args=args):
                r = self.hr(*args)
                self.assertEqual(r.returncode, 64)
                self.assertIn("symlink", r.stderr)
        self.assertEqual(self.calls(), [])

    def test_any_symlink_is_refused_even_inside_the_public_area(self) -> None:
        # review M2: a symlink is refused whatever it points to (its target can change between the check and the run)
        target = self.put("backend/test/public/a.test.ts", "it('ABC-003-S2 a', () => {});\n")
        (self.root / "backend/test/public/b.test.ts").symlink_to(target)
        for args in (["test", "backend/test/public"], ["test", "backend/test/public/b.test.ts"], ["test"]):
            with self.subTest(args=args):
                r = self.hr(*args)
                self.assertEqual(r.returncode, 64)
                self.assertIn("symlink", r.stderr)
        (self.root / "backend/test/public/b.test.ts").unlink()
        (self.root / "backend/test/public/dir").symlink_to(self.root / "frontend/test/public", target_is_directory=True)
        self.assertEqual(self.hr("test", "--pkg", "backend").returncode, 64)
        self.assertEqual(self.hr("test", "backend/test/public/dir").returncode, 64)  # a path through a symlinked folder
        self.assertEqual(self.calls(), [])

    def test_hard_linked_test_file_is_refused(self) -> None:
        # review M3b: a hard link of a hidden test into the public area has no symlink and the public path
        hidden = self.put(f"backend/{PRIV}/h.test.ts", "it('ABC-003-S2 hidden', () => {});\n")
        os.link(hidden, self.root / "backend/test/public/h.test.ts")
        for args in (["test"], ["test", "backend/test/public/h.test.ts"], ["test", "--scenario", "ABC-003-S2"]):
            with self.subTest(args=args):
                r = self.hr(*args)
                self.assertEqual(r.returncode, 64)
                self.assertIn("hard link", r.stderr)
        self.assertEqual(self.calls(), [])

    def test_check_runs_the_gate_in_order_and_stops_at_the_first_failure(self) -> None:
        r = self.hr("check")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([c["argv"] for c in self.calls()], [["lint"], ["--filter", "frontend", "typecheck"], ["test"]])
        self.assertEqual({Path(c["cwd"]) for c in self.calls()}, {self.root})
        self.log.unlink()
        self.fail_on("typecheck")
        r = self.hr("check")
        self.assertEqual(r.returncode, 3)
        self.assertEqual([c["argv"] for c in self.calls()], [["lint"], ["--filter", "frontend", "typecheck"]])
        self.assertIn("✗ typecheck frontend failed (exit 3)", r.stdout)

    def test_ci_runs_the_profile_command(self) -> None:
        self.assertEqual(self.hr("ci").returncode, 0)
        self.assertEqual([(c["argv"], Path(c["cwd"])) for c in self.calls()], [(["ci:local"], self.root)])

    def test_typecheck_tests_per_package(self) -> None:
        self.assertEqual(self.hr("typecheck-tests").returncode, 0)
        self.assertEqual([(c["argv"], Path(c["cwd"]).name) for c in self.calls()],
                         [(["typecheck:test"], "backend"), (["typecheck:test"], "frontend")])
        self.log.unlink()
        self.assertEqual(self.hr("typecheck-tests", "--pkg", "frontend").returncode, 0)
        self.assertEqual([Path(c["cwd"]).name for c in self.calls()], ["frontend"])

    def test_no_app_yet(self) -> None:
        (self.root / "package.json").unlink()
        self.put("backend/test/public/a.test.ts")
        for args in (["test"], ["check"], ["ci"], ["typecheck-tests"]):
            with self.subTest(args=args):
                r = self.hr(*args)
                self.assertEqual(r.returncode, 65)
                self.assertIn("no app yet", r.stderr)
        self.assertEqual(self.calls(), [])

    def test_invalid_harness_json(self) -> None:
        (self.root / ".claude/harness.json").write_text("{not json")
        r = self.hr("test")
        self.assertEqual(r.returncode, 64)
        self.assertIn("harness.json", r.stderr)


class PythonProfileTest(Base):
    profile = "python-pytest"

    def setUp(self) -> None:
        super().setUp()
        tsa.require_pytest(self)
        tsa.write_project(self.root / "backend")
        tsa.python3_shim(self.tmp)  # <tmp>/shim-bin/python3 = this interpreter (argv[0] of the profile)
        self.env["PATH"] = f"{self.tmp / 'shim-bin'}{os.pathsep}{self.env['PATH']}"
        self.put("backend/test/public/abc_003_test.py", (
            "import pytest\nfrom app.price import cap\n\n\n"
            "@pytest.mark.scenario(\"ABC-003-S1\")\ndef test_ok():\n    assert cap(5) == 5\n\n\n"
            "@pytest.mark.scenario(\"ABC-003-S2\")\ndef test_red():\n    assert cap(50) == 3\n\n\n"
            "@pytest.mark.scenario(\"ABC-003-S21\")\ndef test_other():\n    assert cap(1) == 1\n\n\n"
            "class TestGroup:\n    @pytest.mark.scenario(\"ABC-003-S3\")\n    def test_in_class(self):\n"
            "        assert cap(2) == 2\n"))
        # a failing hidden test: it must never run
        self.put(f"backend/{PRIV}/abc_003_test.py", "def test_hidden():\n    assert False\n")

    def test_scenario_selects_only_the_marked_test(self) -> None:
        f = self.abs("backend/test/public/abc_003_test.py")
        r = self.hr("test", "--scenario", "ABC-003-S1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f"{f}::test_ok", r.stdout)
        self.assertIn("tests 0 fail / 1 pass", r.stdout)
        r = self.hr("test", "--scenario", "ABC-003-S2")  # the red one; S21 is not selected
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("tests 1 fail / 0 pass", r.stdout)
        r = self.hr("test", "--scenario", "ABC-003-S3")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f"{f}::TestGroup::test_in_class", r.stdout)

    def test_a_file_that_does_not_parse_runs_whole(self) -> None:
        self.put("backend/test/public/abc_004_test.py",
                 "import pytest\n\n\n@pytest.mark.scenario(\"ABC-004-S1\")\ndef test_x(:\n    pass\n")
        r = self.hr("test", "--scenario", "ABC-004-S1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("▶ backend:", r.stdout)
        self.assertRegex(r.stdout, r"abc_004_test\.py(\s|$)")  # the file, no node id
        self.assertIn("load errors 1", r.stdout)

    def test_module_level_pytestmark(self) -> None:
        # alone it is not a scenario test of the profile (scenarioTestCall is the decorator, as for red_check / run.sh)
        self.put("backend/test/public/abc_005_test.py",
                 "import pytest\n\npytestmark = [pytest.mark.scenario(\"ABC-005-S1\")]\n\n\ndef test_a():\n    pass\n")
        self.assertEqual(self.hr("test", "--scenario", "ABC-005-S1").returncode, 66)
        # with a decorated test of the same scenario in the file: the whole file runs
        self.put("backend/test/public/abc_005_test.py",
                 "import pytest\n\npytestmark = [pytest.mark.scenario(\"ABC-005-S1\")]\n\n\ndef test_a():\n    pass\n\n\n"
                 "@pytest.mark.scenario(\"ABC-005-S1\")\ndef test_b():\n    pass\n")
        r = self.hr("test", "--scenario", "ABC-005-S1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertRegex(r.stdout, r"abc_005_test\.py(\s|$)")
        self.assertIn("tests 0 fail / 2 pass", r.stdout)

    def test_default_run_excludes_the_hidden_tests(self) -> None:
        r = self.hr("test", "--pkg", "backend")
        self.assertIn(f"--ignore-glob=*/{PRIV}/*", r.stdout)
        self.assertIn(self.abs("backend/test/public/abc_003_test.py"), r.stdout)
        self.assertNotIn("test_hidden", r.stdout)
        self.assertIn("tests 1 fail / 3 pass", r.stdout)  # the four public tests, not the hidden one
        self.assertEqual(r.returncode, 1)

    def test_symlink_into_the_hidden_tests_is_refused(self) -> None:
        (self.root / "backend/test/public/sub").symlink_to(self.root / f"backend/{PRIV}", target_is_directory=True)
        r = self.hr("test", "--pkg", "backend")
        self.assertEqual(r.returncode, 64)
        self.assertNotIn("▶", r.stdout)

    def test_hard_linked_hidden_test_is_refused(self) -> None:
        os.link(self.root / f"backend/{PRIV}/abc_003_test.py", self.root / "backend/test/public/abc_009_test.py")
        r = self.hr("test", "--pkg", "backend")
        self.assertEqual(r.returncode, 64)
        self.assertIn("hard link", r.stderr)
        self.assertNotIn("▶", r.stdout)

    def test_check_and_ci_run_the_gate(self) -> None:
        (self.root / "pyproject.toml").write_text(tsa.PYPROJECT)
        (self.root / "test/public").mkdir(parents=True)
        (self.root / "src/app").mkdir(parents=True)
        (self.root / "src/app/__init__.py").write_text("")
        (self.root / "src/app/price.py").write_text(tsa.APP)
        (self.root / "test/public/abc_009_test.py").write_text(
            "import pytest\nfrom app.price import cap\n\n\n@pytest.mark.scenario(\"ABC-009-S1\")\n"
            "def test_ok():\n    assert cap(5) == 5\n")
        shutil.rmtree(self.root / "backend")  # the gate runs in the repo root; keep only the root project
        for args in (["check"], ["ci"]):
            with self.subTest(args=args):
                r = self.hr(*args)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn("▶ pytest", r.stdout)
        self.assertIn("stack.commands.ci is not set", self.hr("ci").stdout)

    def test_typecheck_tests_is_not_part_of_the_profile(self) -> None:
        r = self.hr("typecheck-tests")
        self.assertEqual(r.returncode, 0)
        self.assertIn("not part of this profile (python-pytest)", r.stdout)


if __name__ == "__main__":
    unittest.main()
