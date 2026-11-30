import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readRequestBody, RequestBodyTooLarge } from '../src/lib/request-body.ts';

test('preserves binary bytes at the exact limit across chunks', async () => {
  const stream = new ReadableStream({ start(c) { c.enqueue(new Uint8Array([0,255])); c.enqueue(new Uint8Array([13,10])); c.close(); } });
  assert.deepEqual(new Uint8Array(await readRequestBody(stream, 4)), new Uint8Array([0,255,13,10]));
  assert.equal(stream.locked, false);
});

test('rejects oversized chunked bodies and cancels the source', async () => {
  let cancelled = false;
  const stream = new ReadableStream({ start(c) { c.enqueue(new Uint8Array(3)); c.enqueue(new Uint8Array(3)); }, cancel() { cancelled = true; } });
  await assert.rejects(readRequestBody(stream, 4), RequestBodyTooLarge);
  assert.equal(cancelled, true);
  assert.equal(stream.locked, false);
});

test('a cancellation failure cannot turn a size rejection into a generic error', async () => {
  const stream = new ReadableStream({ start(c) { c.enqueue(new Uint8Array(5)); }, cancel() { throw Error('transport closed'); } });
  await assert.rejects(readRequestBody(stream, 4), RequestBodyTooLarge);
});

test('accepts absent and empty bodies', async () => {
  assert.equal((await readRequestBody(null, 4)).byteLength, 0);
  assert.equal((await readRequestBody(new ReadableStream({ start(c) { c.close(); } }), 4)).byteLength, 0);
});

test('propagates interrupted uploads and releases the reader', async () => {
  const stream = new ReadableStream({ start(c) { c.error(Error('connection interrupted')); } });
  await assert.rejects(readRequestBody(stream, 4), /connection interrupted/);
  assert.equal(stream.locked, false);
});
