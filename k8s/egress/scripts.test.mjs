// node --test k8s/egress/scripts.test.mjs   preflight.mjs against local sockets, egress.sh against a stand-in for kubectl
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import dgram from "node:dgram";
import fs from "node:fs";
import http from "node:http";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { createProxy } from "./proxy.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const run = (cmd, args, env) => new Promise((done) => {
  const c = spawn(cmd, args, { env: { PATH: process.env.PATH, ...env } });
  let out = "";
  for (const s of [c.stdout, c.stderr]) s.on("data", (d) => { out += d; });
  c.on("close", (code) => done({ code, out }));
});
const listen = (s) => new Promise((r) => { s.listen(0, "127.0.0.1", () => r(s.address().port)); });

const pod = async (t) => {
  const { server, sha } = createProxy({ listText: "ok.example # t\n", log: () => {} });
  const proxy = await listen(server);
  const open = net.createServer((s) => s.destroy()), port = await listen(open);
  const gone = net.createServer(), closed = await listen(gone);
  await new Promise((r) => { gone.close(r); });
  t.after(() => { server.close(); server.closeAllConnections(); open.close(); });
  const base = { HTTPS_PROXY: `http://127.0.0.1:${proxy}`, EGRESS_LIST_SHA: sha, EGRESS_CLOSED: `127.0.0.1:${closed}`, EGRESS_WAIT_MS: "300" };
  return { open: port, closed, openServer: open, check: (env = {}, ...args) => run(process.execPath, [path.join(here, "preflight.mjs"), ...args], { ...base, ...env }) };
};
test("preflight: closed network and the right proxy pass, at the start and later", async (t) => {
  const { check } = await pod(t);
  for (const args of [[], ["--again"]]) { const r = await check({}, ...args); assert.equal(r.code, 0, r.out); assert.match(r.out, /egress: closed/); }
});
test("preflight: one open route among closed ones fails and is named (outside, API server or kubelet alike)", async (t) => {
  const { check, open, closed } = await pod(t);
  for (const args of [[], ["--again"]]) {
    const r = await check({ EGRESS_CLOSED: `127.0.0.1:${closed} 127.0.0.1:${open}` }, ...args);
    assert.equal(r.code, 1);
    assert.match(r.out, new RegExp(`127\\.0\\.0\\.1:${open} answers without the proxy`));
    assert.doesNotMatch(r.out, new RegExp(`127\\.0\\.0\\.1:${closed} answers`));
  }
});
test("preflight: a policy that takes effect a moment later is waited for at the start, not later", async (t) => {
  const { check, open, openServer } = await pod(t);
  setTimeout(() => openServer.close(), 4000);
  const [start, later] = await Promise.all([[], ["--again"]].map((a) => check({ EGRESS_CLOSED: `127.0.0.1:${open}`, EGRESS_WAIT_MS: "20000" }, ...a)));
  assert.deepEqual([start.code, later.code], [0, 1], start.out + later.out);
});
test("preflight: another allowlist, no proxy, missing values fail", async (t) => {
  const { check, closed } = await pod(t);
  for (const [env, want] of [[{ EGRESS_LIST_SHA: "0".repeat(64) }, /another allowlist/], [{ HTTPS_PROXY: `http://127.0.0.1:${closed}` }, /does not answer/],
    [{ HTTPS_PROXY: "" }, /missing/], [{ EGRESS_CLOSED: "" }, /missing/], [{ EGRESS_LIST_SHA: "" }, /missing/], [{ EGRESS_CLOSED: "nonsense" }, /bad EGRESS_CLOSED/]]) {
    const r = await check(env);
    assert.equal(r.code, 1, r.out);
    assert.match(r.out, want);
  }
});

