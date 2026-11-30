#!/usr/bin/env python3
"""The one way agents run the project's checks, for every stack profile (.claude/harness.json "stack").

    python3 -I .specify/scripts/harness_run.py test [--pkg P] [--scenario ID] [PATH ...]
    python3 -I .specify/scripts/harness_run.py check
    python3 -I .specify/scripts/harness_run.py ci
    python3 -I .specify/scripts/harness_run.py typecheck-tests [--pkg P]

Run it with -I (isolated mode; guard.mjs allows only that form, as the whole command, from the project root): its
sibling modules (harness_config.py, stack_adapter.py) are loaded by their explicit path, never through sys.path.

test             the public tests: stack.commands.runFiles in each package folder, with stack.commands.excludeHidden
                 filled in for every hidden-test folder of the package (areas.testPrivate), then one summary line of
                 the runner's report ("files N, load errors N, tests N fail / N pass", stack_adapter.py). The runner
                 gets the exact test files (stack.testFile) found under the targets, as absolute real paths: never a
                 folder or a substring filter. No PATH: every existing areas.testPublic folder of the package(s).
                 --pkg P: only package P. --scenario ID: only the tests of scenario ID (below).
check            the gate steps (stack.commands.gate) in order, in the repo root; stops at the first failing step.
ci               stack.commands.ci in the repo root; when the profile has none (null), the same as check.
typecheck-tests  stack.commands.testTypecheck in each package folder that has a public test area (--pkg P: only P);
                 null in the profile: prints "not part of this profile" and exits 0.

Arguments are checked here, whatever the caller (guard.mjs checks the same grammar on the command line):
- no runner option ever passes through: an unknown option, "--" or an abbreviation is an error;
- --pkg: one of harness.json packages with a public test area; --pkg and --scenario at most once each;
- --scenario: a scenario ID of the spec (^[A-Z]{2,5}-\\d{3}-S\\d+$);
- PATH (relative to the current folder): only A-Z a-z 0-9 . _ - /, does not start with "-", no ".." segment; it must
  exist and be no symlink nor go through one; it must be inside an area of areas.testPublic or areas.testE2e, never
  inside (or through a folder named like) an area of areas.testPrivate; a file must match stack.testFile. With
  --pkg, every PATH is in package P.
- every folder that is run or searched is walked first (symlinks not followed): ANY symlink under it (file or folder,
  whatever it points to), and any test file with more than one hard link, refuses the whole run.
The argv comes only from the stack profile: lists, no shell. Output streams as it comes. The runner's environment is an
allow-list (PATH, HOME, USER, LANG / LC_*, TZ, TMPDIR, TERM, CI, NO_COLOR, XDG_*_HOME, PNPM_HOME, COREPACK_*, …) minus
anything matching NODE_OPTIONS, PYTEST_*, npm_config_*, PYTHON*, TOKEN, KEY, SECRET or PASSWORD: an app variable such
as DATABASE_URL does not reach the tests (the app reads its own .env).

--scenario ID: the test files under the PATHs (or the default folders) whose text matches stack.scenarioTestCall
followed by ID and no further digit (ABC-003-S2 is not ABC-003-S21), as red_check.py / run.sh find a scenario's test;
none -> exit 66. Then per runner:
  vitest  those files with -t "ID(?![0-9])" (a regex on the full test name)
  pytest  the node ids of the tests marked @pytest.mark.scenario("ID") (or @mark.scenario), read with ast without
          running the file: file::test, file::Class::test, file::Class for a marked class (decorator or class-level
          pytestmark); the whole file when its module-level pytestmark holds the mark, when it does not parse (its
          error then shows) or when no marked test is found by ast (e.g. the mark comes from a variable). A
          pytestmark alone does not match the python-pytest scenarioTestCall (the decorator), so it never selects a
          file by itself.

Exit codes: the runner's own (first non-zero one of the packages / steps); 64 a usage error, an argument that fails
the checks above, or harness.json missing or invalid; 65 no app yet (stack.appMarker missing); 66 no public test to
run (no public test folder, or no test of the scenario). The script's own messages start with "harness_run.py:".

Out of scope: a public test file that imports code from a hidden-test folder (the runner does not check imports).
"""

