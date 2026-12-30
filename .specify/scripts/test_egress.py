"""Tests of control G-12 where it meets the pod pipeline: what dispatch.sh and run.sh do when the network is not closed.

The proxy, preflight.mjs and egress.sh have their own tests (k8s/egress/*.test.mjs). Here the real dispatch.sh runs with a
fake cluster, and the real run.sh with fake programs.

Run: python3 -m unittest discover -s .specify/scripts
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_dispatch_hidden as tdh  # noqa: E402
from test_run_gates import BASH, USERS_STUB, between, run_sh  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
PR = "https://example.invalid/pull/9"


class DispatchNetworkTest(tdh.DispatchCopy):
    def setUp(self) -> None:
        super().setUp()
        self.fake("gh", tdh.FAKE_GH_FAILS)
        self.applied = self.tmp / "applied.yaml"
        self.fake("kubectl", tdh.FAKE_KUBECTL.replace(
            "    sys.stdin.read()\n", '    open(os.environ["FAKE_APPLIED"], "a").write(sys.stdin.read())\n'))
        self.env |= {"FAKE_APPLIED": str(self.applied)}
        # collect.sh is only there to be seen: no test here may reach it unless it says so
        self.collected = self.tmp / "collected"
        tdh.write(self.root / "k8s/agents/collect.sh", f'echo x >> "{self.collected}"; echo "RESULT: SUCCESS pr={PR}"\n')

    def run_job(self, pod_log: str = "==> RESULT: SUCCESS branch=agent/x", *flags: str) -> tuple[int, list[str]]:
        r = self.dispatch("net", "task.md", "--title", "T", "--no-private", *flags, pod_log=pod_log)
        self.err = r.stderr
        return r.returncode, r.stdout.splitlines()

    def test_no_job_unless_the_check_passes_with_every_value(self) -> None:
        good = {"EGRESS_STATE": "a-1:0", "EGRESS_PROXY": "http://10.96.7.7:3128", "EGRESS_CLOSED": "1.1.1.1:443",
                "EGRESS_LIST_SHA": "0" * 64}
        cases = [({"FAKE_CHECK_RC": "1"}, "would not be closed off")]
        for name in good:
            for bad in (None, "", "x|y"):
                values = {**good, name: bad}
                cases.append(({"FAKE_CHECK": "".join(f"{k}={v}\\n" for k, v in values.items() if v is not None)}, f"no valid {name}"))
        for env, want in cases:
            with self.subTest(env):
                self.env |= {"FAKE_CHECK_RC": "0", **env}
                code, lines = self.run_job()
                self.assertEqual(code, 1)
                self.assertRegex(lines[-1], f"^RESULT: FAILED reason=network: .*{want}")
                changing = [c["args"] for c in self.calls("kubectl") if c["args"][0] in ("create", "apply", "delete")]
                self.assertEqual(changing, [])

    def test_the_pod_gets_the_checked_values_and_the_preflight(self) -> None:
        code, lines = self.run_job()
        self.assertEqual(code, 0, self.err)
        job = self.applied.read_text()
        for name, value in (("HTTPS_PROXY", "http://10.96.7.7:3128"), ("https_proxy", "http://10.96.7.7:3128"),
                            ("EGRESS_CLOSED", "1.1.1.1:443 10.96.0.1:443"), ("EGRESS_LIST_SHA", "0" * 64)):
            self.assertIn(f'{{ name: {name}, value: "{value}" }}', job)
        self.assertNotRegex(job, r'value: "?__')
        script = [c["data"] for c in self.configmap_values() if c["name"] == "agent-script"][0]
        self.assertEqual(script["preflight.mjs"], (REPO / "k8s/egress/preflight.mjs").read_text())
        self.assertEqual(lines[-1], "RESULT: SUCCESS branch=agent/x")
        self.assertIn("  2 gitlab.com:443 reason=not-in-allowlist", lines)
        self.assertRegex(self.egress.read_text(), r"(?m)^denied \d+s 10\.244\.0\.9$")

    def test_the_policy_selects_the_pod_of_the_template(self) -> None:
        # bug caught: a renamed label, and the agent pod is no longer covered by the policy
        template = (REPO / "k8s/agents/job-template.yaml").read_text()
        policy = (REPO / "k8s/egress/egress.yaml").read_text().split("name: agent-only-to-egress-proxy")[1]
        label = re.search(r"podSelector:\n\s+matchLabels: \{ app: ([\w-]+) \}", policy)[1]
        self.assertIn(f"        app: {label}\n", template.split("  template:\n")[1])
        for line in ("automountServiceAccountToken: false", "dnsPolicy: None", 'drop: ["ALL"]'):
            self.assertRegex(template, rf"(?m)^\s+[^#\n]*{re.escape(line)}")
        # NET_RAW would let the pod get around the filter: dropped with ALL, and never added back
        self.assertNotIn("NET_RAW", template)

    def test_kindnet_restarted_or_unreadable_fails_a_green_job_without_a_pr(self) -> None:
        for env in ({"FAKE_STATE": "b-2:0"}, {"FAKE_STATE": "a-1:1"}, {"FAKE_STATE": ""}, {"FAKE_STATE_RC": "1"}):
            with self.subTest(env):
                old = dict(self.env)
                self.env |= env
                code, lines = self.run_job("==> RESULT: SUCCESS artifact=ready")
                self.env = old
                self.assertEqual(code, 1)
                self.assertRegex(lines[-1], "^RESULT: FAILED reason=network: kindnet restarted")
                self.assertIn("Pod: RESULT: SUCCESS artifact=ready", lines)
                self.assertFalse(self.collected.exists())
        # the control: the same job with an unchanged kindnet is collected
        code, lines = self.run_job("==> RESULT: SUCCESS artifact=ready")
        self.assertEqual((code, lines[-1], self.collected.exists()), (0, f"RESULT: SUCCESS pr={PR}", True))

    def test_a_network_failure_never_runs_again_with_strong(self) -> None:
        red = "==> METRICS tier=fast gate_red=2 mutation=low\n==> RESULT: FAILED reason="
        ci = "local CI still failing after 1 fix attempts artifact=ready"
        for name, env, reason in (("kindnet", {"FAKE_STATE": "b-2:0"}, ci), ("kindnet", {"FAKE_STATE": "b-2:0"}, "review not approved"),
                                  ("the pod", {}, "network: 1.1.1.1:443 answers without the proxy artifact=ready")):
            with self.subTest(name, reason=reason):
                old = dict(self.env)
                self.env |= env
                code, lines = self.run_job(red + reason, "--tier", "fast")
                self.env = old
                self.assertEqual(code, 1)
                self.assertRegex(lines[-1], "^RESULT: FAILED reason=network: ")
                self.assertNotIn("artifact=ready", lines[-1])
                self.assertEqual([x for x in lines if x.startswith("ESCALATE")], [])
                self.assertFalse(self.collected.exists())
        # the control: the same red gates with a closed network do escalate
        self.assertIn("ESCALATE: net runs again with strong: CI gate red 2 times", self.run_job(red + ci, "--tier", "fast")[1])

    def test_dry_run_needs_no_cluster(self) -> None:
        self.env |= {"FAKE_CHECK_RC": "1"}
        code, lines = self.run_job("", "--dry-run")
        self.assertEqual(code, 0, self.err)
        self.assertFalse(self.egress.exists())
        self.assertTrue(all("--dry-run=client" in c["args"] for c in self.calls("kubectl")))
        self.assertIn('            - { name: HTTPS_PROXY, value: "(from egress.sh check)" }', lines)

    def test_no_wait_says_what_to_compare(self) -> None:
        code, lines = self.run_job("", "--no-wait")
        self.assertEqual(code, 0, self.err)
        self.assertIn("must print a-1:0 :", "\n".join(lines))


# every program run.sh starts in its setup, written to $CALLS; node runs preflight.mjs as $PREFLIGHT says: one exit code per call
FAKE = """#!/bin/bash
name="${0##*/}"
if [ "$name" = node ]; then
  case "$1" in */preflight.mjs) ;; *) exec "$REAL_NODE" "$@" ;; esac
  n=$(grep -c '^preflight' "$CALLS" 2>/dev/null); echo "preflight $2 token=${CLAUDE_CODE_OAUTH_TOKEN-none}" >> "$CALLS"
  set -- $PREFLIGHT; shift "$n"
  if [ "${1:-0}" = 0 ]; then echo "egress: closed"; exit 0; fi
  echo "egress: 1.1.1.1:443 answers"; echo "egress: another line"; exit 1
