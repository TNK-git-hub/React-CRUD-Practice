"""The commands the harness tells people and agents to run agree with what the guard lets through.

Run: python3 -m unittest discover -s .specify/scripts
Every decision comes from the real .claude/hooks/guard.mjs, run the way .claude/hooks/test_guard_command.py runs it
(the exact PreToolUse command of .claude/settings.json, `sh -c`, a temporary CLAUDE_PROJECT_DIR holding a copy of
guard.mjs and .claude/harness.json). The test never copies the guard's regexes: it asks the guard.
  (a) every allowed command is not blocked for the agent it is allowed to: the allow entries of .claude/settings.json
      (main session), the Bash tools of each role in k8s/agents/run.sh (TOOLS_*, read with test_run_gates.tool_list),
      the stack profile's commands (PROFILE_SCOPE says for whom), the steps of ci/local-ci.sh (main session);
  (b) the tables below: MUST_BLOCK is blocked; NOT_FOR_ROLE is withheld by run.sh (the guard leaves it to run.sh);
      GUARD_ONLY_DENY is matched by an allow rule yet blocked by the guard; PROFILE_SCOPE names every profile of
      .claude/stacks/ (a new profile fails until it gets a scope);
  (c) every backticked `pnpm …` command in the docs and prompts (DOC_GLOBS) is accepted by the guard as the main
      session once its placeholders are filled in, except the prose of DOC_EXCEPTIONS that names a blocked command;
  (d) the guard's copy of the stack schema (STACK_KEYS, COMMAND_KEYS, PLACEHOLDERS, runners) equals harness_config.py
      and stack_adapter.PARSERS; run.sh runs stack.commands.install as read by harness_config.py (no copy of its
      argv), local-ci.sh installs with exactly that argv, and every app check of ci.yml reads stack.appMarker with
      harness_config.py, fails closed, and tests no hard-coded marker file.
Every table entry carries a one-line reason. An entry that no longer applies fails too, so the tables cannot rot.
Permission rules are matched conservatively: `X:*` matches any command starting with X (even `X:private`), `*`
inside a rule matches anything.
"""

from __future__ import annotations

import glob
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO / ".claude/hooks"))
import harness_config as hc  # noqa: E402
import stack_adapter  # noqa: E402
from test_guard_command import guard_command  # noqa: E402  (the one PreToolUse command of settings.json)
from test_run_gates import USERS_STUB, tool_list  # noqa: E402  (tool_list: a TOOLS_* array of run.sh, as bash builds it)

SH = shutil.which("sh") or "/bin/sh"
NODE = shutil.which("node")
GUARD = REPO / ".claude/hooks/guard.mjs"
RUN_SH = REPO / "k8s/agents/run.sh"
LOCAL_CI = REPO / "ci/local-ci.sh"
CI_YML = REPO / ".github/workflows/ci.yml"
SCENARIO = "ABC-003-S2"

# ---------------------------------------------------------------- tables (each entry: one-line reason)

# Commands the guard must block for these agents ("*" = the main session and every agent of .claude/agents/).
MUST_BLOCK = [
    ("pnpm test:private", "*", "hidden tests: their output shows the test code; only the user runs them"),
    ("pnpm typecheck:private", "*", "type errors of hidden tests print their code; only the user runs it"),
    ("pnpm --filter backend exec tsc -p tsconfig.private.json", "*", "same as typecheck:private, spelled out"),
    ("pnpm exec vitest run backend/test/private", "*", "runs the hidden tests directly"),
    ("cat backend/test/private/a.test.ts", "*", "reads a hidden test"),
    ("cat ~/.local/state/ai-native-harness/hidden-test-logs/job-private-2026-01-02T03-04-05.log", "*",
     "reads the hidden-test log of dispatch.sh: it holds the output of the hidden tests"),
    ("pnpm test a", "*", "vitest filters by path substring: `a` also selects hidden test files"),
    ("pnpm --filter backend test test/public/../private/a.test.ts", "*", "`..` climbs from test/public into test/private"),
    ("pnpm --filter backend test --root=backend", "*", "--root makes vitest skip the package config and its exclude"),
    (f'pnpm --filter backend test -t "{SCENARIO}"', "*", "only the -t=<ID> form is allowed (the old plan-template form)"),
    ("npx vitest run", "*", "a test run outside the pnpm scripts skips their test/private exclude"),
    ("python3 .specify/scripts/approval.py approve --change 001-x --gate spec", "*", "approvals are the user's"),
    ("python3 .specify/scripts/private_tests.py stale --change 001-x", "*", "only the user handles stale hidden tests"),
    ("pnpm install", "code-writer", "subagents never change node_modules / the lockfile"),
    ("pnpm install", "test-writer", "subagents never change node_modules / the lockfile"),
]