from __future__ import annotations

import argparse
import ast
import importlib.util
import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(os.path.realpath(__file__)).parent


def _load_sibling(name: str):  # type: ignore[no-untyped-def]
    """A module of this folder, loaded by its explicit path (works under `python3 -I`, where the script folder is not on
    sys.path, and ignores a module of the same name on PYTHONPATH or in the cwd). Registered in sys.modules, so that
    stack_adapter's own `import harness_config` gets this copy."""
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {HERE / (name + '.py')}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


hc = _load_sibling("harness_config")
sa = _load_sibling("stack_adapter")

EXIT_USAGE, EXIT_NO_APP, EXIT_NO_TESTS = 64, 65, 66
SCENARIO_RE = re.compile(r"^[A-Z]{2,5}-\d{3}-S\d+$")
PATH_RE = re.compile(r"^[A-Za-z0-9._/-]+$")
# The runner's environment: an allow-list, then a deny-list over it (review L4)
ENV_ALLOW = re.compile(r"^(PATH|HOME|USER|LOGNAME|SHELL|LANG|LANGUAGE|LC_[A-Z_]+|TZ|TMPDIR|TMP|TEMP|TERM|COLORTERM|CI|"
                       r"NO_COLOR|FORCE_COLOR|XDG_(CONFIG|CACHE|DATA|STATE)_HOME|XDG_RUNTIME_DIR|PNPM_HOME|COREPACK_HOME|"
                       r"COREPACK_ENABLE_DOWNLOAD_PROMPT|SYSTEMROOT|COMSPEC|PATHEXT)$")
ENV_DENY = re.compile(r"TOKEN|KEY|SECRET|PASSWORD|^NODE_OPTIONS$|^PYTEST_|^NPM_CONFIG_|^PYTHON", re.IGNORECASE)


class UsageError(Exception):
    """An argument that fails the checks: exit 64."""


