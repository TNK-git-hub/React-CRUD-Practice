// Egress proxy of the agent pods (control G-12): HTTP CONNECT to the hosts of allowlist.txt, port 443, nothing else.
// It does not open TLS (the pod and the server, or the company gateway in between, do that), but it reads the server
// name of the first TLS message: it must be the host that was asked for, so that an allowed name cannot be used to
// reach another site behind the same address. Every refusal is one DENY line in the log and a 403 with the reason.
import { createHash } from "node:crypto";
import dns from "node:dns/promises";
import fs from "node:fs";
import http from "node:http";
import net from "node:net";
import { pathToFileURL } from "node:url";

const HELLO_MAX = 64 * 1024, HELLO_MS = 15_000, CONNECT_MS = 15_000, IDLE_MS = 30 * 60_000;

export const parseList = (text) => {
  const hosts = new Set();
  text.split("\n").forEach((line, i) => {
    if (!line.trim() || line.trim().startsWith("#")) return;
    const m = /^([a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+)\s+#\s*\S.*$/.exec(line.trim());
    if (!m || net.isIP(m[1])) throw new Error(`allowlist line ${i + 1}: want "<host>  # <reason>", exact lower-case host name`);
    if (hosts.has(m[1])) throw new Error(`allowlist line ${i + 1}: ${m[1]} is listed twice`);
    hosts.add(m[1]);
  });
  if (!hosts.size) throw new Error("allowlist is empty");
  return hosts;
};

const local = new net.BlockList();
for (const [a, n] of [["0.0.0.0", 8], ["10.0.0.0", 8], ["100.64.0.0", 10], ["127.0.0.0", 8], ["169.254.0.0", 16], ["172.16.0.0", 12],
  ["192.168.0.0", 16], ["198.18.0.0", 15], ["224.0.0.0", 3]]) local.addSubnet(a, n, "ipv4");
// only 2000::/3 is public IPv6; everything else (loopback, link-local, unique local, IPv4-mapped) is refused
export const isPublic = (ip) => (net.isIP(ip) === 4 ? !local.check(ip, "ipv4") : /^[23]/.test(ip));

// The server name of a TLS ClientHello. undefined: more bytes needed; null: not a ClientHello, or it has no name.
// ECH (extension 0xfe0d) hides the real name behind the one we can read: such a hello gets the name ENCRYPTED, never allowed.
const ENCRYPTED = "encrypted-client-hello";
export const serverName = (b) => {
  if (b.length < 1) return undefined;
  if (b[0] !== 0x16) return null;
  if (b.length < 5) return undefined;
  const end = 5 + b.readUInt16BE(3);
  if (b.length < end) return undefined;
  try {
    const r = b.subarray(5, end);
    if (r[0] !== 1 || 4 + r.readUIntBE(1, 3) > r.length) return null; // a hello split over records: no client we use does it
    let p = 4 + 2 + 32;
    p += 1 + r[p]; // session id
    p += 2 + r.readUInt16BE(p); // cipher suites
    p += 1 + r[p]; // compression
    const stop = p + 2 + r.readUInt16BE(p);
    let name = null;
    for (p += 2; p + 4 <= stop;) {
      const type = r.readUInt16BE(p), len = r.readUInt16BE(p + 2);
      if (type === 0xfe0d) return ENCRYPTED;
      if (type === 0 && r[p + 6] === 0) name = r.toString("latin1", p + 9, p + 9 + r.readUInt16BE(p + 7)).toLowerCase();
      p += 4 + len;
    }
    return name;
  } catch { /* cut short: not a valid hello */ }
  return null;
};

const clean = (s) => String(s).replace(/[^A-Za-z0-9.:_[\]-]/g, "?").slice(0, 200); // for the log and the status line

export const createProxy = ({ listText, log = console.log, lookup = (h) => dns.lookup(h, { all: true }), port = 443, publicOnly = isPublic }) => {
  const hosts = parseList(listText);
  const sha = createHash("sha256").update(listText).digest("hex");
  const from = (s) => (s.remoteAddress || "?").replace(/^::ffff:/, "");
  const server = http.createServer((req, res) => {
    if (req.method === "GET" && req.url === "/healthz") return res.end(`ok allowlist=${sha}\n`);
    log(`DENY ${clean(req.headers.host || req.url)} from=${from(req.socket)} reason=plain-http`);
    res.writeHead(403, "egress-proxy: only HTTPS (CONNECT) is allowed", { connection: "close" }).end("egress-proxy: only HTTPS (CONNECT) is allowed\n");
  });
  server.on("connect", async (req, client, head) => {
    const who = from(client), started = Date.now();
    let up, done = false;
    client.on("error", () => {});
    const deny = (target, reason, code = 403) => {
      if (done) return;
      done = true;
      log(`DENY ${clean(target)} from=${who} reason=${reason}`);
      const msg = `egress-proxy: ${clean(target)} refused (${reason}); list: k8s/egress/allowlist.txt`;
      client.end(`HTTP/1.1 ${code} ${msg}\r\nConnection: close\r\nContent-Length: ${msg.length + 1}\r\n\r\n${msg}\n`);
    };
    const m = /^([A-Za-z0-9.-]+?)\.?:(\d{1,5})$/.exec(req.url);
    if (!m) return deny(req.url, "bad-target");
    const host = m[1].toLowerCase(), target = `${host}:${m[2]}`;
    if (!hosts.has(host)) return deny(target, "not-in-allowlist");
    if (m[2] !== "443") return deny(target, "port-not-443");
    let ip;
    try {
      const all = await lookup(host);
      ip = (all.find((a) => a.family === 4 && publicOnly(a.address)) || all.find((a) => publicOnly(a.address)))?.address;
    } catch (e) { return deny(target, `dns-${clean(e.code)}`, 502); }
    if (!ip) return deny(target, "resolves-to-a-private-address");
    if (client.destroyed) return;
    up = net.connect({ host: ip, port });
    up.setTimeout(CONNECT_MS, () => { up.destroy(); deny(target, "upstream-timeout", 504); });
    up.on("error", (e) => { deny(target, `upstream-${clean(e.code)}`, 502); client.destroy(); });
    client.on("close", () => up.destroy());
    up.on("connect", () => {
      client.write("HTTP/1.1 200 Connection established\r\n\r\n");
      let hello = head;
      const cut = (reason) => { // the tunnel is open: no 403 is possible any more, the client sees a closed connection
        done = true;
        log(`DENY ${target} from=${who} reason=${reason}`);
        client.destroy();
        up.destroy();
      };
      const slow = setTimeout(() => cut("no-tls-hello"), HELLO_MS);
      client.on("close", () => clearTimeout(slow));
      const read = (chunk) => {
        hello = Buffer.concat([hello, chunk]);
        const name = serverName(hello);
        if (name === undefined && hello.length < HELLO_MAX) return;
        client.off("data", read);
        clearTimeout(slow);
        if (name !== host) return cut(name ? `tls-name-is-${clean(name)}` : "not-tls");
        done = true;
        log(`ALLOW ${target} from=${who} ip=${ip}`);
        up.setTimeout(IDLE_MS, () => up.destroy());
        up.write(hello);
        client.pipe(up);
        up.pipe(client);
        up.on("close", () => { client.destroy(); log(`CLOSE ${target} from=${who} sent=${up.bytesWritten} received=${up.bytesRead} ms=${Date.now() - started}`); });
      };
      client.on("data", read);
      read(Buffer.alloc(0));
    });
  });
  return { server, hosts, sha };
};

if (process.argv[1] && import.meta.url === pathToFileURL(fs.realpathSync(process.argv[1])).href) {
  const { server, hosts, sha } = createProxy({ listText: fs.readFileSync(process.argv[2] || "/etc/egress/allowlist.txt", "utf8") });
  server.listen(3128, () => console.log(`START port=3128 allowlist=${sha} hosts=${[...hosts].join(",")}`));
  process.on("SIGTERM", () => process.exit(0));
}