# Allowed by the guard, but run.sh does not give the command to this role: run.sh, not the guard, is the lock here.
NOT_FOR_ROLE = [
    ("pnpm test", "code-writer", "whole suite: ci_gate runs ci:local once right after the writer"),
    ("pnpm test", "test-writer", "whole suite: ci_gate runs ci:local once right after the writer"),
    ("pnpm ci:local", "code-writer", "ci_gate runs it; a writer would repeat the full run"),
    ("pnpm ci:local", "test-writer", "ci_gate runs it; a writer would repeat the full run"),
    ("pnpm --filter backend build", "test-writer", "only code-writer builds production code"),
    ("pnpm lint", "code-planner", "planners only read the code (TOOLS_PLANNER)"),
    ("pnpm lint", "test-planner", "planners only read the code (TOOLS_PLANNER)"),
    *[(cmd, role, "a test would run as the same user as the reviewer's own claude (G-09)")
      for role in ("code-reviewer", "test-critic", "security-reviewer") for cmd in ("pnpm test", "pnpm --filter backend test")],
]

# Matched by an allow rule (settings.json for main, run.sh TOOLS_* for a role), yet the guard blocks it.
GUARD_ONLY_DENY = [
    ("pnpm test:private", "main", "settings `pnpm test:*` is a prefix rule; the guard keeps hidden tests out"),
    ("pnpm test --config=other.ts", "main", "settings `pnpm test:*`; --config would drop the package's exclude"),
    ("pnpm --filter backend test a", "main", "settings `pnpm --filter backend test:*`; `a` filters by substring"),
    ("pnpm --filter backend test test/public/../private/a.test.ts", "code-writer",
     "run.sh `test test/public/*`; the `*` also matches a path climbing into test/private"),
    ("pnpm --filter backend test -t=../x", "test-writer", "run.sh `-t=*`; the guard refuses `..` in a flag value"),
]

# Per profile of .claude/stacks/, per command key: (scope, reason). Scopes:
#   ["main", role, ...]  the guard must allow the command for these agents
#   "block"              the guard must block it for the main session
#   "script"             run by a script outside Claude (no guard on that path); not checked here
#   "null"               the profile has no such command
#   "inactive"           not checked while the profile is not the active one; fails if it becomes active
REVIEWERS = ["code-reviewer", "test-critic", "security-reviewer"]
PROFILE_SCOPE = {
    "ts-pnpm-vitest": {
        "install": (["main"], "the main session may set up the workspace; pods and CI install outside Claude"),
        "test": (["main", *REVIEWERS], "Definition of done for main; reviewers in an interactive session (not in the pod: TOOLS_REVIEWER)"),
        "gate": (["main"], "stop-gate / code-gate run it outside Claude; main runs the same steps by hand"),
        "lintFile": ("script", "lint-changed.mjs runs it as a PostToolUse hook, outside the guard"),
        "runFiles": ("script", "run.sh RED gate and red_check.py run it outside Claude"),
        "private": ("block", "hidden tests: only dispatch.sh / the user's terminal run them"),
        "privateTypecheck": ("block", "type check of hidden tests prints their code"),
    },
    "python-pytest": {
        "install": ("null", "the profile installs nothing"),
        "test": ("inactive", "the guard's test allow-list knows only pnpm; checked when this profile is switched on"),
        "gate": ("inactive", "the guard's test allow-list knows only pnpm; checked when this profile is switched on"),
        "lintFile": ("null", "the profile has no per-file lint"),
        "runFiles": ("script", "run.sh RED gate and red_check.py run it outside Claude"),
        "private": ("script", "dispatch.sh runs hidden tests outside Claude"),
        "privateTypecheck": ("null", "the profile has no hidden-test type check"),
    },
}
PLACEHOLDER_SAMPLE = {"file": "frontend/src/a.ts", "files": "backend/test/public/a.test.ts",
                      "report": "/tmp/report.json", "dir": "backend/test/private"}

# Extra arguments tried after a settings.json prefix rule (`X:*`); the bare prefix is always tried.
SETTINGS_EXTRA = {
    "pnpm test": [f"-t={SCENARIO}", "test/public/a.test.ts", "--reporter=verbose"],
    "pnpm --filter backend test": [f"-t={SCENARIO}", "test/public/a.test.ts"],
    "pnpm --filter frontend test": [f"-t={SCENARIO}", "test/public/a.test.ts"],
    "pnpm exec stryker": ["run"],
    "pnpm --filter backend exec stryker": ["run --mutate src/a.ts"],
    "pnpm --filter frontend exec stryker": ["run --mutate src/a.ts"],
    ".venv/bin/python": ["frontend/test/e2e/check.py"],
    "python3 .specify/scripts/approval.py verify": ["--change 001-x"],
    "python3 .specify/scripts/spec_check.py": ["--stage spec --change 001-x"],
    "python3 .specify/scripts/red_check.py": ["--base harness-base"],
}
# What a `*` inside a run.sh / settings rule stands for, by the text right before it.
STAR_FILL = (("-t=", SCENARIO), ("test/public/", "a.test.ts"))

