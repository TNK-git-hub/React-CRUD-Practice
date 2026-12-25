import request from 'supertest';
import { describe, expect, it } from 'vitest';
import { createApp } from '../../src/app.ts';

describe('unknown routes', () => {
  // Catches: Express default HTML 404 page for unknown GET routes.
  it('NOTFOUND-S1 GET unknown route answers 404 JSON { error: "Not found" }', async () => {
    const res = await request(createApp()).get('/api/nope');
    expect(res.status).toBe(404);
    expect(res.headers['content-type']).toMatch(/^application\/json/);
    expect(res.body).toEqual({ error: 'Not found' });
  });

  // Catches: the JSON 404 only covering GET, or the body parser breaking it.
  it('NOTFOUND-S2 POST unknown route with JSON body answers 404 JSON { error: "Not found" }', async () => {
    const res = await request(createApp()).post('/api/nope').send({ a: 1 });
    expect(res.status).toBe(404);
    expect(res.headers['content-type']).toMatch(/^application\/json/);
    expect(res.body).toEqual({ error: 'Not found' });
  });
});
