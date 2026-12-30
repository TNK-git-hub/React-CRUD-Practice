import type { Express } from 'express';
import request from 'supertest';
import { describe, expect, it } from 'vitest';
import { createApp } from '../../src/app.ts';

// createApp() has no route of its own, so the test adds one to get a successful answer.
function appWithRoute(): Express {
  const app = createApp();
  app.post('/api/anything', (_req, res) => {
    res.json({ ok: true });
  });
  return app;
}

function postAnything(body: string) {
  return request(appWithRoute())
    .post('/api/anything')
    .set('Content-Type', 'application/json')
    .send(body);
}

describe('response headers', () => {
  // Catches: a successful answer lets the browser guess the content type.
  it('sends X-Content-Type-Options: nosniff on a successful answer', async () => {
    const response = await postAnything('{ "a": 1 }');

    expect(response.status).toBe(200);
    expect(response.headers['x-content-type-options']).toBe('nosniff');
  });

  // Catches: a successful answer names the framework that runs the server.
  it('sends no X-Powered-By header on a successful answer', async () => {
    const response = await postAnything('{ "a": 1 }');

    expect(response.status).toBe(200);
    expect(response.headers).not.toHaveProperty('x-powered-by');
  });

  // Catches: the header is removed by a middleware that runs after the JSON parser, so a rejected body still has it.
  it('sends no X-Powered-By header when the JSON body is malformed', async () => {
    const response = await postAnything('{ "a": ');

    expect(response.status).toBe(400);
    expect(response.headers).not.toHaveProperty('x-powered-by');
  });
});
