import { afterEach, expect, test, vi } from 'vitest';
import { api, ApiError } from './client';

afterEach(() => vi.unstubAllGlobals());
const envelope = { path: '/worlds/test/city/construction', key: 'original-key', body: { plot: 2, building: 'coal_mine' } };

test('a lost command response retries with the identical idempotency key and payload', async () => {
  const fetch = vi.fn<typeof globalThis.fetch>().mockRejectedValueOnce(new TypeError('connection lost'))
    .mockResolvedValueOnce(new Response(JSON.stringify({ result: { job_id: 'persisted-job' } })));
  vi.stubGlobal('fetch', fetch);
  expect((await api.command(envelope, 'csrf-secret')).result.job_id).toBe('persisted-job');
  expect(fetch).toHaveBeenCalledTimes(2);
  expect(fetch.mock.calls[0][1]?.body).toBe(fetch.mock.calls[1][1]?.body);
  expect(fetch.mock.calls[0][1]?.headers).toEqual(fetch.mock.calls[1][1]?.headers);
  expect(fetch.mock.calls[1][1]?.headers).toHaveProperty('Idempotency-Key', 'original-key');
});

test('an unconfirmed command is explicitly uncertain after bounded retries', async () => {
  const fetch = vi.fn<typeof globalThis.fetch>().mockRejectedValue(new TypeError('offline'));
  vi.stubGlobal('fetch', fetch);
  await expect(api.command(envelope, 'csrf')).rejects.toMatchObject({ code: 'unavailable', uncertain: true });
  expect(fetch).toHaveBeenCalledTimes(2);
});

test('a definite business rejection is not retried or described as a network uncertainty', async () => {
  const fetch = vi.fn<typeof globalThis.fetch>().mockResolvedValue(new Response(
    JSON.stringify({ detail: 'insufficient_resources' }), { status: 409 }));
  vi.stubGlobal('fetch', fetch);
  await expect(api.command(envelope, 'csrf')).rejects.toMatchObject({ code: 'insufficient_resources', uncertain: false });
  expect(fetch).toHaveBeenCalledTimes(1);
});

test('malformed success after possible commit remains uncertain and never creates a new key', async () => {
  const fetch = vi.fn<typeof globalThis.fetch>().mockResolvedValue(new Response('not JSON'));
  vi.stubGlobal('fetch', fetch);
  try { await api.command(envelope, 'csrf'); throw new Error('Expected an uncertain result'); }
  catch (error) { expect(error).toBeInstanceOf(ApiError); expect(error).toMatchObject({ uncertain: true }); }
  expect(fetch.mock.calls.every(([, init]) => (init?.headers as Record<string, string>)['Idempotency-Key'] === 'original-key')).toBe(true);
});
