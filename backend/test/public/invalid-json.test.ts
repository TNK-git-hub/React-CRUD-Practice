import request from 'supertest';
import { describe, expect, it } from 'vitest';
import { createApp } from '../../src/app.ts';

describe('a request body that is not valid JSON', () => {
  // Bug caught: the parse error reaches Express's default handler, which answers with an HTML page.
  it.each([
    { method: 'post' as const, body: '{"a":' },
    { method: 'put' as const, body: 'not json' },
  ])('answers $method with body $body as 400 JSON "Invalid JSON"', async ({ method, body }) => {
    const response = await request(createApp())
      [method]('/api/anything')
      .set('Content-Type', 'application/json')
      .send(body);

    expect(response.status).toBe(400);
    expect(response.type).toBe('application/json');
    expect(response.body).toStrictEqual({ error: 'Invalid JSON' });
  });
});
