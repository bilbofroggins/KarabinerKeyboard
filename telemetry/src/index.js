// Receives KarabinerKeyboard's anonymous usage statistics and stores them
// in D1. The app (src/analytics.py) sends one POST per event; README.md,
// "Usage statistics", tells users what is sent.
//
// Only the five fields the app sends are stored, plus the time the event
// arrived. Nothing from the request itself (IP address, headers, location)
// is read or kept. A daily cron trigger deletes events older than RETENTION.

import { MAX_BODY_BYTES, readBody } from './body.js';
import { FIELDS, parseEvent } from './event.js';

// Exports other than the handlers below would be taken for entrypoints, so
// helpers live in other modules.

// An SQLite date modifier. Keep README.md in step if this changes.
const RETENTION = '-13 months';

const INSERT = `INSERT INTO events (${FIELDS.join(', ')}) VALUES (${FIELDS.map(() => '?').join(', ')})`;
const DELETE_EXPIRED = `DELETE FROM events WHERE received_at < datetime('now', ?)`;

export default {
  /**
   * @param {Request} request
   * @param {{ DB: D1Database }} env
   */
  async fetch(request, env) {
    if (new URL(request.url).pathname !== '/') return status(404);
    if (request.method !== 'POST') return status(405, { Allow: 'POST' });

    const body = await readBody(request, MAX_BODY_BYTES);
    if (body === null) return status(413);
    const event = parseEvent(body);
    if (!event) return status(400);

    await env.DB.prepare(INSERT).bind(...FIELDS.map((f) => event[f])).run();
    return status(204);
  },

  /**
   * @param {ScheduledController} _controller
   * @param {{ DB: D1Database }} env
   */
  async scheduled(_controller, env) {
    const result = await env.DB.prepare(DELETE_EXPIRED).bind(RETENTION).run();
    console.log(`Deleted ${result.meta.changes} events older than ${RETENTION.slice(1)}`);
  },
};

/** An empty response. */
function status(code, headers = {}) {
  return new Response(null, { status: code, headers });
}