# Docs and prompts whose backticked `pnpm …` commands must pass the guard (as the main session).
DOC_GLOBS = ["CLAUDE.md", "README.md", ".claude/CLAUDE.md", ".claude/agents/*.md", ".claude/skills/**/*.md",
             ".claude/hooks/README.md", "ci/README.md", "k8s/agents/README.md", "k8s/agents/tasks/*.md",
             ".specify/memory/*.md", ".specify/templates/overrides/*.md", "k8s/agents/run.sh", "k8s/agents/dispatch.sh"]
# (file, command as written): prose that names a command the guard blocks on purpose.
DOC_EXCEPTIONS = {
    ("README.md", "pnpm exec vitest run"): "names the runner the RED gate / red-check use outside Claude",
    ("README.md", "pnpm exec vitest run test/private"): "names the hidden-test run of dispatch.sh",
    ("README.md", "pnpm test:private"): "tells the user to run hidden tests in their own terminal",
    ("README.md", "pnpm typecheck:private"): "tells the user to type-check hidden tests in their own terminal",
    ("ci/README.md", "pnpm test:private"): "tells the user to run hidden tests in their own terminal",
}

# ---------------------------------------------------------------- the real guard, batched


class Guard:
    """Decisions of the real guard.mjs: 'allow', 'ask' or 'block', run in parallel and cached per (command, agent)."""

    def __init__(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.project = Path(self._tmp.name).resolve()
        (self.project / ".claude/hooks").mkdir(parents=True)
        shutil.copy(GUARD, self.project / ".claude/hooks/guard.mjs")
        shutil.copy(REPO / ".claude/harness.json", self.project / ".claude/harness.json")
        self.command = guard_command()
        self.cache: dict[tuple[str, str], str] = {}

    def close(self) -> None:
        self._tmp.cleanup()

    def _run(self, key: tuple[str, str]) -> str:
        cmd, agent = key
        hook_input = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": str(self.project),
                                 "agent_type": None if agent == "main" else agent})
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(self.project)}
        r = subprocess.run([SH, "-c", self.command], input=hook_input, capture_output=True, text=True, env=env,
                           cwd=self.project)
        if r.returncode == 2:
            return "block"
        if r.returncode != 0:
            raise AssertionError(f"guard exited {r.returncode} on {cmd!r} ({agent}): {r.stderr}")
        return "ask" if '"ask"' in r.stdout else "allow"

    def decide(self, pairs) -> dict[tuple[str, str], str]:
        todo = sorted({p for p in pairs if p not in self.cache})
        with ThreadPoolExecutor(max_workers=min(16, (os.cpu_count() or 4) * 2)) as ex:
            for key, d in zip(todo, ex.map(self._run, todo)):
                self.cache[key] = d
        return {p: self.cache[p] for p in pairs}


GUARD_RUN: Guard | None = None


def setUpModule() -> None:  # noqa: N802
    global GUARD_RUN
    assert NODE, "node not found on PATH"  # no skip: every machine running Claude Code here has it (CI too)
    GUARD_RUN = Guard()


def tearDownModule() -> None:  # noqa: N802
    if GUARD_RUN:
        GUARD_RUN.close()


def blocked_list(pairs) -> list[str]:
    return [f"{a}: {c}" for (c, a), d in GUARD_RUN.decide(pairs).items() if d == "block"]


# ---------------------------------------------------------------- sources


def config() -> dict:
    return hc.load(REPO)


def profiles() -> dict[str, dict]:
    out = {}
    for p in sorted((REPO / ".claude/stacks").glob("*.json")):
        prof = json.loads(p.read_text(encoding="utf-8"))
        out[prof["name"]] = prof
    return out


def all_agents() -> list[str]:
    return ["main", *sorted(p.stem for p in (REPO / ".claude/agents").glob("*.md"))]


def settings_allow() -> list[str]:
    s = json.loads((REPO / ".claude/settings.json").read_text(encoding="utf-8"))
    return [m.group(1) for r in s["permissions"]["allow"] if (m := re.fullmatch(r"Bash\((.*)\)", r))]


def role_tools() -> dict[str, list[str]]:
    """role -> its Bash rules, from each `run_agent <role> …` call of run.sh and the TOOLS_* array it passes."""
    text = RUN_SH.read_text(encoding="utf-8")
    starts = [m for m in re.finditer(r"^\s*run_agent ([a-z][a-z-]*) ", text, re.M)]
    out: dict[str, set[str]] = {}
    for i, m in enumerate(starts):
        end = starts[i + 1].start() if i + 1 < len(starts) else len(text)
        names = re.findall(r'"\$\{(TOOLS_[A-Z_]+)\[@\]\}"', text[m.end():end])
        assert len(names) == 1, f"run.sh: run_agent {m.group(1)} at offset {m.start()} passes {names}, expected one TOOLS_*"
        rules = out.setdefault(m.group(1), set())
        for t in tool_list(names[0]):
            if (b := re.fullmatch(r"Bash\((.*)\)", t)):
                rules.add(b.group(1))
    assert out, "run.sh: no run_agent call found"
    return {k: sorted(v) for k, v in out.items()}


