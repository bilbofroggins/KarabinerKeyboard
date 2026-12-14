// Reading the request body with a size limit.

// The app's payload is about 150 bytes
export const MAX_BODY_BYTES = 1024;

/**
 * The body as text, or null if it is longer than limit bytes. Reads at most
 * limit + one chunk, whatever Content-Length says. Bytes that aren't UTF-8
 * become U+FFFD, which no field allows.
 * @param {Request} request
 * @param {number} limit
 * @returns {Promise<string | null>}
 */
export async function readBody(request, limit) {
  if (Number(request.headers.get('Content-Length')) > limit) return null;
  if (!request.body) return '';
  const reader = request.body.getReader();
  const chunks = [];
  let size = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.byteLength;
    if (size > limit) {
      await reader.cancel();
      return null;
    }
    chunks.push(value);
  }
  const bytes = new Uint8Array(size);
  let offset = 0;
  for (const chunk of chunks) {
    bytes.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return new TextDecoder().decode(bytes);
}