fi
echo "$name $*" >> "$CALLS"
exit "${FAKE_RC:-0}"
"""


class PodNetworkTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        for name in ("bin", "task", "scripts"):
            (self.tmp / name).mkdir()
        for name in ("node", "update-ca-certificates", "npm", "corepack", "claude", "git"):
            (self.tmp / "bin" / name).write_text(FAKE)
            (self.tmp / "bin" / name).chmod(0o755)
        (self.tmp / "task/task.md").write_text("## Goal\nx\n")
        (self.tmp / "task/title.txt").write_text("T\n")
        self.calls = self.tmp / "calls"
        self.calls.write_text("")

    def bash(self, script: str, preflight: str, **env: str) -> tuple[list[str], list[str]]:
        """Runs the script; returns (the programs it started, its output lines)."""
        real = subprocess.run(["node", "-p", "process.execPath"], capture_output=True, text=True, check=True).stdout.strip()
        keep = {k: v for k, v in os.environ.items() if k not in ("GH_TOKEN", "MODE")}
        r = subprocess.run([BASH, "-c", script], capture_output=True, text=True, cwd=self.tmp, env={
            **keep, "PATH": f"{self.tmp}/bin{os.pathsep}{os.environ['PATH']}", "CALLS": str(self.calls), "REAL_NODE": real,
            "PREFLIGHT": preflight, "JOB_ID": "t", "TIER": "strong", "MODEL": "m", "MAX_TURNS": "5", "MAX_USD": "1", "CLAUDE_CODE_OAUTH_TOKEN": "fake", **env})
        self.rc, self.err = r.returncode, r.stderr
        return self.calls.read_text().splitlines(), r.stdout.splitlines()

    def setup_script(self) -> str:
        """run.sh with the two mounted folders moved; it stops at npm (FAKE_RC), long before the clone."""
        text = run_sh().replace("/task/", f"{self.tmp}/task/").replace("/scripts/", f"{self.tmp}/scripts/")
        self.assertLess(text.index("network || fail"), text.index("\nnpm install -g "))
        return text

    def test_an_open_network_stops_the_job_before_anything_else(self) -> None:
        calls, out = self.bash(self.setup_script(), "1")
        self.assertEqual(calls, ["preflight  token=none"])
        self.assertEqual(out[-1], "==> RESULT: FAILED reason=network: 1.1.1.1:443 answers;another line")
        self.assertEqual(self.rc, 1)

    def test_a_closed_network_goes_on_and_is_checked_again_on_exit(self) -> None:
        calls, out = self.bash(self.setup_script(), "0 0", FAKE_RC="1")
        self.assertEqual(calls, ["preflight  token=none", "update-ca-certificates ", "preflight --again token=none"])
        self.assertEqual(out[-1], "==> RESULT: FAILED reason=script exited early (see the last ==> step)")

    def test_a_network_that_opened_decides_the_result_on_exit(self) -> None:
        out = self.bash(self.setup_script(), "0 1", FAKE_RC="1")[1]
        self.assertRegex(out[-1], "^==> RESULT: FAILED reason=network: 1.1.1.1:443 answers")

    def test_a_success_becomes_a_failure_when_the_last_check_fails(self) -> None:
        text = run_sh().replace("/scripts/", f"{self.tmp}/scripts/")
        for preflight, want in (("1", "FAILED reason=network: 1.1.1.1:443 answers;another line"), ("0", "SUCCESS")):
            with self.subTest(preflight):
                self.calls.write_text("")
                out = self.bash("\n".join(["set -euo pipefail", between(text, "log() ", "# No GitHub write token in the pod (the host"),
                                           "NET_ON=1; RESULT=SUCCESS"]), preflight)[1]
                self.assertEqual(out[-1], f"==> RESULT: {want}", self.err)

    def test_every_agent_session_is_preceded_by_a_check(self) -> None:
        text = run_sh().replace("/scripts/", f"{self.tmp}/scripts/")
        head = ["set -euo pipefail", "MODEL=m; USE_N=0; USE_UNKNOWN=0", between(text, "log() ", "# >>> export"), USERS_STUB, "trap 'echo \"$RESULT\"' EXIT",
                between(text, "READ_ONLY_ROLES=", "# Files changed since a SHA"), "take_answer() { :; }"]
        run = f"run_agent code-writer {self.tmp}/answer prompt Read"
        (self.tmp / "answer").write_text("")
        calls, _ = self.bash("\n".join([*head, run, run]), "0 0")
        self.assertEqual([c.split()[0] for c in calls], ["preflight", "claude", "preflight", "claude"], self.err)
        self.assertEqual(calls[0], "preflight --again token=none")
        self.calls.write_text("")
        calls, out = self.bash("\n".join([*head, run, run]), "0 1")
        self.assertEqual([c.split()[0] for c in calls], ["preflight", "claude", "preflight"])
        self.assertRegex(out[-1], "^FAILED reason=network: ")


# egress.sh check only compares the cluster with the file, so a rule that is too wide in the file would pass it, and
# preflight.mjs cannot see every one (another pod of namespace egress). Both policies are written out here a second time,
# without their comments: whoever changes one has to change it here too.
POLICIES = {
    "agent-only-to-egress-proxy": """apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: agent-only-to-egress-proxy
  namespace: default
