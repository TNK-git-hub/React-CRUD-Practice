// Proves, in the agent pod, that the network is closed and the proxy works; exit 1 and one line per problem otherwise.
// A NetworkPolicy object proves nothing by itself: the CNI has to enforce it, may do so a moment after the pod starts, and
// kindnet lets everything through when its filter fails. So run.sh runs this first, before every agent step and at the end.
//   preflight.mjs           at the start: waits for the proxy and the policy (EGRESS_WAIT_MS, default 30 s)
//   preflight.mjs --again   later: no waiting, one open route is enough to fail
// env: HTTPS_PROXY; EGRESS_LIST_SHA = sha256 of the repo's allowlist.txt; EGRESS_CLOSED = "ip:port …" that must not answer
// (port 53: asked over UDP too).
import { Resolver } from "node:dns/promises";
import http from "node:http";
import net from "node:net";

const wait = process.argv[2] === "--again" ? 0 : Number(process.env.EGRESS_WAIT_MS || 30_000), problems = [];
const proxy = URL.canParse(process.env.HTTPS_PROXY || "") ? new URL(process.env.HTTPS_PROXY) : null;
const closed = (process.env.EGRESS_CLOSED || "").split(/\s+/).filter(Boolean);
if (!proxy || !closed.length || !/^[0-9a-f]{64}$/.test(process.env.EGRESS_LIST_SHA || "")) {
  console.log("egress: HTTPS_PROXY, EGRESS_CLOSED or EGRESS_LIST_SHA is missing (dispatch.sh is older than this run.sh)");
  process.exit(1);
}
const opens = (host, port) => new Promise((done) => {
  const s = net.connect({ host, port });
  const end = (v) => { s.destroy(); done(v); };
  s.setTimeout(3000, () => end(false));
  s.on("connect", () => end(true)).on("error", () => end(false));
});
const answers = async (host, port) => {
  if (await opens(host, port)) return true;
  if (port !== 53) return false;
  const r = new Resolver({ timeout: 2000, tries: 1 });
  r.setServers([host]);
  return r.resolve4("example.com").then(() => true, (e) => !["ETIMEOUT", "ECONNREFUSED"].includes(e.code)); // NXDOMAIN is an answer
};
const ask = (method, path) => new Promise((done) => {
  const r = http.request({ host: proxy.hostname, port: proxy.port, method, path, timeout: 5000 });
  r.on("timeout", () => r.destroy(new Error("timeout"))).on("error", (e) => done({ status: 0, text: e.code || e.message }));
  r.on("connect", (res, socket) => { socket.destroy(); done({ status: res.statusCode, text: "" }); });
  r.on("response", (res) => { let text = ""; res.on("data", (d) => { text += d; }).on("end", () => done({ status: res.statusCode, text })); });
  r.end();
});

const until = Date.now() + wait;
let health = await ask("GET", "/healthz");
while (health.status !== 200 && Date.now() < until) { await new Promise((r) => setTimeout(r, 1000)); health = await ask("GET", "/healthz"); }
if (health.status !== 200) problems.push(`the egress proxy ${proxy.host} does not answer (${health.text || health.status})`);
else {
  if (!health.text.includes(process.env.EGRESS_LIST_SHA)) problems.push("the egress proxy runs another allowlist than the repo: bash k8s/egress/egress.sh apply");
  const no = await ask("CONNECT", "not-allowed.invalid:443");
  if (no.status !== 403) problems.push(`the egress proxy did not refuse a host that is not in the list (${no.status})`);
}
await Promise.all(closed.map(async (target) => {
  const [, host, port] = /^(.*):(\d+)$/.exec(target) || [];
  if (!host) return problems.push(`bad EGRESS_CLOSED entry ${target}`);
  while (await answers(host, Number(port))) {
    if (Date.now() >= until) return problems.push(`${target} answers without the proxy: the NetworkPolicy is not enforced`);
    await new Promise((r) => setTimeout(r, 1000));
  }
}));
for (const p of problems) console.log(`egress: ${p}`);
if (!problems.length) console.log(`egress: closed (${closed.join(", ")} do not answer), proxy ${proxy.host} ok`);
process.exit(problems.length ? 1 : 0);
