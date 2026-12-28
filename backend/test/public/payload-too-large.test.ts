import request from 'supertest';
import { describe, expect, it } from 'vitest';

import { createApp } from '../../src/app.ts';

// About 200 KB, twice Express's default JSON limit of 100 KB.
const tooLargeBody = JSON.stringify({ a: 'x'.repeat(200_000) });

describe('JSON body larger than the server accepts', () => {
  // Catches: the body-parser error reaching Express's default handler (HTML page), a wrong status
  // or message, and a fix that covers only one HTTP method.
  it.each(['post', 'put'] as const)('answers an oversized %s with 413 and a JSON error', async (method) => {
    const response = await request(createApp())
      [method]('/api/anything')
      .set('Content-Type', 'application/json')
      .send(tooLargeBody);

    expect(response.status).toBe(413);
    expect(response.headers['content-type']).toMatch(/^application\/json\b/);
    expect(response.body).toStrictEqual({ error: 'Payload too large' });
  });

  // Catches: the limit being raised or lowered from Express's default of 100 KB (102 400 bytes).
  // `{"a":""}` is 8 bytes, so 102 392 x make a body of exactly 102 400 bytes. There is no route,
  // so an accepted body ends in Express's 404.
  it.each([
    { bytes: 102_400, xCount: 102_392, status: 404 },
    { bytes: 102_401, xCount: 102_393, status: 413 },
  ])('answers a body of $bytes bytes with $status', async ({ xCount, status }) => {
    const response = await request(createApp())
      .post('/api/anything')
      .set('Content-Type', 'application/json')
      .send(JSON.stringify({ a: 'x'.repeat(xCount) }));

    expect(response.status).toBe(status);
  });
});

describe('other errors', () => {
  // Catches: the size-limit handler answering every parser error with 413, or not passing the other
  // errors on to Express's default handler.
  it("keeps Express's default answer for a body that is not valid JSON", async () => {
    const response = await request(createApp())
      .post('/api/anything')
      .set('Content-Type', 'application/json')
      .send('{"a":');

    expect(response.status).toBe(400);
    expect(response.headers['content-type']).toMatch(/^text\/html\b/);
  });
});
