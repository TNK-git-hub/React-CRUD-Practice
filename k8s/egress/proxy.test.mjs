// node --test k8s/egress/proxy.test.mjs   (local sockets only, needs openssl)
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import http from "node:http";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import tls from "node:tls";
import { createProxy, isPublic, parseList, serverName } from "./proxy.mjs";

const dir = fs.mkdtempSync(path.join(os.tmpdir(), "egress-"));
execFileSync("openssl", ["req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=ok.example", "-addext",
  "subjectAltName=DNS:ok.example,DNS:other.example", "-keyout", `${dir}/k.pem`, "-out", `${dir}/c.pem`], { stdio: "ignore" });
const cert = fs.readFileSync(`${dir}/c.pem`), key = fs.readFileSync(`${dir}/k.pem`);
fs.rmSync(dir, { recursive: true });
const LIST = "ok.example  # t\nprivate.example  # t\ngone.example  # t\n";
const listen = (s) => new Promise((r) => { s.listen(0, "127.0.0.1", () => r(s.address().port)); });
const setup = async (t) => {
  const got = [], log = [];
  const site = tls.createServer({ cert, key }, (s) => { s.on("error", () => {}); s.on("data", (d) => { got.push(String(d)); s.end("hello from the site"); }); });
  site.on("tlsClientError", () => {});
  const port = await listen(site);
  const lookup = async (h) => {
    if (h === "gone.example") throw Object.assign(new Error("x"), { code: "ENOTFOUND" });
    return [{ family: 4, address: h === "private.example" ? "10.0.0.7" : "127.0.0.1" }];
  };
  const { server } = createProxy({ listText: LIST, log: (l) => log.push(l), lookup, port, publicOnly: (ip) => ip.startsWith("127.") });
  const proxy = await listen(server);
  t.after(() => { site.close(); server.close(); server.closeAllConnections(); });
  const connect = (target) => new Promise((done, no) => {
    const r = http.request({ host: "127.0.0.1", port: proxy, method: "CONNECT", path: target });
    r.on("connect", (res, socket) => { socket.on("error", () => {}); done({ status: res.statusCode, message: res.statusMessage, socket }); }).on("error", no).end();
  });
  return { got, log, proxy, connect };
};
const over = (socket, name) => new Promise((done) => {
  const s = tls.connect({ socket, servername: name, ca: cert }, () => s.write("GET /secret"));
  let text = "";
  s.on("data", (d) => { text += d; }).on("close", () => done(text)).on("error", () => done(text));
});