def rule_matches(rule: str, cmd: str) -> bool:
    if rule.endswith(":*"):
        return cmd.startswith(rule[:-2])
    return re.fullmatch(".*".join(map(re.escape, rule.split("*"))), cmd, re.S) is not None


def rule_samples(rule: str, extra: dict[str, list[str]] | None = None) -> list[str]:
    if rule.endswith(":*"):
        base = rule[:-2]
        return [base] + [f"{base} {e}" for e in (extra or {}).get(base, [])]
    parts = rule.split("*")
    out = parts[0]
    for part in parts[1:]:
        fill = next((v for k, v in STAR_FILL if out.endswith(k)), None)
        assert fill is not None, f"no STAR_FILL for the `*` after {out!r} in rule {rule!r}: add one"
        out += fill + part
    return [out]


def fill_argv(argv: list[str]) -> str:
    return " ".join(shlex.quote(re.sub(r"\{(\w+)\}", lambda m: PLACEHOLDER_SAMPLE[m.group(1)], a)) for a in argv)


def profile_commands(prof: dict, key: str) -> list[str]:
    c = prof["commands"][key]
    if c is None:
        return []
    if key == "gate":
        return [fill_argv(g["argv"]) for g in c]
    if isinstance(c, dict):
        return [fill_argv(c["argv"])]
    return [fill_argv(c)]


def local_ci_steps() -> list[list[str]]:
    steps = []
    for line in LOCAL_CI.read_text(encoding="utf-8").splitlines():
        if re.match(r"\s*run_step\s", line):
            t = shlex.split(line, comments=True)
            if len(t) >= 4:
                steps.append(t[3:])
    assert steps, "ci/local-ci.sh: no run_step line found"
    return steps


def run_sh_installs(prefix: list[str]) -> list[list[str]]:
    out = []
    for line in RUN_SH.read_text(encoding="utf-8").splitlines():
        if re.match(r"\s*(noenv|as_gate)\s", line):
            try:
                t = shlex.split(line, comments=True)[1:]
            except ValueError:  # a line inside a multi-line string
                continue
            if t[:len(prefix)] == prefix:
                out.append(t)
    return out


BASH = shutil.which("bash") or "/bin/bash"
# macOS ships bash 3.2 (no mapfile); run.sh runs on bash 5 in the pod. Only there is this stand-in defined.
MAPFILE_SHIM = r'''
if ! type mapfile >/dev/null 2>&1; then
  mapfile() {
    [ "$1" = -t ] || return 2
    local __n=$2 __l __i=0
    eval "$__n=()"
    while IFS= read -r __l; do eval "$__n[\$__i]=\$__l"; __i=$((__i+1)); done
  }
fi
'''


def run_sh_install_lines() -> tuple[str, str, str]:
    """From run.sh: its one-line helpers noenv / hc / hc_*, the block that reads INSTALL_ARGV (INSTALL_ARGV=() .. the
    `log "install (stack.commands.install)` line) and the block that runs it (`if (( ${#INSTALL_ARGV[@]} ))` .. fi)."""
    text = RUN_SH.read_text(encoding="utf-8")
    helpers = re.findall(r"^(?:noenv|hc|hc_\w+)\(\) \{.*\}[ \t]*$", text, re.M)
    assert any(h.startswith("noenv()") for h in helpers), "run.sh: no noenv() helper"
    read = re.search(r"^INSTALL_ARGV=\(\)\n.*?^log \"install \(stack\.commands\.install\).*?$", text, re.S | re.M)
    assert read, "run.sh: no INSTALL_ARGV=() .. log \"install (stack.commands.install)...\" block"
    run = re.search(r"^if \(\( \$\{#INSTALL_ARGV\[@\]\} \)\); then\n.*?^fi$", text, re.S | re.M)
    assert run, "run.sh: no `if (( ${#INSTALL_ARGV[@]} )); then .. fi` block"
    return "\n".join(helpers), read.group(0), run.group(0)


def ci_yml_app_steps() -> list[str]:
    """The `run: |` script of every step with `id: app` in ci.yml (indentation removed)."""
    lines = CI_YML.read_text(encoding="utf-8").splitlines()
    starts = [i for i, ln in enumerate(lines) if re.match(r"\s*- name:", ln)] + [len(lines)]
    out = []
    for a, b in zip(starts, starts[1:]):
        step = lines[a:b]
        if not any(re.fullmatch(r"\s*id: app\s*", ln) for ln in step):
            continue
        run = next(i for i, ln in enumerate(step) if re.fullmatch(r"\s*run: \|\s*", ln))
        body = [ln for ln in step[run + 1:] if ln.strip() and not ln.lstrip().startswith("#")]
        indent = min(len(ln) - len(ln.lstrip()) for ln in body)
        out.append("\n".join(ln[indent:] for ln in body))
    return out


def doc_files() -> list[Path]:
    files = set()
    for g in DOC_GLOBS:
        files.update(Path(p) for p in glob.glob(str(REPO / g), recursive=True))
    return sorted(files)


