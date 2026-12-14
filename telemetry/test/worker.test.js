// Run with `task telemetry:test` (node --test). D1 is SQLite, so these
// tests run the real migration and queries on node:sqlite.

import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { DatabaseSync } from 'node:sqlite';
import { beforeEach, describe, test } from 'node:test';

import { parseEvent } from '../src/event.js';
import { MAX_BODY_BYTES } from '../src/body.js';
import worker from '../src/index.js';

// What src/analytics.py sends from a release build
const PAYLOAD = {
  anonymous_id: '3f2a9c0b1d4e5f60',
  event: 'app_launch',
  architecture: 'arm64',
  macos_version: '15.7.2',
  app_version: '0.1.14',
};

/** Just enough of D1's API, on an in-memory SQLite database. */
function fakeD1() {
  const db = new DatabaseSync(':memory:');
  db.exec(readFileSync(new URL('../migrations/0001_create_events.sql', import.meta.url), 'utf8'));
  return {
    sqlite: db,
    prepare(sql) {
      return {
        bind: (...args) => ({
          run: async () => ({ meta: { changes: Number(db.prepare(sql).run(...args).changes) } }),
        }),
      };
    },
  };
}

function rows(env) {
  return env.DB.sqlite.prepare('SELECT * FROM events ORDER BY id').all();
}

function post(body, init = {}) {
  return new Request('https://telemetry.example/', { method: 'POST', body, ...init });
}

describe('parseEvent', () => {
  test('accepts what the app sends', () => {
    assert.deepEqual(parseEvent(JSON.stringify(PAYLOAD)), PAYLOAD);
  });

  for (const [name, changes] of [
    ['an ID the app could not save', { anonymous_id: 'unknown' }],
    ['an unknown macOS version', { macos_version: '' }],
    ['a two-part macOS version', { macos_version: '26.1' }],
    ['an Intel Mac', { architecture: 'x86_64' }],
    ['an update starting', { event: 'update_started' }],
    ['an update finishing', { event: 'update_completed' }],
  ]) {
    test(`accepts ${name}`, () => {
      const payload = { ...PAYLOAD, ...changes };
      assert.deepEqual(parseEvent(JSON.stringify(payload)), payload);
    });
  }

  for (const [name, text] of [
    ['invalid JSON', '{"event": '],
    ['an array', '[]'],
    ['null', 'null'],
    ['a string', '"app_launch"'],
    ['an extra field', JSON.stringify({ ...PAYLOAD, user: 'someone' })],
    ['a missing field', JSON.stringify({ ...PAYLOAD, app_version: undefined })],
    ['a number', JSON.stringify({ ...PAYLOAD, app_version: 14 })],
    // String(['arm64']) is 'arm64', so only the type check stops this
    ['a list', JSON.stringify({ ...PAYLOAD, architecture: ['arm64'] })],
    ['an unknown event', JSON.stringify({ ...PAYLOAD, event: 'app_quit' })],
    ['an unknown architecture', JSON.stringify({ ...PAYLOAD, architecture: 'i386' })],
    ['a long ID', JSON.stringify({ ...PAYLOAD, anonymous_id: `${PAYLOAD.anonymous_id}00` })],
    ['an uppercase ID', JSON.stringify({ ...PAYLOAD, anonymous_id: '3F2A9C0B1D4E5F60' })],
    ['a version with a suffix', JSON.stringify({ ...PAYLOAD, app_version: '0.1.14-dev' })],
    ['a trailing newline', JSON.stringify({ ...PAYLOAD, architecture: 'arm64\n' })],
    ['text in the macOS version', JSON.stringify({ ...PAYLOAD, macos_version: '<b>15</b>' })],
  ]) {
    test(`rejects ${name}`, () => {
      assert.equal(parseEvent(text), null);
    });
  }
});

describe('fetch', () => {
  let env;
  beforeEach(() => {
    env = { DB: fakeD1() };
  });

  test('stores an event and the time it arrived', async () => {
    const response = await worker.fetch(post(JSON.stringify(PAYLOAD)), env);
    assert.equal(response.status, 204);
    const [row] = rows(env);
    assert.deepEqual({ ...row, id: undefined, received_at: undefined }, {
      ...PAYLOAD, id: undefined, received_at: undefined,
    });
    assert.match(row.received_at, /^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$/);
  });

  test('stores the app\'s body without a JSON content type', async () => {
    // requests.post(url, data=str) sends no Content-Type
    const request = post(JSON.stringify(PAYLOAD));
    request.headers.delete('Content-Type');
    assert.equal((await worker.fetch(request, env)).status, 204);
    assert.equal(rows(env).length, 1);
  });

  test('rejects an invalid event without storing it', async () => {
    const response = await worker.fetch(post(JSON.stringify({ ...PAYLOAD, event: 'x' })), env);
    assert.equal(response.status, 400);
    assert.equal(rows(env).length, 0);
  });

  test('rejects a body that is not UTF-8', async () => {
    const text = JSON.stringify({ ...PAYLOAD, architecture: 'arm64#' });
    const bytes = new TextEncoder().encode(text);
    bytes[bytes.indexOf(0x23)] = 0xff; // arm64 followed by a byte that isn't UTF-8
    const response = await worker.fetch(post(bytes), env);
    assert.equal(response.status, 400);
  });

  test('rejects an empty body', async () => {
    assert.equal((await worker.fetch(post(''), env)).status, 400);
  });

  test('rejects a body declared too long without reading it', async () => {
    const request = post('{}', { headers: { 'Content-Length': String(MAX_BODY_BYTES + 1) } });
    assert.equal((await worker.fetch(request, env)).status, 413);
  });

  test('stops reading a streamed body once it is too long', async () => {
    let pulls = 0;
    const body = new ReadableStream({
      pull(controller) {
        pulls += 1;
        controller.enqueue(new Uint8Array(512).fill(0x20));
      },
    });
    const response = await worker.fetch(post(body, { duplex: 'half' }), env);
    assert.equal(response.status, 413);
    assert.ok(pulls <= 4, `read ${pulls} chunks`);
  });

  test('only accepts POST', async () => {
    const response = await worker.fetch(new Request('https://telemetry.example/'), env);
    assert.equal(response.status, 405);
    assert.equal(response.headers.get('Allow'), 'POST');
  });

  test('only answers at /', async () => {
    const request = new Request('https://telemetry.example/admin', {
      method: 'POST', body: JSON.stringify(PAYLOAD),
    });
    assert.equal((await worker.fetch(request, env)).status, 404);
    assert.equal(rows(env).length, 0);
  });
});

describe('scheduled', () => {
  test('deletes events older than 13 months and keeps the rest', async () => {
    const env = { DB: fakeD1() };
    const insert = env.DB.sqlite.prepare(`
      INSERT INTO events (received_at, anonymous_id, event, architecture, macos_version, app_version)
      VALUES (datetime('now', ?, ?), 'unknown', 'app_launch', 'arm64', '', ?)`);
    const ages = {
      '0.0.1': ['-14 months', '0 days'],
      '0.0.2': ['-13 months', '-1 hour'],
      '0.0.3': ['-13 months', '+1 hour'],
      '0.0.4': ['-1 month', '0 days'],
      '0.0.5': ['0 days', '0 days'],
    };
    for (const [version, [months, hours]] of Object.entries(ages)) {
      insert.run(months, hours, version);
    }
    await worker.scheduled({}, env);
    assert.deepEqual(rows(env).map((r) => r.app_version), ['0.0.3', '0.0.4', '0.0.5']);
  });
});