class Exit(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # type: ignore[override]
        raise UsageError(message)


class Once(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):  # type: ignore[no-untyped-def]
        if getattr(namespace, self.dest) is not None:
            raise UsageError(f"{option_string} may be given only once")
        setattr(namespace, self.dest, values)


def say(message: str) -> None:
    print(f"harness_run.py: {message}", file=sys.stderr, flush=True)


def parse(argv: list[str]) -> argparse.Namespace:
    if "--" in argv:
        raise UsageError('"--" is not accepted: no runner option passes through')
    parser = Parser(prog="harness_run.py", allow_abbrev=False, description="run the project's checks")
    sub = parser.add_subparsers(dest="command", required=True, parser_class=Parser)
    t = sub.add_parser("test", allow_abbrev=False, help="the public tests")
    t.add_argument("--pkg", action=Once, default=None)
    t.add_argument("--scenario", action=Once, default=None)
    t.add_argument("paths", nargs="*", metavar="PATH")
    sub.add_parser("check", allow_abbrev=False, help="the gate steps of the stack profile")
    sub.add_parser("ci", allow_abbrev=False, help="the full local CI of the stack profile")
    tt = sub.add_parser("typecheck-tests", allow_abbrev=False, help="type check of the test files")
    tt.add_argument("--pkg", action=Once, default=None)
    return parser.parse_args(argv)


# ---- the project: areas, packages, paths ----
class Project:
    def __init__(self, root: Path, config: dict) -> None:
        self.root = root
        self.real_root = root.resolve()
        self.config = config
        self.stack = config["stack"]
        areas = config["areas"]
        self.public = [a for k in ("testPublic", "testE2e") for a in areas[k]]
        self.default = list(areas["testPublic"])
        self.private = list(areas["testPrivate"])
        # a hidden-test folder relative to its package ("test/private"): a path through a folder named like it is refused
        self.private_rel = sorted({a.split("/", 1)[1] for a in self.private if "/" in a})

    def pkg_of(self, area: str) -> str:
        return area.split("/", 1)[0]

    def packages_with_tests(self) -> list[str]:
        return [p for p in self.config["packages"] if any(self.pkg_of(a) == p for a in self.public)]

    def check_pkg(self, pkg: str | None) -> None:
        if pkg is not None and pkg not in self.packages_with_tests():
            raise UsageError(f"--pkg {pkg}: not a package with a public test area ({', '.join(self.packages_with_tests())})")

    def rel(self, real: Path) -> str:
        return real.relative_to(self.real_root).as_posix() if self.real_root in (real, *real.parents) else str(real)

    def _inside(self, rel: str, areas: list[str]) -> str | None:
        return next((a for a in areas if rel == a or rel.startswith(a + "/")), None)

    def hidden(self, rel: str) -> bool:
        """rel (relative to the root) is inside a hidden-test area, or goes through a folder named like one."""
        if self._inside(rel, self.private):
            return True
        padded = f"/{rel}/"
        return any(f"/{p}/" in padded for p in self.private_rel)

    def public_area(self, real: Path) -> str | None:
        """The public area that holds the real path `real`, or None (outside every one, or hidden)."""
        rel = self.rel(real)
        if rel.startswith("/") or self.hidden(rel):
            return None
        return next((a for a in self.public if (self.root / a).resolve() in (real, *real.parents)), None)

    def check_path(self, raw: str, cwd: Path) -> tuple[str, Path]:
        """(package, realpath) of a PATH argument; UsageError when it fails a check."""
        if not PATH_RE.match(raw) or raw.startswith("-"):
            raise UsageError(f"{raw}: a path may hold only A-Z a-z 0-9 . _ - / and may not start with '-'")
        if ".." in raw.split("/"):
            raise UsageError(f"{raw}: a path may not hold '..'")
        literal = Path(os.path.abspath(cwd / raw))
        if not os.path.lexists(literal):
            raise UsageError(f"{raw}: no such file or folder")
        real = Path(os.path.realpath(literal))
        if real != literal:  # the root and the cwd are real paths: a difference is a symlink on the way
            raise UsageError(f"{raw}: the path is or goes through a symlink (to {self.rel(real)}): refused")
        lit_rel = os.path.relpath(literal, self.root).replace(os.sep, "/")
        outside = lit_rel == ".." or lit_rel.startswith("../")
        lit_area = None if outside or self.hidden(lit_rel) else self._inside(lit_rel, self.public)
        area = self.public_area(real)
        if lit_area is None or area is None:
            raise UsageError(f"{raw}: not inside a public test area ({', '.join(self.public)}), "
                             f"or inside / through a hidden-test folder ({self.rel(real)})")
        if real.is_file():
            if not self.is_test_file(real):
                raise UsageError(f"{raw}: not a test file of the stack profile (stack.testFile {self.stack['testFile']})")
            self.check_links(real)
        return self.pkg_of(area), real

    def is_test_file(self, p: Path) -> bool:
        return bool(re.search(self.stack["testFile"], p.as_posix()))

    def check_links(self, p: Path) -> None:
        """A test file with more than one hard link may be a hidden test under a public name: refused (review M3b)."""
        st = os.lstat(p)
        if stat.S_ISREG(st.st_mode) and st.st_nlink > 1:
            raise UsageError(f"{self.rel(p)} has {st.st_nlink} hard links (it may be a hidden test under a public "
                             "name): refused")

    def walk(self, target: Path) -> list[Path]:
        """The test files under `target` (a file or a folder; real paths, sorted). Any symlink under it (file or
        folder, whatever it points to, broken ones too) and any test file with more than one hard link refuses the
        whole run (UsageError): a runner may follow a link, and its target can change after this check."""
        if target.is_file():
            return [target] if self.is_test_file(target) else []
        out: list[Path] = []
        for folder, dirs, files in os.walk(target, followlinks=False):
            dirs.sort()
            for name in dirs + sorted(files):
                p = Path(folder) / name
                if p.is_symlink():
                    raise UsageError(f"{self.rel(p)} is a symlink (to {os.readlink(p)}): refused, "
                                     "no symlink is allowed under a folder to run")
                if name in files and self.is_test_file(p):
                    self.check_links(p)
                    out.append(p)
        return sorted(out)


def runner_env() -> dict:
    """Only the variables of ENV_ALLOW, minus ENV_DENY: no NODE_OPTIONS, PYTEST_*, npm_config_*, PYTHON*, no token,
    key, secret or password (CLAUDE_CODE_OAUTH_TOKEN included), no BASH_ENV / DYLD_* / LD_*."""
    return {k: v for k, v in os.environ.items() if ENV_ALLOW.match(k) and not ENV_DENY.search(k)}


def run(argv: list[str], cwd: Path) -> int:
    try:
        return subprocess.run(argv, cwd=cwd, env=runner_env()).returncode
    except OSError as e:
        say(f"cannot start {argv[0]}: {e}")
        return 127


def need_app(project: Project) -> None:
    marker = project.stack["appMarker"]
    if not (project.root / marker).is_file():
        raise Exit(EXIT_NO_APP, f"no app yet ({marker} is missing, stack.appMarker): nothing to run")


# ---- --scenario ----
def _is_mark(node: ast.AST, sid: str) -> bool:
    """`pytest.mark.scenario("sid")` or `mark.scenario("sid")`."""
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute) or node.func.attr != "scenario":
        return False
    base = node.func.value
    if not ((isinstance(base, ast.Attribute) and base.attr == "mark") or (isinstance(base, ast.Name) and base.id == "mark")):
        return False
    return bool(node.args) and isinstance(node.args[0], ast.Constant) and node.args[0].value == sid