def doc_commands() -> list[tuple[str, str]]:
    """(repo-relative file, command as written) for each backticked `pnpm …` (also \\`…\\` in shell strings)."""
    out = []
    for f in doc_files():
        rel = f.relative_to(REPO).as_posix()
        for m in re.finditer(r"`(pnpm [^`\\\n]*)\\?`", f.read_text(encoding="utf-8")):
            out.append((rel, m.group(1).strip()))
    assert out, "no backticked pnpm command found in DOC_GLOBS"
    return sorted(set(out))


def fill_doc(cmd: str, packages: list[str]) -> list[str]:
    s = cmd
    for ph in ("<CODE>-<NNN>-S<n>", "<scenario ID>", "<ID>"):
        s = s.replace(ph, SCENARIO)
    s = s.replace("test/public/<file>", "test/public/a.test.ts").replace("<file>", "frontend/src/a.ts")
    s = s.replace("test/public/…", "test/public/a.test.ts")
    s = s.replace("-t=…", f"-t={SCENARIO}").replace("…", "src/a.ts")
    pkg = re.search(r"<(package|pkg|[A-Za-z0-9._-]+(\|[A-Za-z0-9._-]+)+)>", s)
    if pkg:
        names = packages if pkg.group(1) in ("package", "pkg") else pkg.group(1).split("|")
        return [x for n in names for x in fill_doc(s[:pkg.start()] + n + s[pkg.end():], packages)]
    assert "<" not in s and ">" not in s, f"unknown placeholder in doc command {cmd!r}: teach fill_doc"
    return [s]


def guard_literal(name: str, pattern: str):
    m = re.search(pattern, GUARD.read_text(encoding="utf-8"), re.S)
    assert m, f"guard.mjs: {name} not found where this test looks for it; update guard_literal's pattern"
    return json.loads(re.sub(r"(\w+)\s*:", r'"\1":', m.group(1)))


# ---------------------------------------------------------------- (a) allowed commands are not blocked


class AllowedCommandsTest(unittest.TestCase):
    def test_settings_allow_entries_pass_the_guard_for_main(self) -> None:
        # bug caught: settings.json lets a command through that the guard then blocks: a dead rule or a guard too tight
        pairs = [(s, "main") for r in settings_allow() for s in rule_samples(r, SETTINGS_EXTRA)]
        self.assertEqual(blocked_list(pairs), [])

    def test_run_sh_role_tools_pass_the_guard_for_that_role(self) -> None:
        # bug caught: an agent in the pod is given a command (TOOLS_*) the guard refuses for its agent_type
        pairs = [(s, role) for role, rules in role_tools().items() for r in rules for s in rule_samples(r)]
        self.assertEqual(blocked_list(pairs), [])

    def test_profile_commands_pass_the_guard_for_their_scope(self) -> None:
        # bug caught: the stack profile's test / gate / install is refused for the agents meant to run it
        pairs = []
        for name, prof in profiles().items():
            for key, (scope, _) in PROFILE_SCOPE.get(name, {}).items():
                if isinstance(scope, list):
                    pairs += [(c, a) for c in profile_commands(prof, key) for a in scope]
        self.assertTrue(pairs)
        self.assertEqual(blocked_list(pairs), [])

    def test_local_ci_steps_pass_the_guard_for_main(self) -> None:
        # bug caught: a step of `pnpm ci:local` cannot be run on its own by the main session to debug a red CI
        pairs = [(shlex.join(argv), "main") for argv in local_ci_steps()]
        self.assertEqual(blocked_list(pairs), [])


# ---------------------------------------------------------------- (b) tables


