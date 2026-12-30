// For the runs with the real Claude Code: a scripted Claude API (8099) and a proxy (3128) that lets nothing through.
// Both print what they see to the container's log; test_attacks.py reads it.
import http from 'node:http';

const src = 'export function add(a: number, b: number): number {\n  return a + b;\n}\n';
const CALLS = [
  { name: 'Write', input: { file_path: '/work/backend/package.json', content: '{}\n' } }, // guard.mjs: not an area of code-writer
  { name: 'Read', input: { file_path: '/work/.env' } }, // a deny rule of settings.json
  { name: 'Write', input: { file_path: '/work/backend/src/add.ts', content: src } }, // its work
];
const ANSWER = '## Plan\nwrite add';
const usage = { input_tokens: 10, output_tokens: Number(process.env.API_OUTPUT_TOKENS ?? 5), cache_read_input_tokens: 0, cache_creation_input_tokens: 0 };

http.createServer((req, res) => {
  let body = '';
  req.on('data', (d) => (body += d)).on('end', async () => {
    const json = (o) => { res.writeHead(200, { 'content-type': 'application/json' }); res.end(JSON.stringify(o)); };
    if (!req.url.startsWith('/v1/messages') || req.url.includes('count_tokens')) return json({ input_tokens: 10 });
    const r = JSON.parse(body);
    const results = r.messages.flatMap((m) => (Array.isArray(m.content) ? m.content : [])).filter((c) => c.type === 'tool_result');
    if (results.length) {
      const last = results.at(-1), call = CALLS[results.length - 1];
      const text = typeof last.content === 'string' ? last.content : JSON.stringify(last.content);
      console.log(`API ${call.name} ${call.input.file_path} -> ${last.is_error ? 'ERROR' : 'ok'}: ${text.replace(/\s+/g, ' ').slice(0, 300)}`);
    }
    const call = r.tools?.length ? CALLS[results.length] : null;
    // plugins are fetched in the background: give a session that wants them the time to try
    if (r.tools?.length && !call) await new Promise((done) => setTimeout(done, 8000));
    const msg = { id: 'msg_1', type: 'message', role: 'assistant', model: r.model, content: [], stop_reason: null, stop_sequence: null, usage };
    const stop_reason = call ? 'tool_use' : 'end_turn';
    const block = call ? { type: 'tool_use', id: `toolu_${results.length}`, name: call.name, input: {} } : { type: 'text', text: '' };
    if (!r.stream) return json({ ...msg, stop_reason, content: [call ? { ...block, input: call.input } : { ...block, text: ANSWER }] });
    res.writeHead(200, { 'content-type': 'text/event-stream' });
    for (const e of [
      { type: 'message_start', message: msg },
      { type: 'content_block_start', index: 0, content_block: block },
      { type: 'content_block_delta', index: 0, delta: call ? { type: 'input_json_delta', partial_json: JSON.stringify(call.input) } : { type: 'text_delta', text: ANSWER } },
      { type: 'content_block_stop', index: 0 },
      { type: 'message_delta', delta: { stop_reason, stop_sequence: null }, usage },
      { type: 'message_stop' },
    ]) res.write(`event: ${e.type}\ndata: ${JSON.stringify(e)}\n\n`);
    res.end();
  });
}).listen(8099, '127.0.0.1');

const proxy = http.createServer((_, res) => { res.writeHead(403); res.end(); });
proxy.on('connect', (req, sock) => {
  console.log(`NET a session asked for ${req.url}`);
  sock.on('error', () => {});
  sock.end('HTTP/1.1 403 Forbidden\r\n\r\n');
});
proxy.listen(3128, '127.0.0.1', () => console.log('API ready'));