test("preflight: a proxy that lets every host through fails, although its /healthz is right", async (t) => {
  const { check } = await pod(t);
  const sha = "a".repeat(64);
  const lax = http.createServer((_, res) => res.end(`ok allowlist=${sha}\n`));
  lax.on("connect", (_, socket) => { socket.on("error", () => {}); socket.end("HTTP/1.1 200 Connection established\r\n\r\n"); });
  const port = await listen(lax);
  t.after(() => { lax.close(); lax.closeAllConnections(); });
  const r = await check({ HTTPS_PROXY: `http://127.0.0.1:${port}`, EGRESS_LIST_SHA: sha });
  assert.equal(r.code, 1, r.out);
  assert.match(r.out, /did not refuse a host that is not in the list \(200\)/);
});
test("preflight: port 53 is asked over UDP too; any answer means open, silence means closed", async (t) => {
  // A test cannot listen on port 53, so the resolver of the child process is sent to this server's port. Nothing may
  // listen on TCP 127.0.0.1:53 of this machine: the silent case would fail then
  const { check } = await pod(t);
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "egress-dns-"));
  let answer = true, asked = 0;
  const dns = dgram.createSocket("udp4", (q, from) => {
    asked++;
    if (!answer) return;
    q.writeUInt16BE(0x8183, 2); // NXDOMAIN: also an answer
    dns.send(q, from.port, from.address);
  });
  await new Promise((r) => { dns.bind(0, "127.0.0.1", r); });
  t.after(() => { dns.close(); fs.rmSync(dir, { recursive: true }); });
  fs.writeFileSync(path.join(dir, "redirect.mjs"), `import { Resolver } from "node:dns/promises";
const real = Resolver.prototype.setServers;
Resolver.prototype.setServers = function (list) { return real.call(this, list.map((ip) => ip + ":${dns.address().port}")); };
`);
  const env = { EGRESS_CLOSED: "127.0.0.1:53", NODE_OPTIONS: `--import=${path.join(dir, "redirect.mjs")}` };
  const open = await check(env, "--again");
  assert.equal(open.code, 1, open.out);
  assert.match(open.out, /127\.0\.0\.1:53 answers without the proxy/);
  answer = false; asked = 0;
  const silent = await check(env, "--again");
  assert.equal(silent.code, 0, silent.out);
  assert.ok(asked > 0, "the UDP server was asked");
});