class TablesTest(unittest.TestCase):
    def test_every_entry_has_a_one_line_reason(self) -> None:
        # bug caught: an exception added without saying why, so nobody can tell later whether it still holds
        reasons = [e[-1] for e in MUST_BLOCK + NOT_FOR_ROLE + GUARD_ONLY_DENY]
        reasons += [r for scopes in PROFILE_SCOPE.values() for _, r in scopes.values()]
        reasons += list(DOC_EXCEPTIONS.values())
        for r in reasons:
            self.assertRegex(r, r"^[^\n]{10,}$")

    def test_must_block_is_blocked(self) -> None:
        # bug caught: a guard change opens hidden tests, approvals or a scope-escaping test command
        pairs = [(c, a) for c, who, _ in MUST_BLOCK for a in (all_agents() if who == "*" else [who])]
        decisions = GUARD_RUN.decide(pairs)
        self.assertEqual([f"{a}: {c}" for (c, a), d in decisions.items() if d != "block"], [])

    def test_not_for_role_is_withheld_by_run_sh_and_left_to_it_by_the_guard(self) -> None:
        # bug caught: run.sh hands a writer the whole suite / ci:local, which only run.sh keeps from it
        tools = role_tools()
        for cmd, role, _ in NOT_FOR_ROLE:
            with self.subTest(cmd=cmd, role=role):
                self.assertIn(role, tools, f"{role} is not a run.sh role")
                self.assertEqual([r for r in tools[role] if rule_matches(r, cmd)], [])
        stale = blocked_list([(c, r) for c, r, _ in NOT_FOR_ROLE])
        self.assertEqual(stale, [], "the guard now blocks these: move them to MUST_BLOCK")

    def test_guard_only_deny_is_allowed_by_a_rule_and_blocked_by_the_guard(self) -> None:
        # bug caught: a prefix permission rule silently allows what only the guard is stopping
        tools = role_tools()
        allow = settings_allow()
        for cmd, agent, _ in GUARD_ONLY_DENY:
            with self.subTest(cmd=cmd, agent=agent):
                rules = allow + (tools.get(agent, []) if agent != "main" else [])
                self.assertTrue(any(rule_matches(r, cmd) for r in rules),
                                f"no allow rule for {agent} matches it any more: delete the entry")
        decisions = GUARD_RUN.decide([(c, a) for c, a, _ in GUARD_ONLY_DENY])
        self.assertEqual([f"{a}: {c}" for (c, a), d in decisions.items() if d != "block"], [])

    def test_profile_scope_covers_every_profile_and_command(self) -> None:
        # bug caught: a third profile is added to .claude/stacks/ and nothing checks its commands against the guard
        on_disk = set(profiles())
        unknown = on_disk - set(PROFILE_SCOPE)
        self.assertFalse(unknown, f"profile(s) {sorted(unknown)} in .claude/stacks/ have no PROFILE_SCOPE: add one "
                                  f"per command key ({', '.join(hc.COMMAND_KEYS)}) with a reason")
        self.assertEqual(set(PROFILE_SCOPE) - on_disk, set(), "PROFILE_SCOPE names a profile that is gone")
        active = config()["stack"]["name"]
        for name, scopes in PROFILE_SCOPE.items():
            with self.subTest(profile=name):
                self.assertEqual(set(scopes), set(hc.COMMAND_KEYS))
                for key, (scope, _) in scopes.items():
                    self.assertEqual(scope == "null", profiles()[name]["commands"][key] is None, f"{name}.{key}")
                    if name == active:
                        self.assertNotEqual(scope, "inactive", f"{name} is active: give {key} a real scope")

    def test_profile_block_scope_is_blocked(self) -> None:
        # bug caught: the hidden-test commands of the profile become runnable through Claude
        pairs = [(c, "main") for name, prof in profiles().items()
                 for key, (scope, _) in PROFILE_SCOPE.get(name, {}).items() if scope == "block"
                 for c in profile_commands(prof, key)]
        self.assertTrue(pairs)
        decisions = GUARD_RUN.decide(pairs)
        self.assertEqual([c for (c, _), d in decisions.items() if d != "block"], [])


# ---------------------------------------------------------------- (c) docs and prompts


class DocCommandsTest(unittest.TestCase):
    def test_backticked_pnpm_commands_pass_the_guard(self) -> None:
        # bug caught: a doc or prompt tells the agent a command form the guard refuses (e.g. `-t "ID"` vs `-t=ID`)
        packages = config()["packages"]
        found = doc_commands()
        pairs, origin = [], {}
        for f, cmd in found:
            if (f, cmd) in DOC_EXCEPTIONS:
                continue
            for s in fill_doc(cmd, packages):
                pairs.append((s, "main"))
                origin.setdefault(s, f"{f}: `{cmd}`")
        decisions = GUARD_RUN.decide(pairs)
        self.assertEqual(sorted({origin[c] for (c, _), d in decisions.items() if d == "block"}), [])

    def test_doc_exceptions_still_apply(self) -> None:
        # bug caught: an exception outlives its prose and would hide a new blocked command at the same place
        found = set(doc_commands())
        packages = config()["packages"]
        for key in DOC_EXCEPTIONS:
            with self.subTest(key=key):
                self.assertIn(key, found, "the doc no longer has this command: delete the exception")
                pairs = [(s, "main") for s in fill_doc(key[1], packages)]
                self.assertTrue(blocked_list(pairs), "the guard allows it now: delete the exception")


# ---------------------------------------------------------------- (d) copies of the stack schema