test("a host of the list: the bytes pass, and the log says so", async (t) => {
  const { connect, got, log } = await setup(t);
  const { status, socket } = await connect("ok.example:443");
  assert.equal(status, 200);
  assert.equal(await over(socket, "ok.example"), "hello from the site");
  assert.deepEqual(got, ["GET /secret"]);
  assert.match(log[0], /^ALLOW ok\.example:443 from=127\.0\.0\.1 ip=127\.0\.0\.1$/);
});
for (const [target, reason] of [["evil.example:443", "not-in-allowlist"], ["1.1.1.1:443", "not-in-allowlist"], ["[::1]:443", "bad-target"],
  ["ok.example:22", "port-not-443"], ["sub.ok.example:443", "not-in-allowlist"], ["ok.example.evil.example:443", "not-in-allowlist"],
  ["private.example:443", "resolves-to-a-private-address"], ["gone.example:443", "dns-ENOTFOUND"], ["nonsense", "bad-target"]]) {
  test(`refused with a reason: ${target}`, async (t) => {
    const { connect, got, log } = await setup(t);
    const { status, message } = await connect(target);
    assert.equal(status, reason.startsWith("dns") ? 502 : 403);
    assert.ok(message.includes(reason), message);
    assert.equal(log.length, 1);
    assert.ok(log[0].startsWith("DENY ") && log[0].endsWith(`reason=${reason}`), log[0]);
    assert.deepEqual(got, []);
  });
}
test("upper case and a final dot are the same host", async (t) => {
  const { connect } = await setup(t);
  for (const target of ["OK.Example:443", "ok.example.:443"]) {
    const { status, socket } = await connect(target);
    assert.equal(status, 200);
    socket.destroy();
  }
});
test("another TLS name behind an allowed host is cut, and nothing reaches the site", async (t) => {
  // private.example is in the list too: an allowed name is not enough, it must be the one that was asked for
  for (const name of ["other.example", "private.example"]) {
    const { connect, got, log } = await setup(t);
    const { socket } = await connect("ok.example:443");
    assert.equal(await over(socket, name), "");
    assert.deepEqual(got, []);
    assert.equal(log.length, 1);
    assert.ok(log[0].startsWith("DENY ok.example:443 ") && log[0].endsWith(`reason=tls-name-is-${name}`), log[0]);
  }
});
test("private addresses are refused unless the caller says otherwise", async (t) => {
  // the other tests pass their own publicOnly to reach a local site; the real proxy runs with the default
  const log = [];
  let reached = 0;
  const site = net.createServer((s) => { reached++; s.destroy(); });
  const { server } = createProxy({ listText: LIST, log: (l) => log.push(l), lookup: async () => [{ family: 4, address: "127.0.0.1" }], port: await listen(site) });
  const proxy = await listen(server);
  t.after(() => { site.close(); server.close(); server.closeAllConnections(); });
  const status = await new Promise((done, no) => {
    http.request({ host: "127.0.0.1", port: proxy, method: "CONNECT", path: "ok.example:443" })
      .on("connect", (res, socket) => { socket.destroy(); done(res.statusCode); }).on("error", no).end();
  });
  assert.equal(status, 403);
  assert.match(log[0], /^DENY ok\.example:443 .*reason=resolves-to-a-private-address$/);
  assert.equal(reached, 0);
});
test("no TLS at all is cut", async (t) => {
  const { connect, got, log } = await setup(t);
  const { socket } = await connect("ok.example:443");
  const closed = new Promise((r) => { socket.on("close", r); });
  socket.resume();
  socket.write("SSH-2.0-x\r\n");
  await closed;
  assert.deepEqual(got, []);
  assert.match(log[0], /reason=not-tls$/);
});
test("a plain http request is refused, /healthz answers with the hash of the list", async (t) => {
  const { proxy, log } = await setup(t);
  const get = (p) => new Promise((done) => {
    http.get({ host: "127.0.0.1", port: proxy, path: p }, (r) => { let x = ""; r.on("data", (d) => { x += d; }).on("end", () => done([r.statusCode, x])); });
  });
  assert.equal((await get("http://ok.example/"))[0], 403);
  assert.match(log[0], /reason=plain-http$/);
  assert.match((await get("/healthz"))[1], /^ok allowlist=[0-9a-f]{64}$/m);
});
test("a target cannot forge a log line", async (t) => {
  const { proxy, log, connect } = await setup(t);
  // what Node's own parser does not refuse (400, no log line) is cleaned
  for (const target of ["evil%0aALLOW:443", "a/ALLOW:443", "evil\u00ffx:443", "evil\nALLOW:443", "x reason=ok:443"]) {
    await new Promise((done) => {
      const s = net.connect(proxy, "127.0.0.1", () => s.write(`CONNECT ${target} HTTP/1.1\r\nHost: x\r\n\r\n`));
      s.on("data", () => {}).on("error", done).on("close", done);
    });
  }
  for (const l of log) assert.match(l, /^DENY [A-Za-z0-9.:?_[\]-]+ from=\S+ reason=\S+$/);
  log.length = 0;
  const { status } = await connect("evil.example:443");
  assert.equal(status, 403);
  assert.equal(log.length, 1);
});
test("a hello that arrives in pieces is read; one without a name is refused", () => {
  const name = Buffer.from("ok.example");
  const sni = Buffer.concat([Buffer.from([0, 0, 0, name.length + 5, 0, name.length + 3, 0, 0, name.length]), name]);
  const make = (ext) => {
    const body = Buffer.concat([Buffer.from([3, 3]), Buffer.alloc(32), Buffer.from([0, 0, 2, 0x13, 1, 1, 0, 0, ext.length]), ext]);
    return Buffer.concat([Buffer.from([0x16, 3, 1, 0, body.length + 4, 1, 0, 0, body.length]), body]);
  };
  const hello = make(Buffer.concat([Buffer.from([0, 23, 0, 0]), sni])); // another extension first
  for (let i = 0; i < hello.length; i++) assert.equal(serverName(hello.subarray(0, i)), undefined);
  assert.equal(serverName(hello), "ok.example");
  assert.equal(serverName(make(Buffer.from([0, 23, 0, 0]))), null);
  const ech = Buffer.from([0xfe, 0x0d, 0, 1, 0]); // the real name is hidden: refused wherever the extension stands
  for (const ext of [[ech, sni], [sni, ech]]) assert.equal(serverName(make(Buffer.concat(ext))), "encrypted-client-hello");
});
test("the list: exact names with a reason only", () => {
  assert.deepEqual([...parseList("# c\n\na.example # why\n")], ["a.example"]);
  for (const bad of ["", "a.example", "a.example #", "*.example # x", "1.1.1.1 # x", "A.example # x", "https://a.example # x", "a.example:22 # x",
    "localhost # x", "a.example # x\na.example # y"]) assert.throws(() => parseList(bad), /allowlist/, bad);
});
test("private addresses", () => {
  for (const ip of ["10.96.0.1", "172.18.0.2", "192.168.1.1", "127.0.0.1", "169.254.169.254", "100.64.0.1", "0.0.0.0", "224.0.0.1", "::1", "fe80::1", "fd00::1",
    "::ffff:10.0.0.1"]) assert.equal(isPublic(ip), false, ip);
  for (const ip of ["1.1.1.1", "140.82.112.3", "172.32.0.1", "2606:4700::1"]) assert.equal(isPublic(ip), true, ip);
});
test("the real list is valid", () => assert.equal(parseList(fs.readFileSync(new URL("./allowlist.txt", import.meta.url), "utf8")).size, 3));