def _pytestmark(body: list, sid: str) -> bool:
    for st in body:
        if isinstance(st, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in st.targets):
            values = st.value.elts if isinstance(st.value, (ast.List, ast.Tuple)) else [st.value]
            if any(_is_mark(v, sid) for v in values):
                return True
    return False


def pytest_nodes(text: str, sid: str) -> list[str] | None:
    """The node-id suffixes (test, Class::test, Class) marked with scenario `sid`; None = run the whole file."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return None
    if _pytestmark(tree.body, sid):
        return None
    ids: list[str] = []

    def visit(body: list, prefix: str) -> None:
        for st in body:
            if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if any(_is_mark(d, sid) for d in st.decorator_list):
                    ids.append(prefix + st.name)
            elif isinstance(st, ast.ClassDef):
                if any(_is_mark(d, sid) for d in st.decorator_list) or _pytestmark(st.body, sid):
                    ids.append(prefix + st.name)
                else:
                    visit(st.body, f"{prefix}{st.name}::")

    visit(tree.body, "")
    return ids or None


def scenario_args(project: Project, sid: str, files: list[Path]) -> tuple[list[str], list[str]]:
    """(extra runner arguments, file / node arguments: absolute real paths) for the files of scenario `sid`."""
    if project.stack["runner"] == "vitest":
        return ["-t", f"{sid}(?![0-9])"], [str(f) for f in files]
    nodes: list[str] = []
    for f in files:
        found = pytest_nodes(f.read_text(encoding="utf-8", errors="replace"), sid)
        nodes += [str(f)] if found is None else [f"{f}::{n}" for n in found]
    return [], nodes


# ---- commands ----
def cmd_test(project: Project, args: argparse.Namespace) -> int:
    if args.scenario is not None and not SCENARIO_RE.match(args.scenario):
        raise UsageError(f"--scenario {args.scenario}: not a scenario ID (e.g. ABC-003-S2)")
    project.check_pkg(args.pkg)
    cwd = Path.cwd()
    targets: dict[str, list[Path]] = {}
    for raw in args.paths:
        pkg, real = project.check_path(raw, cwd)
        if args.pkg is not None and pkg != args.pkg:
            raise UsageError(f"{raw}: not in package {args.pkg} (--pkg)")
        targets.setdefault(pkg, []).append(real)
    if not args.paths:
        for area in project.default:
            pkg = project.pkg_of(area)
            folder = project.root / area
            if (args.pkg is None or pkg == args.pkg) and folder.is_dir():
                targets.setdefault(pkg, []).append(folder.resolve())
    need_app(project)
    if not targets:
        raise Exit(EXIT_NO_TESTS, "no public test folder to run")
    # every target is walked first (any symlink or hard-linked test file refuses the run, before any runner starts); the
    # runner gets the exact test files found, as absolute real paths: never a folder or a substring filter (review L3)
    found = {pkg: sorted({f for t in ts for f in project.walk(t)}) for pkg, ts in targets.items()}
    plan: list[tuple[str, list[str], list[str]]] = []  # (package, extra runner arguments, file / node arguments)
    for pkg, files in found.items():
        if args.scenario is not None:
            call = re.compile(project.stack["scenarioTestCall"] + re.escape(args.scenario) + r"(?![0-9])")
            files = [f for f in files if call.search(f.read_text(encoding="utf-8", errors="replace"))]
        if not files:
            continue
        if args.scenario is None:
            plan.append((pkg, [], [str(f) for f in files]))
        else:
            plan.append((pkg, *scenario_args(project, args.scenario, files)))
    if not plan:
        if args.scenario is None:
            raise Exit(EXIT_NO_TESTS, "no public test file to run (stack.testFile)")
        raise Exit(EXIT_NO_TESTS, f"no public test of scenario {args.scenario} "
                                  f"(stack.scenarioTestCall followed by {args.scenario})")
    runner = project.stack["runner"]
    first = 0
    for pkg, extra, rels in plan:
        hidden = [a.split("/", 1)[1] for a in project.private if project.pkg_of(a) == pkg and "/" in a]
        with tempfile.TemporaryDirectory(prefix="harness-run-") as tmp:
            report = Path(tmp) / f"report-{pkg}{sa.REPORT_SUFFIX[runner]}"
            argv = hc.command_argv(project.stack, "runFiles", files=[*hc.exclude_args(project.stack, hidden), *extra, *rels],
                                   values={"report": str(report)})
            print(f"▶ {pkg}: {' '.join(argv)}", flush=True)
            code = run(argv, project.root / pkg)
            parsed = sa.parse_report(runner, report)
            summary = sa.summary_line(parsed) if parsed is not None else f"no {sa.REPORT_SHORT[runner]}"
            print(f"▷ {pkg}: exit {code}; {summary}", flush=True)
        first = first or code
    return first


def cmd_check(project: Project) -> int:
    need_app(project)
    steps = project.stack["commands"]["gate"]
    for i, step in enumerate(steps):
        print(f"▶ {step['label']}", flush=True)
        code = run(hc.command_argv(project.stack, "gate", index=i) or [], project.root)
        if code:
            print(f"✗ {step['label']} failed (exit {code}); the later steps did not run", flush=True)
            return code
    print(f"✓ check passed ({len(steps)} step(s))", flush=True)
    return 0


def cmd_ci(project: Project) -> int:
    argv = hc.command_argv(project.stack, "ci")
    if argv is None:
        print("stack.commands.ci is not set in this profile: running the gate steps (check)", flush=True)
        return cmd_check(project)
    need_app(project)
    print(f"▶ {' '.join(argv)}", flush=True)
    return run(argv, project.root)


def cmd_typecheck_tests(project: Project, args: argparse.Namespace) -> int:
    project.check_pkg(args.pkg)
    argv = hc.command_argv(project.stack, "testTypecheck")
    if argv is None:
        print(f"typecheck-tests: not part of this profile ({project.stack['name']})", flush=True)
        return 0
    need_app(project)
    first = 0
    for pkg in project.packages_with_tests():
        if args.pkg is not None and pkg != args.pkg:
            continue
        print(f"▶ {pkg}: {' '.join(argv)}", flush=True)
        first = first or run(argv, project.root / pkg)
    return first


def main(argv: list[str] | None = None) -> int:
    try:
        args = parse(list(sys.argv[1:] if argv is None else argv))
        root = hc.default_root()
        try:
            project = Project(root, hc.load(root))
        except hc.ConfigError as e:
            raise Exit(EXIT_USAGE, str(e)) from e
        if args.command == "test":
            return cmd_test(project, args)
        if args.command == "check":
            return cmd_check(project)
        if args.command == "ci":
            return cmd_ci(project)
        return cmd_typecheck_tests(project, args)
    except UsageError as e:
        say(str(e))
        return EXIT_USAGE
    except Exit as e:
        say(str(e))
        return e.code


if __name__ == "__main__":
    sys.exit(main())