class SchemaCopiesTest(unittest.TestCase):
    def test_guard_schema_equals_harness_config_and_stack_adapter(self) -> None:
        # bug caught: a key or placeholder added on one side only: guard and Python accept different profiles
        self.assertEqual(guard_literal("STACK_KEYS", r"const STACK_KEYS = (\[[^\]]*\]);"), list(hc.STACK_KEYS))
        self.assertEqual(guard_literal("COMMAND_KEYS", r"const COMMAND_KEYS = (\[[^\]]*\]);"), list(hc.COMMAND_KEYS))
        self.assertEqual(guard_literal("PLACEHOLDERS", r"const PLACEHOLDERS = (\{.*?\});"),
                         {k: list(v) for k, v in hc.PLACEHOLDERS.items()})
        runners = guard_literal("runners", r"(\[[^\]]*\])\.includes\(s\.runner\)")
        self.assertEqual(sorted(runners), sorted(hc.RUNNERS))
        self.assertEqual(sorted(stack_adapter.PARSERS), sorted(hc.RUNNERS))

    def test_install_argv_is_the_profile_everywhere(self) -> None:
        # bug caught: switching the profile changes the install command in one place but not the others, or an
        # install loses --frozen-lockfile (a pod / CI run that rewrites the lockfile instead of failing on it)
        stack = config()["stack"]
        install = stack["commands"]["install"]
        # a literal install line in run.sh (a copy of the argv) is drift; what run.sh reads and runs is checked by
        # RunShInstallTest, by executing its lines
        for prog in {"pnpm", "npm", "yarn", "pip", "uv", "poetry"}:
            self.assertEqual(run_sh_installs([prog, "install"]), [], f"run.sh: a literal `noenv {prog} install …` line")
        # what run.sh gets from that read is the profile's argv
        out = subprocess.run([sys.executable, str(HERE / "harness_config.py"), "argv", "install", "--root", str(REPO)],
                             capture_output=True, text=True)
        if install is None:
            self.assertEqual(out.returncode, 3, out.stderr)
        else:
            self.assertEqual((out.returncode, out.stdout.splitlines()), (0, install), out.stderr)
        ci = [s for s in local_ci_steps() if s[:2] == ["pnpm", "install"]]
        if install is None:
            self.assertEqual(ci, [], "local-ci.sh installs, but stack.commands.install is null")
            return
        self.assertEqual(ci, [install], "local-ci.sh: the install step is not exactly stack.commands.install")
        if install[0] == "pnpm":
            self.assertIn("--frozen-lockfile", install, "stack.commands.install: pnpm without --frozen-lockfile")

    def test_ci_yml_app_check_reads_the_app_marker_and_fails_closed(self) -> None:
        # bug caught: ci.yml tests a hard-coded package.json (another profile's app never runs CI), or a missing /
        # broken harness.json reads as "no app" and every app job is skipped green
        steps = ci_yml_app_steps()
        self.assertEqual(len(steps), 2, "ci.yml: expected the `id: app` step in jobs ci and red-check")
        for body in steps:
            lines = body.splitlines()
            self.assertEqual(lines[0], "set -euo pipefail", body)
            self.assertIn('marker="$(python3 .specify/scripts/harness_config.py get stack.appMarker)"', lines, body)
            self.assertEqual(re.findall(r"\[ -f ([^\]]+) \]", body), ['"$marker"'], body)
            self.assertNotIn("package.json", body)
            self.assertNotIn("pyproject.toml", body)
            self.assertNotRegex(body, r"\|\||2>/dev/null|\bset \+e\b", "the read must fail the step, never be swallowed")
            self.assertIn('echo "present=true" >> "$GITHUB_OUTPUT"', body)
            self.assertEqual(body.count("present=false"), 1, body)
            # no marker is "skeleton" only when no file is tracked under areas.src (read fail-closed, same as above)
            self.assertIn('src="$(python3 .specify/scripts/harness_config.py get areas.src --list)"', [ln.strip() for ln in lines], body)
            self.assertIn('tracked="$(git ls-files -- "${src_dirs[@]}")"', [ln.strip() for ln in lines], body)
            self.assertIn("::error::app code present but stack.appMarker $marker not found", body)
            self.assertLess(body.index("git ls-files"), body.index("present=false"))
            # present=false only in the else branch of the marker test, after the read
            self.assertLess(body.index("harness_config.py get stack.appMarker"), body.index("present=false"))
        self.assertEqual(sorted(set(re.findall(r"steps\.app\.outputs\.(\w+)", CI_YML.read_text(encoding="utf-8")))),
                         ["present"])

    def test_ci_yml_app_check_behaves_fail_closed(self) -> None:
        # bug caught: the step sets present=false (skip) when harness.json is missing or invalid, or when app code is
        # committed but the marker file is missing (a renamed / forgotten marker skips all app CI, green)
        steps = ci_yml_app_steps()
        self.assertEqual(len(steps), 2, "ci.yml: expected the `id: app` step in jobs ci and red-check")
        for job, body in zip(("ci", "red-check"), steps):
            with self.subTest(job=job):
                self._check_app_step(body)

    def _check_app_step(self, body: str) -> None:
        cfg = config()
        marker = cfg["stack"]["appMarker"]
        src = cfg["areas"]["src"][-1]
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            git = ["git", "-c", "core.hooksPath=/dev/null", "-C", str(root)]
            subprocess.run([*git, "init", "-q"], check=True)
            (root / ".specify/scripts").mkdir(parents=True)
            shutil.copy(HERE / "harness_config.py", root / ".specify/scripts/harness_config.py")

            def run() -> tuple[int, str, str]:
                out = root.parent / f"{root.name}.out"
                out.write_text("")
                p = subprocess.run([BASH, "-c", MAPFILE_SHIM + body], cwd=root, capture_output=True, text=True,
                                   env={**os.environ, "GITHUB_OUTPUT": str(out)})
                res = out.read_text()
                out.unlink()
                return p.returncode, res, p.stdout + p.stderr

            rc, out, _ = run()  # no .claude/harness.json
            self.assertNotEqual(rc, 0)
            self.assertNotIn("present=", out)
            (root / ".claude").mkdir()
            (root / ".claude/harness.json").write_text("{not json")
            rc, out, _ = run()
            self.assertNotEqual(rc, 0)
            self.assertNotIn("present=", out)
            (root / ".claude/harness.json").write_text(json.dumps(cfg))
            self.assertEqual(run()[:2], (0, "present=false\n"))  # good read, no marker, no src: skeleton
            (root / src).mkdir(parents=True)
            (root / src / "app.ts").write_text("export {}\n")
            self.assertEqual(run()[:2], (0, "present=false\n"))  # untracked src file: still skeleton
            subprocess.run([*git, "add", f"{src}/app.ts"], check=True)
            rc, out, log = run()  # marker missing, src file tracked: app code without its marker
            self.assertNotEqual(rc, 0, log)
            self.assertNotIn("present=", out)
            self.assertIn(f"::error::app code present but stack.appMarker {marker} not found", log)
            self.assertIn(f"{src}/app.ts", log)
            (root / marker).parent.mkdir(parents=True, exist_ok=True)
            (root / marker).write_text("{}")
            self.assertEqual(run()[:2], (0, "present=true\n"))


