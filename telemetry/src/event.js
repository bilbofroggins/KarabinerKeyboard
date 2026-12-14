// What the app may send. src/analytics.py builds the payload: one JSON
// object with exactly these five string fields. Anything else is rejected,
// because the Worker's URL is public and anyone can post to it.

const PATTERNS = {
  // A 16-character hex ID, or "unknown" when the app can't read or save it
  anonymous_id: /^(?:[0-9a-f]{16}|unknown)$/,
  event: /^(?:app_launch|update_started|update_completed)$/,
  // platform.machine()
  architecture: /^(?:arm64|x86_64)$/,
  // platform.mac_ver()[0], such as "15.7.2"; empty if Python couldn't tell
  macos_version: /^(?:\d{1,3}(?:\.\d{1,3}){0,2})?$/,
  // src/versions/version.py; only release builds send statistics
  app_version: /^\d{1,3}\.\d{1,3}\.\d{1,3}$/,
};

export const FIELDS = Object.keys(PATTERNS);

/**
 * The event in a request body, or null if it isn't exactly what the app sends.
 * @param {string} text
 * @returns {Record<string, string> | null}
 */
export function parseEvent(text) {
  let data;
  try {
    data = JSON.parse(text);
  } catch {
    return null;
  }
  if (typeof data !== 'object' || data === null || Array.isArray(data)) return null;
  const keys = Object.keys(data);
  if (keys.length !== FIELDS.length || !FIELDS.every((f) => Object.hasOwn(data, f))) {
    return null;
  }
  for (const field of FIELDS) {
    const value = data[field];
    if (typeof value !== 'string' || !PATTERNS[field].test(value)) return null;
  }
  return Object.fromEntries(FIELDS.map((f) => [f, data[f]]));
}