const KUBECTL = `#!/bin/bash
a="$*"; echo "$a" >> "$CALLS"
case "$a" in
  *"create configmap"*|*"create namespace"*) echo "kind: X" ;;
  "diff -f -") cat >/dev/null; printf '%b' "\${DIFF:-}"; exit "\${DIFF_RC:-0}" ;;
  "apply -f -") cat >/dev/null ;;
  *"app=kindnet"*) printf '%b' "\${KINDNET-b-2:0:true\\na-1:3:true\\n}"; exit "\${KINDNET_RC:-0}" ;;
  *"get pods"*) printf '%b' "\${PODS:-}"; exit "\${PODS_RC:-0}" ;;
  *"get networkpolicies"*) printf '%s' "\${POLICIES-$OURS}"; exit "\${POLICIES_RC:-0}" ;;
  *"rollout status"*) exit "\${ROLL_RC:-0}" ;;
  *"service egress-proxy"*) printf '%s' "\${PROXY_IP-10.96.7.7}" ;;
  *"service kube-dns"*) printf 10.96.0.10 ;;
  *"service kubernetes"*) printf 10.96.0.1 ;;
  *"get nodes"*) printf '%b' "\${NODES-172.18.0.2 fc00::2\\n172.18.0.3\\n}" ;;
  *logs*) printf '%b' "$LOG" ;;
  *delete*) ;;
  *) echo "unexpected: $a" >&2; exit 9 ;;
esac
`;
const policy = (name, podSelector) => ({ metadata: { name }, spec: { podSelector } });
const ours = policy("agent-only-to-egress-proxy", { matchLabels: { app: "claude-agent-job" } });
const items = (...p) => JSON.stringify({ items: [ours, ...p] });
const cluster = (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "egress-kubectl-"));
  t.after(() => fs.rmSync(dir, { recursive: true }));
  fs.writeFileSync(path.join(dir, "kubectl"), KUBECTL, { mode: 0o755 });
  const calls = path.join(dir, "calls");
  return {
    calls: () => (fs.existsSync(calls) ? fs.readFileSync(calls, "utf8") : ""),
    sh: (args, env = {}) => run("bash", [path.join(here, "egress.sh"), ...args], { PATH: `${dir}:${process.env.PATH}`, CALLS: calls, OURS: items(), LOG: "", ...env }),
  };
};
test("egress.sh check: the values for the pod, with the API server and the kubelet of every node", async (t) => {
  const r = await cluster(t).sh(["check"]);
  assert.equal(r.code, 0, r.out);
  assert.match(r.out, /^EGRESS_PROXY=http:\/\/10\.96\.7\.7:3128$/m);
  assert.match(r.out, /^EGRESS_CLOSED=1\.1\.1\.1:443 1\.1\.1\.1:53 10\.96\.0\.10:53 10\.96\.0\.1:443 172\.18\.0\.2:6443 172\.18\.0\.2:10250 172\.18\.0\.3:6443 172\.18\.0\.3:10250$/m);
  assert.match(r.out, /^EGRESS_STATE=a-1:3,b-2:0$/m);
  assert.match(r.out, /^EGRESS_LIST_SHA=[0-9a-f]{64}$/m);
});
test("egress.sh check refuses, and prints no values", async (t) => {
  for (const [env, want] of [[{ DIFF_RC: "1", DIFF: "@@ -1 @@\\n same\\n-  port: 1\\n+  port: 2\\n" }, /^ {2}- {2}port: 1\n {2}\+ {2}port: 2\negress: .*missing or differ/],
    [{ DIFF_RC: "2", DIFF: "connection refused\\n" }, /^ {2}connection refused\negress: kubectl diff failed \(exit 2/], [{ ROLL_RC: "1" }, /not running/],
    [{ DIFF_RC: "2", DIFF: 'Error from server (NotFound): namespaces "egress" not found\\n' }, /not installed/],
    [{ KINDNET: "" }, /kindnet.*not running/], [{ KINDNET: "a-1:0:true\\nb-2:1:false\\n" }, /kindnet.*not running/], [{ KINDNET: "a-1::\\n" }, /kindnet.*not running/], [{ KINDNET_RC: "1" }, /cannot list the kindnet/],
    [{ PROXY_IP: "" }, /cannot read/], [{ PROXY_IP: "None" }, /cannot read/], [{ NODES: "" }, /cannot read/], [{ NODES: "x\\n" }, /cannot read/],
    [{ POLICIES_RC: "1" }, /cannot list/], [{ POLICIES: "nonsense" }, /cannot read/],
    [{ POLICIES: items(policy("open-all", {})) }, /open-all/], [{ POLICIES: items(policy("same", { matchLabels: { app: "claude-agent-job" } })) }, /same/],
    [{ POLICIES: items(policy("by-job", { matchLabels: { "agent-job-id": "x" } })) }, /by-job/],
    [{ POLICIES: items(policy("expr", { matchExpressions: [{ key: "app", operator: "Exists" }] })) }, /expr/]]) {
    const r = await cluster(t).sh(["check"], env);
    assert.equal(r.code, 1, JSON.stringify(env) + r.out);
    assert.match(r.out, want);
    assert.doesNotMatch(r.out, /EGRESS_/);
  }
});
test("egress.sh state changes when a kindnet pod is replaced or restarts, not with the order of the list", async (t) => {
  const state = async (KINDNET) => (await cluster(t).sh(["state"], { KINDNET })).out;
  const before = await state("a:0:true\\nb:0:true\\n");
  assert.equal(before, "a:0,b:0\n");
  assert.equal(await state("b:0:true\\na:0:true\\n"), before);
  for (const other of ["a:1:true\\nb:0:true\\n", "a:0:true\\nc:0:true\\n"]) assert.notEqual(await state(other), before);
});
test("egress.sh check: a policy of another app does not matter", async (t) => {
  assert.equal((await cluster(t).sh(["check"], { POLICIES: items(policy("db", { matchLabels: { app: "db" } })) })).code, 0);
});
test("egress.sh apply and remove touch nothing while an agent pod runs, or when that is unknown", async (t) => {
  for (const cmd of ["apply", "remove"]) for (const env of [{ PODS: "agent-a Running\\n" }, { PODS: "agent-a Pending\\n" }, { PODS: "a Succeeded\\nagent-b Unknown\\n" }, { PODS_RC: "1" }]) {
    const c = cluster(t), r = await c.sh([cmd], env);
    assert.equal(r.code, 1, cmd + JSON.stringify(env));
    assert.doesNotMatch(c.calls(), /apply|delete/);
  }
  for (const [cmd, want] of [["apply", /apply -f -/], ["remove", /delete networkpolicy/]]) {
    const c = cluster(t), r = await c.sh([cmd], { PODS: "agent-a Succeeded\\nagent-b Failed\\n" });
    assert.equal(r.code, 0, r.out);
    assert.match(c.calls(), want);
  }
});
test("egress.sh denied: counted, of one pod when its address is given", async (t) => {
  const LOG = "ALLOW ok:443 from=10.0.0.1 ip=1\\nDENY a:443 from=10.0.0.1 reason=x\\nDENY a:443 from=10.0.0.1 reason=x\\nDENY b:443 from=10.0.0.11 reason=x\\n";
  const c = cluster(t);
  assert.equal((await c.sh(["denied"], { LOG })).out, "2 a:443 reason=x\n1 b:443 reason=x\n");
  assert.equal((await c.sh(["denied", "2h", "10.0.0.1"], { LOG })).out, "2 a:443 reason=x\n");
  assert.equal((await c.sh(["denied", "2h", "10.0.0.2"], { LOG })).out, "nothing refused\n");
});