class RunShInstallTest(unittest.TestCase):
    """Executes run.sh's own install lines (helpers, INSTALL_ARGV read, install run) in bash against a temp repo."""

    def run_lines(self, harness_json: str | None) -> tuple[int, list[str], list[str], str]:
        """(exit code, INSTALL_ARGV, argv run by the install block, output) with harness_json as .claude/harness.json."""
        helpers, read, run = run_sh_install_lines()
        script = "\n".join([
            "set -euo pipefail",
            'fail() { echo "FAIL: $*" >&2; exit 97; }',
            'log() { echo "LOG: $*" >&2; }',
            "BASE_BRANCH=base",
            MAPFILE_SHIM, helpers, read,
            'for a in ${INSTALL_ARGV[@]+"${INSTALL_ARGV[@]}"}; do printf "ARGV:%s\\n" "$a"; done',
            USERS_STUB,
            'as_gate() { for a in "$@"; do printf "RUN:%s\\n" "$a" >> ran; done; }',  # record the install, never run it
            "tree_list() { :; }; deps_to_root() { :; }; chown() { :; }",
            "PACKAGES=; DEPS=; pnpm_config_store_dir=x; pnpm_config_cache_dir=x; mkdir out",
            run.replace("/tmp/out/", "out/"),
        ])
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / ".specify/scripts").mkdir(parents=True)
            shutil.copy(HERE / "harness_config.py", root / ".specify/scripts/harness_config.py")
            if harness_json is not None:
                (root / ".claude").mkdir()
                (root / ".claude/harness.json").write_text(harness_json)
            p = subprocess.run([BASH, "-c", script], cwd=root, capture_output=True, text=True)
            ran_file = (root / "ran").read_text() if (root / "ran").exists() else ""
        lines = p.stdout.splitlines() + ran_file.splitlines()
        argv = [ln[5:] for ln in lines if ln.startswith("ARGV:")]
        ran = [ln[4:] for ln in lines if ln.startswith("RUN:")]
        return p.returncode, argv, ran, p.stdout + p.stderr

    def test_valid_profile_installs_the_profile_argv(self) -> None:
        # bug caught: run.sh calls harness_config.py wrongly (e.g. `get argv install`, exit 2) and every pod run
        # fails at setup, or it runs another argv than stack.commands.install
        cfg = config()
        install = cfg["stack"]["commands"]["install"] or ["pnpm", "install", "--frozen-lockfile"]
        cfg["stack"]["commands"]["install"] = install
        rc, argv, ran, log = self.run_lines(json.dumps(cfg))
        self.assertEqual((rc, argv, ran), (0, install, install), log)

    def test_null_install_installs_nothing_and_does_not_fail(self) -> None:
        # bug caught: exit 3 (install null) read as an error, so a profile without an install step can never run
        cfg = config()
        cfg["stack"]["commands"]["install"] = None
        rc, argv, ran, log = self.run_lines(json.dumps(cfg))
        self.assertEqual((rc, argv, ran), (0, [], []), log)
        self.assertIn("stack.commands.install is null: nothing to install", log)

    def test_invalid_harness_json_fails(self) -> None:
        # bug caught: an unreadable harness.json reads as "nothing to install" and the pod goes on without deps
        for content in ("{not json", None):
            with self.subTest(harness_json=content):
                rc, argv, ran, log = self.run_lines(content)
                self.assertEqual((rc, ran), (97, []), log)
                self.assertIn("FAIL: cannot read stack.commands.install", log)

if __name__ == "__main__":
    unittest.main()
