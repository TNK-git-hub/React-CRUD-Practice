"""Tests for the model tiers: harness/tiers.yaml, the tier of a task line, and dispatch.sh choosing and raising it.

Run: python3 -m unittest discover -s .specify/scripts
dispatch.sh is the real script in a temporary repo with a fake kubectl (DispatchCopy of test_dispatch_hidden.py).
"""

from __future__ import annotations

import csv
import json
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runs_csv  # noqa: E402
import spec_parse  # noqa: E402
import test_dispatch_hidden as tdh  # noqa: E402  (module import: its own test classes are not collected again)
import tiers  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
TABLE = (REPO / tiers.REL).read_text(encoding="utf-8")
RUN_SH = (REPO / "k8s/agents/run.sh").read_text(encoding="utf-8")


class TableTest(unittest.TestCase):
    def test_the_repo_table(self) -> None:
        data = tiers.load(REPO)
        self.assertEqual([tiers.model(data, x) for x in tiers.LABELS], ["claude-opus-5-6", "claude-sonnet-5-6", "claude-opus-5-6"])
        self.assertEqual(data["escalate_after"], "2")

    def test_the_models_are_full_names(self) -> None:
        # bug caught: an alias, which is another model in the pod's Claude Code than in the one of this machine
        for label, name in tiers.load(REPO)["subscription"].items():
            with self.subTest(label):
                self.assertRegex(name, r"^claude-[a-z]+-\d+-\d+$")

    def test_one_line_switches_the_backend(self) -> None:
        data = tiers.parse(re.sub(r"(?m)^backend: subscription", "backend: gateway", TABLE))
        self.assertEqual([tiers.model(data, x) for x in tiers.LABELS], ["strong", "fast", "judge"])

    def test_a_broken_table_is_refused(self) -> None:
        # bug caught: a typo that silently falls back to some model
        for name, old, new in (
            ("unknown backend", "backend: subscription", "backend: openrouter"),
            ("missing label", "  fast: claude-sonnet-5-6\n", ""),
            ("unknown label in steps", "  planner: strong", "  planner: medium"),
            ("key twice", "  fast: claude-sonnet-5-6\n", "  fast: claude-sonnet-5-6\n  fast: claude-opus-5-6\n"),
            ("wrong indentation", "  fast: claude-sonnet-5-6", "    fast: claude-sonnet-5-6"),
            ("no value", "  fast: claude-sonnet-5-6", "  fast:"),
            ("zero", "escalate_after: 2", "escalate_after: 0"),
            ("list", "escalate_after: 2", "- escalate_after"),
        ):
            with self.subTest(name):
                self.assertEqual(TABLE.count(old), 1)
                with self.assertRaises(tiers.TiersError):
                    tiers.parse(TABLE.replace(old, new))

    def test_a_ceiling_that_is_no_ceiling_is_refused(self) -> None:
        # bug caught: a session without a ceiling because of a typo in the table
        for key, good in (("max_turns", "100"), ("max_usd", "3")):
            block = re.search(rf"(?m)^{key}:\n(  .*\n)+", TABLE)[0]
            self.assertIn(f"  fast: {good}\n", block)
            for bad in ("0", "-5", "many", "", "1.5", "007", "1e3", "1001"):
                with self.subTest(key=key, value=bad), self.assertRaises(tiers.TiersError):
                    tiers.parse(TABLE.replace(block, block.replace(f"  fast: {good}", f"  fast: {bad}".rstrip())))
            for name, new in (("no block", ""), ("one label", block.replace(f"  fast: {good}\n", "")),
                              ("a label too many", block + "  judge: 5\n")):
                with self.subTest(key=key, block=name), self.assertRaises(tiers.TiersError):
                    tiers.parse(TABLE.replace(block, new))

    def test_agent_files_use_the_model_of_their_step(self) -> None:
        # bug caught: tiers.yaml and the `model:` line of an interactive agent drift apart
        data = tiers.load(REPO)
        for step, label in data["steps"].items():
            if step == "main-session":
                continue  # not an agent file: next test
            with self.subTest(step):
                front = (REPO / f".claude/agents/{step}.md").read_text(encoding="utf-8").split("\n---\n")[0]
                self.assertEqual(re.findall(r"(?m)^model: (.*)$", front), [data["subscription"][label]])

    def test_the_main_session_uses_the_model_of_its_step(self) -> None:
        # bug caught: the default model of the project (/speckit-clarify runs in it) drifts from tiers.yaml
        data = tiers.load(REPO)
        settings = json.loads((REPO / ".claude/settings.json").read_text(encoding="utf-8"))
        self.assertEqual(settings.get("model"), data["subscription"][data["steps"]["main-session"]])

    def test_pod_agents_have_no_model_of_their_own(self) -> None:
        # bug caught: a `model:` line in the agent file would fight the --model run.sh passes
        for role in re.findall(r"^\s*run_agent ([a-z-]+) ", RUN_SH, re.M):
            with self.subTest(role):
                front = (REPO / f".claude/agents/{role}.md").read_text(encoding="utf-8").split("\n---\n")[0]
                self.assertNotRegex(front, r"(?m)^model:")