spec:
  podSelector:
    matchLabels: { app: claude-agent-job }
  policyTypes: [Ingress, Egress]
  egress:
    - to:
        - namespaceSelector: { matchLabels: { kubernetes.io/metadata.name: egress } }
          podSelector: { matchLabels: { app: egress-proxy } }
      ports: [{ protocol: TCP, port: 3128 }]""",
    "egress-proxy": """apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: egress-proxy
  namespace: egress
spec:
  podSelector:
    matchLabels: { app: egress-proxy }
  policyTypes: [Ingress, Egress]
  ingress:
    - from:
        - namespaceSelector: { matchLabels: { kubernetes.io/metadata.name: default } }
          podSelector: { matchLabels: { app: claude-agent-job } }
      ports: [{ protocol: TCP, port: 3128 }]
  egress:
    - to:
        - namespaceSelector: { matchLabels: { kubernetes.io/metadata.name: kube-system } }
          podSelector: { matchLabels: { k8s-app: kube-dns } }
      ports: [{ protocol: UDP, port: 53 }, { protocol: TCP, port: 53 }]
    - to:
        - ipBlock: { cidr: 0.0.0.0/0, except: [10.0.0.0/8, 100.64.0.0/10, 169.254.0.0/16, 172.16.0.0/12, 192.168.0.0/16] }
      ports: [{ protocol: TCP, port: 443 }]""",
}


class PolicyTest(unittest.TestCase):
    def test_the_manifest_holds_exactly_these_two_policies(self) -> None:
        text = (REPO / "k8s/egress/egress.yaml").read_text(encoding="utf-8")
        lines = [re.sub(r"(^|\s+)#.*$", "", line) for line in text.splitlines()]
        docs = "\n".join(line for line in lines if line.strip()).split("\n---\n")
        # no other object either: a third policy would add up with these
        self.assertEqual([re.search(r"(?m)^kind: (\S+)$", d)[1] for d in docs],
                         ["Namespace", "Deployment", "Service", "NetworkPolicy", "NetworkPolicy"])
        self.assertEqual(docs[3:], list(POLICIES.values()))


class WiringTest(unittest.TestCase):
    def test_ci_runs_the_node_tests(self) -> None:
        ci = (REPO / ".github/workflows/ci.yml").read_text()
        for test in sorted((REPO / "k8s/egress").glob("*.test.mjs")):
            self.assertRegex(ci, rf"(?m)^\s+run: node --test .*k8s/egress/{re.escape(test.name)}")


if __name__ == "__main__":
    unittest.main()
