import request from 'supertest';
import { describe, expect, it } from 'vitest';
import { createApp } from '../../src/app.ts';

describe('GET /api/health', () => {
  it('HEALTH-S1 answers 200 with JSON body {"status":"ok"} (catches a missing route returning 404)', async () => {
    const res = await request(createApp()).get('/api/health');

    expect(res.status).toBe(200);
    expect(res.headers['content-type']).toMatch(/^application\/json/);
    expect(res.body).toStrictEqual({ status: 'ok' });
  });
});