class TaskTierTest(unittest.TestCase):
    def tier(self, tail: str) -> str | None:
        return spec_parse.parse_tasks(f"- [ ] T001 Do it — Scenarios: ABC-001-S1{tail}")[0][0].tier

    def test_valid(self) -> None:
        self.assertEqual(self.tier(" — tier: fast (1 file, happy path only)"), "fast")
        self.assertEqual(self.tier(" — tier: strong (permission rule)  "), "strong")

    def test_invalid(self) -> None:
        for tail in ("", " — tier: medium (x)", " — tier: fast", " — tier: fast ()", " — tier: fast ([reason])",
                     " — tier: Fast (x)", " - tier: fast (x)", " — tier: fast (x) and more",
                     " — tier: strong (x) — tier: fast (y)"):
            with self.subTest(tail):
                self.assertIsNone(self.tier(tail))

    def test_highest_tier_of_the_selected_tasks(self) -> None:
        text = "- [ ] T001 a — tier: fast (x)\n- [ ] T002 b — tier: strong (y)\n- [ ] T003 c — tier: fast (z)\n"
        self.assertEqual(spec_parse.highest_tier(spec_parse.select_tasks(text, None)), "strong")
        self.assertEqual(spec_parse.highest_tier(spec_parse.select_tasks(text, ["T001", "T003"])), "fast")

    def test_template_tasks_are_placeholders_not_valid_tiers(self) -> None:
        # bug caught: a sample line of the template left in tasks.md passes as a real decision
        text = (REPO / ".specify/templates/overrides/tasks-template.md").read_text(encoding="utf-8")
        lines = [line for line in text.splitlines() if re.match(r"- \[ \] T\d+ ", line)]
        self.assertGreater(len(lines), 15)
        for line in lines:
            self.assertRegex(line, r" — tier: (fast|strong) \(\[")
            self.assertIsNone(spec_parse.parse_tasks(line)[0][0].tier)


class RunsCsvTest(unittest.TestCase):
    def test_append_reads_back(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runs_csv.append(Path(tmp), {"job": "a", "reason": 'x, "y"\nz', "model": "=1+1"})
            runs_csv.append(Path(tmp), {"job": "b"})
            with (Path(tmp) / runs_csv.REL).open(newline="") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual([r["job"] for r in rows], ["a", "b"])
            self.assertEqual((rows[0]["reason"], rows[0]["model"]), ('x, "y" z', "'=1+1"))
            self.assertEqual(rows[0]["cost_usd"], "")  # unknown is empty, never 0

    def test_another_header_or_column_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / runs_csv.REL
            path.parent.mkdir(parents=True)
            path.write_text("date,job\n")
            with self.assertRaises(ValueError):
                runs_csv.append(Path(tmp), {"job": "a"})
            self.assertEqual(path.read_text(), "date,job\n")
            with self.assertRaises(ValueError):
                runs_csv.append(Path(tmp), {"nope": "a"})

    def test_a_file_from_before_pod_result_is_upgraded(self) -> None:
        # bug caught: the numbers of earlier runs lost or shifted, or every later run refused, by the new columns
        first = ("date,job,change,task,runtime,tier,model,tokens_in,tokens_out,cost_usd,gate_red,mutation,hidden,seconds,"
                 "result,escalated,reason,pr\n")
        old = '2026-12-24T11:30:41+07:00,a,,,claude,fast,sonnet,,,,0,ok,,176,FAILED,,"gh, failed",\n'
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / runs_csv.REL
            tdh.write(path, first + old)
            for job in ("b", "c"):
                runs_csv.append(Path(d), {"job": job, "pod_result": "SUCCESS"})
            rows = list(csv.DictReader(path.open(newline="")))
            self.assertEqual([(r["job"], r["reason"], r["seconds"], r["pod_result"]) for r in rows],
                             [("a", "gh, failed", "176", ""), ("b", "", "", "SUCCESS"), ("c", "", "", "SUCCESS")])
            self.assertEqual(path.read_text().splitlines()[0], first.strip() + ",pod_result,pr_result,model_used")
            tdh.write(path, first + "1,2,3\n")
            with self.assertRaises(ValueError):
                runs_csv.append(Path(d), {"job": "b"})
            self.assertEqual(path.read_text(), first + "1,2,3\n")  # refused: left as it was

    def test_the_committed_file_has_the_header(self) -> None:
        first = (REPO / runs_csv.REL).read_text(encoding="utf-8").split("\n", 1)[0]
        self.assertEqual(first.split(","), list(runs_csv.COLUMNS))


# FAKE_PNPM_KILL; INT goes to the whole process group, as Ctrl-C does, and pnpm handles it and exits 130, as node programs do
FAKE_PNPM_CTRL_C = tdh.FAKE_PNPM_KILL.replace('if sys.argv[1:4] ==', """if sys.argv[1:4] == ["exec", "vitest", "run"] and os.environ["FAKE_KILL_SIG"] == "INT":
    import time
    signal.signal(signal.SIGINT, lambda *a: sys.exit(130))
    os.killpg(int(os.environ["FAKE_KILL_PID"]), signal.SIGINT)
    time.sleep(5)
if sys.argv[1:4] ==""", 1)


# `mktemp -d` in $TMPDIR: the one of macOS ignores TMPDIR, so a folder left behind would not be seen
FAKE_MKTEMP_HERE = tdh.FAKE_LOGGER + """
a = sys.argv[1:]
real = os.environ["FAKE_REAL_MKTEMP"]
os.execv(real, [real, *(["-d", os.environ["TMPDIR"] + "/tmp.XXXXXX"] if a == ["-d"] else a)])
"""


class DispatchTierTest(tdh.DispatchCopy):
    CHANGE = "001-tier"
    PR = "https://example.invalid/pull/9"
    RED = "==> METRICS tier=fast gate_red=2 mutation=none\n==> RESULT: FAILED reason=local CI still failing after 1 fix attempts artifact=ready"

    def setUp(self) -> None:
        super().setUp()
        self.fake("gh", tdh.FAKE_GH_FAILS)
        # each pod run prints the next file of $FAKE_PODS (the last one again when they run out)
        self.fake("kubectl", tdh.FAKE_KUBECTL.replace(
            'print(os.environ["FAKE_POD_LOG"])',
            'd = os.environ["FAKE_PODS"]; n = int(open(d + "/n").read()); open(d + "/n", "w").write(str(n + 1))\n'
            '    print(open(d + "/" + str(min(n, len(os.listdir(d)) - 2))).read())').replace(
            "    sys.stdin.read()\n", '    open(os.environ["FAKE_APPLIED"], "a").write(sys.stdin.read())\n'))
        self.pods = self.tmp / "pods"
        self.applied = self.tmp / "applied.yaml"
        self.env |= {"FAKE_PODS": str(self.pods), "FAKE_APPLIED": str(self.applied)}
        self.tasks("- [ ] T001 a — Scenarios: ABC-001-S1 — tier: fast (1 file)",
                   "- [ ] T002 b — Scenarios: ABC-001-S2 — tier: strong (permission rule)")

    def tasks(self, *lines: str) -> None:
        cdir = self.root / "specs/changes" / self.CHANGE
        tdh.write(cdir / "spec.md", "---\nkind: delta\nstatus: approved\n---\n# Spec\n")
        tdh.write(cdir / "tasks.md", "# Tasks\n\n" + "\n".join(lines) + "\n")

    def go(self, *args: str, pods: tuple[str, ...] = ()) -> tuple[int, list[str]]:
        self.pods.mkdir(exist_ok=True)
        tdh.write(self.pods / "n", "0")
        for i, text in enumerate(pods):
            tdh.write(self.pods / str(i), text)
        r = self.dispatch("tier", "-", "--title", "T", "--change", self.CHANGE, *args)
        self.err = r.stderr
        return r.returncode, r.stdout.splitlines()

    def rows(self) -> list[dict]:
        with (self.root / runs_csv.REL).open(newline="") as f:
            return list(csv.DictReader(f))

    def pod_env(self, name: str) -> list[str]:
        return re.findall(rf"\{{ name: {name}, value: \"?([^\" }}]+)", self.applied.read_text())

    def test_the_tier_picks_the_model(self) -> None:
        for selected, want in (("T001", "tier=fast model=claude-sonnet-5-6"), ("T002", "tier=strong model=claude-opus-5-6"),
                               ("T001,T002", "tier=strong model=claude-opus-5-6")):
            with self.subTest(selected):
                code, lines = self.go("--tasks", selected, "--dry-run")
                self.assertEqual(code, 0, self.err)
                self.assertIn(want, lines[-1])
                self.assertNotIn("__", "\n".join(line for line in lines if "value:" in line))

    def test_the_ceilings_reach_the_pod(self) -> None:
        for task, want in (("T001", ("100", "3")), ("T002", ("200", "10"))):
            with self.subTest(task):
                self.applied.write_text("")
                self.go("--tasks", task, pods=("==> RESULT: FAILED reason=x",))
                self.assertEqual((self.pod_env("MAX_TURNS"), self.pod_env("MAX_USD")), ([want[0]], [want[1]]))

    def test_no_job_without_ceilings(self) -> None:
        path = self.root / tiers.REL
        for old, new in (("  fast: 100\n", "  fast: 0\n"), ("max_usd:\n  strong: 10\n  fast: 3\n", "")):
            with self.subTest(new):
                path.write_text(TABLE.replace(old, new))
                self.assertNotEqual(path.read_text(), TABLE)
                code, lines = self.go("--tasks", "T001", pods=("==> RESULT: SUCCESS",))
                self.assertEqual((code, lines[-1]), (1, "RESULT: FAILED reason=harness/tiers.yaml missing or invalid (see tiers.py above)"))
                self.assertEqual(self.calls("kubectl"), [])

    def test_a_ceiling_alone_does_not_escalate(self) -> None:
        # decided: a session that runs in circles would do it again with strong, for more money. A person looks first
        for metrics, runs in (("gate_red=0 mutation=ok limit_hits=2", 1), ("gate_red=0 mutation=low limit_hits=1", 2)):
            with self.subTest(metrics):
                self.applied.write_text("")
                _, lines = self.go("--tasks", "T001", pods=(
                    f"==> METRICS tier=fast {metrics}\n==> RESULT: FAILED reason=review not approved after 2 rounds",
                    "==> METRICS tier=strong gate_red=0 mutation=ok limit_hits=0\n==> RESULT: FAILED reason=x"))
                self.assertEqual(len(self.pod_env("MODEL")), runs)
                hits = metrics[-1]
                self.assertEqual([x for x in lines if "at a ceiling" in x], [
                    f"WARN: {hits} agent session(s) stopped at a ceiling of harness/tiers.yaml (100 turns, 3 USD); see the WARN lines of the log"])

    def test_a_job_that_reaches_its_deadline_is_named(self) -> None:
        # the pod is killed without a RESULT line. Bug caught: dispatch.sh ended there too, without a word (grep found
        # nothing, and pipefail with set -e stopped the script)
        path = self.bin / "kubectl"
        text = path.read_text()
        self.assertEqual(text.count("sys.exit(0)"), 1)
        path.write_text(text.replace("sys.exit(0)", 'if args[:2] == ["get", "job"]:\n    print("DeadlineExceeded")\nsys.exit(0)'))
        code, lines = self.go("--tasks", "T001", pods=("==> [t] CI gate: running pnpm ci:local (round 3)",))
        self.assertEqual(code, 1)
        self.assertRegex(lines[-1], r"^RESULT: FAILED reason=pod ended without a result line \(job status: DeadlineExceeded\); see k8s/agents/logs/")
        self.assertEqual(self.pod_env("MODEL"), ["claude-sonnet-5-6"])  # and no second run

    def test_a_collect_without_a_result_is_named(self) -> None:
        # bug caught: the same silent end, when collect.sh dies before its RESULT line
        tdh.write(self.root / "k8s/agents/collect.sh", "echo oops; exit 1\n")
        code, lines = self.go("--tasks", "T002", pods=("==> RESULT: SUCCESS artifact=ready",))
        self.assertEqual((code, lines[-1]), (1, "RESULT: FAILED reason=collect.sh printed no result (pod: SUCCESS artifact=ready)"))

    def test_a_task_without_tier_stops_the_dispatch(self) -> None:
        self.tasks("- [ ] T001 a — Scenarios: ABC-001-S1")
        code, lines = self.go("--dry-run")
        self.assertEqual(code, 1)
        self.assertIn("has no valid tier", lines[-1])
        self.assertIn("task T001 must end with", self.err)
        self.assertEqual(self.calls("kubectl"), [])

    def test_the_approved_tier_cannot_be_overridden(self) -> None:
        code, lines = self.go("--tier", "fast", "--dry-run")
        self.assertEqual((code, "--tier cannot go with --change" in lines[-1]), (1, True), lines)

    def test_gateway_backend_is_refused_until_the_pod_is_connected(self) -> None:
        path = self.root / tiers.REL
        path.write_text(path.read_text().replace("backend: subscription", "backend: gateway"))
        code, lines = self.go("--dry-run")
        self.assertEqual((code, "G-13" in lines[-1]), (1, True), lines)

    def test_red_gates_escalate_once_to_strong(self) -> None:
        strong = "==> METRICS tier=strong gate_red=3 mutation=none\n==> RESULT: FAILED reason=local CI still failing after 2 fix attempts"
        code, lines = self.go("--tasks", "T001", pods=(self.RED, strong))
        self.assertEqual(code, 1)
        self.assertEqual([line for line in lines if line.startswith("ESCALATE:")],
                         ["ESCALATE: tier runs again with strong: CI gate red 2 times"])
        self.assertEqual(lines[-1], "RESULT: FAILED reason=local CI still failing after 2 fix attempts")
        self.assertEqual(self.pod_env("MODEL"), ["claude-sonnet-5-6", "claude-opus-5-6"])
        self.assertEqual(self.pod_env("MAX_FIX_ATTEMPTS"), ["1", "2"])  # fast stops at its 2nd red gate
        self.assertEqual(self.calls("gh"), [])  # no PR for the fast branch
        self.assertEqual([(r["tier"], r["model"], r["gate_red"], r["escalated"], r["result"]) for r in self.rows()],
                         [("fast", "claude-sonnet-5-6", "2", "to strong", "FAILED"), ("strong", "claude-opus-5-6", "3", "from fast", "FAILED")])

    def test_low_mutation_escalates_other_review_failures_do_not(self) -> None:
        for mutation, runs in (("low", 2), ("ok", 1), ("none", 1)):  # none: stryker timed out
            with self.subTest(mutation):
                self.applied.write_text("")
                self.go("--tasks", "T001", pods=(
                    f"==> METRICS tier=fast gate_red=0 mutation={mutation}\n"
                    "==> RESULT: FAILED reason=review not approved after 2 rounds (draft PR for a human)",
                    f"==> METRICS tier=strong gate_red=0 mutation=ok\n==> RESULT: SUCCESS pr={self.PR}"))
                self.assertEqual(len(self.pod_env("MODEL")), runs)

    # ---- the real run_private inside dispatch.sh (gh, pnpm and kubectl are fake, git is real)
    GREEN = f"==> METRICS tier=fast gate_red=0 mutation=ok\n==> RESULT: SUCCESS pr={PR}"
    BRANCH = "agent/tier-20260102"

    def hidden_run(self, pnpm: str) -> None:
        """A PR branch on origin, hidden tests on this machine, and a pnpm that runs them."""
        tdh.git(self.root, "checkout", "-q", "-b", self.BRANCH)
        for pkg in tdh.CONFIG["packages"]:
            tdh.write(self.root / pkg / "package.json", "{}\n")
            tdh.git(self.root, "add", f"{pkg}/package.json")
        tdh.git(self.root, "commit", "-q", "-m", "agent work")
        tdh.git(self.root, "push", "-q", "origin", self.BRANCH)
        tdh.git(self.root, "checkout", "-q", self.BASE)
        self.plant_hidden("tier", "secret-canary")
        self.fake("gh", tdh.FAKE_GH_BRANCH)
        self.fake("git", tdh.FAKE_GIT_PASS)
        self.fake("pnpm", pnpm)
        self.fake("mktemp", FAKE_MKTEMP_HERE)
        self.env |= {"FAKE_BRANCH": self.BRANCH, "FAKE_SEEN": str(self.tmp / "seen.log"),
                     "FAKE_TEST_FILE": tdh.CONFIG["stack"]["testFile"],
                     "FAKE_REAL_GIT": shutil.which("git") or "/usr/bin/git",
                     "FAKE_REAL_MKTEMP": shutil.which("mktemp") or "/usr/bin/mktemp"}

    def assert_hidden_run_clean(self, logs: int) -> None:
        """Only the logs are left: no worktree folder or registration, no ref, no temporary folder of dispatch.sh."""
        left = [p.name for p in self.state.iterdir()]
        self.assertEqual([n for n in left if not re.fullmatch(r"tier-private-[\dT-]+\.log", n)], [])
        self.assertLessEqual(len(left), logs)  # two runs within one second share the name
        self.assertEqual(tdh.git(self.root, "worktree", "list", "--porcelain").count("worktree "), 1)
        self.assertEqual(tdh.git(self.root, "for-each-ref", "refs/hidden-run"), "")
        self.assertIn(["-d"], [c["args"] for c in self.calls("mktemp")])  # dispatch.sh did make its folder here
        self.assertEqual(list((self.tmp / "mktemp").iterdir()), [])

    def test_failing_hidden_tests_on_a_green_pr_escalate_once_and_leave_nothing(self) -> None:
        failing = tdh.FAKE_PNPM.replace('"numFailedTests": 0, "numPassedTests": len(tests)',
                                        '"numFailedTests": len(tests), "numPassedTests": 0').replace('"passed"', '"failed"')
        self.assertNotIn('"passed"', failing)
        self.hidden_run(failing)
        code, lines = self.go("--tasks", "T001", pods=(self.GREEN,))
        self.assertEqual(code, 0, self.err)
        self.assertEqual(len([line for line in lines if line.startswith("PRIVATE: FAIL (")]), 2, lines)
        self.assertEqual([line for line in lines if line.startswith("ESCALATE:")],
                         ["ESCALATE: tier runs again with strong: hidden tests failed while the public tests passed"])
        self.assertIn(f"Close {self.PR}: the strong run opens its own PR", lines)
        self.assertEqual(self.pod_env("MODEL"), ["claude-sonnet-5-6", "claude-opus-5-6"])  # once: the strong run also fails them and stops
        self.assertEqual([(r["hidden"], r["escalated"]) for r in self.rows()],
                         [("FAIL", "to strong"), ("FAIL", "from fast")])
        refs = {c["args"][-1].split(":")[-1] for c in self.calls("git")
                if "fetch" in c["args"] and "refs/hidden-run/" in c["args"][-1]}
        self.assertEqual(len(refs), 2, refs)  # each run had its own ref ...
        self.assert_hidden_run_clean(logs=2)  # ... and both are gone
        # the pod of the strong run is not told why it runs, and nothing shows the content of the tests
        for cm in self.configmap_values():
            for value in cm["data"].values():
                self.assertNotIn("hidden tests failed", value)
        self.assertNotIn("hidden tests failed", self.applied.read_text())
        self.assertNotIn("secret-canary", (self.root / runs_csv.REL).read_text() + "\n".join(lines) + self.err)

    def test_passing_hidden_tests_do_not_escalate(self) -> None:
        self.hidden_run(tdh.FAKE_PNPM)
        code, lines = self.go("--tasks", "T001", pods=(self.GREEN,))
        self.assertEqual((code, lines[-1]), (0, f"RESULT: SUCCESS pr={self.PR}"), self.err)
        self.assertEqual([(r["tier"], r["hidden"], r["escalated"]) for r in self.rows()], [("fast", "PASS", "")])
        self.assert_hidden_run_clean(logs=1)

    def start(self, pods: tuple[str, ...]) -> tuple[int, str]:
        """dispatch.sh with its stdout in a file ($FAKE_STDOUT) and its pid in $FAKE_KILL_PID, for the fake pnpm."""
        self.pods.mkdir(exist_ok=True)
        tdh.write(self.pods / "n", "0")
        for i, text in enumerate(pods):
            tdh.write(self.pods / str(i), text)
        out = self.tmp / "stdout"
        with out.open("w") as f:
            r = subprocess.run([tdh.BASH, "-c", 'export FAKE_KILL_PID=$$; exec "$0" "$@"', tdh.BASH,
                                str(self.root / "k8s/agents/dispatch.sh"), "tier", "-", "--title", "T",
                                "--change", self.CHANGE, "--tasks", "T001"], cwd=self.root, text=True,
                               env={**self.env, "FAKE_STDOUT": str(out)}, stdout=f, stderr=subprocess.PIPE,
                               start_new_session=True,  # its own group: the INT must not reach this test
                               # a suite started with `&` ignores SIGINT, and bash cannot trap a signal ignored at its start
                               preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
        self.err = r.stderr
        return r.returncode, out.read_text()

    def test_the_user_sees_the_hidden_run_start(self) -> None:
        # bug caught: "Running hidden tests on ..." held back until the hidden run, minutes long, has ended
        self.hidden_run(tdh.FAKE_PNPM.replace("args = sys.argv[1:]\n", """args = sys.argv[1:]
if args[:1] == ["install"]:
    open(os.environ["FAKE_STDOUT"] + ".at-install", "w").write(open(os.environ["FAKE_STDOUT"]).read())
""", 1))
        code, _ = self.start((self.GREEN,))
        self.assertEqual(code, 0, self.err)
        self.assertIn(f"\nRunning hidden tests on {self.BRANCH} -> ", (self.tmp / "stdout.at-install").read_text())

    def test_a_signal_during_the_hidden_run_ends_the_dispatch(self) -> None:
        self.hidden_run(FAKE_PNPM_CTRL_C)
        for n, (sig, want) in enumerate((("INT", 130), ("TERM", 143), ("HUP", 129)), 1):
            with self.subTest(sig):
                self.env["FAKE_KILL_SIG"] = sig
                self.applied.write_text("")
                code, out = self.start((self.GREEN,))
                self.assertEqual(code, want, out + self.err)
                self.assertIn("\nRunning hidden tests on ", out)
                self.assertNotRegex(out, r"(?m)^(PRIVATE|RESULT|ESCALATE):")
                self.assertEqual(self.pod_env("MODEL"), ["claude-sonnet-5-6"])
                self.assertFalse((self.root / runs_csv.REL).exists())
                self.assert_hidden_run_clean(logs=n)

    def test_the_model_and_tokens_the_pod_reported(self) -> None:
        for match, used in (("yes", "claude-opus-5-6"), ("no", "claude-sonnet-5-6+claude-haiku-5-5")):
            with self.subTest(match):
                _, lines = self.go("--tasks", "T002", pods=(
                    f"==> METRICS tier=strong gate_red=0 mutation=ok tokens_in=6921 tokens_out=205 cost_usd=0.0246 model_used={used} "
                    f"model_match={match}\n==> RESULT: SUCCESS pr={self.PR}",))
                row = self.rows()[-1]
                self.assertEqual([row[k] for k in ("model", "model_used", "tokens_in", "tokens_out", "cost_usd")],
                                 ["claude-opus-5-6", used, "6921", "205", "0.0246"])
                self.assertEqual([line for line in lines if line.startswith("WARN: a session did not run on")],
                                 [] if match == "yes" else [f"WARN: a session did not run on the model asked for: claude-opus-5-6 asked, {used} used (see the WARN lines of the log)"])

    def test_forged_numbers_are_dropped(self) -> None:
        self.go("--tasks", "T002", pods=(
            "==> METRICS tier=strong gate_red=0 mutation=ok tokens_in=1e9 tokens_out=9999999999999 cost_usd=-1.0000 "
            f"model_used=$(id) model_match=maybe\n==> RESULT: SUCCESS pr={self.PR}",))
        self.assertEqual([self.rows()[0][k] for k in ("tokens_in", "tokens_out", "cost_usd", "model_used")], [""] * 4)

    def test_a_forged_metrics_line_is_not_trusted_past_its_format(self) -> None:
        self.go("--tasks", "T002", pods=(
            f"==> METRICS tier=x gate_red=$(id) mutation=great\n==> RESULT: SUCCESS pr={self.PR}",))
        self.assertEqual([(r["gate_red"], r["mutation"], r["result"]) for r in self.rows()], [("", "", "SUCCESS")])


class RunShPlanTest(unittest.TestCase):
    def test_plan_of_takes_only_the_plan_section(self) -> None:
        import subprocess
        func = next(line for line in RUN_SH.splitlines() if line.startswith("plan_of() "))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "o"
            out.write_text("intro\n## Plan\n- a.ts\n### detail\nb\n## Result\nc\n")
            r = subprocess.run([tdh.BASH, "-c", f'{func}\nplan_of "$1"', "x", str(out)], capture_output=True, text=True)
        self.assertEqual(r.stdout, "- a.ts\n### detail\nb\n")


if __name__ == "__main__":
    unittest.main()
