/**
 * Minimal server-sent-events reader.
 *
 * The radar stream needs an Authorization header, which EventSource cannot
 * send, so the page reads the response body from fetch() instead. Frames are
 * separated by a blank line; `data:` lines of one frame are joined with
 * newlines and comments (heartbeats) are ignored.
 */

export function parseSseEvents(buffer: string): { events: string[]; rest: string } {
  const events: string[] = [];
  let rest = buffer;
  let index = rest.indexOf('\n\n');
  while (index !== -1) {
    const frame = rest.slice(0, index);
    rest = rest.slice(index + 2);
    const data = frame
      .split('\n')
      .filter((line) => line.startsWith('data:'))
      .map((line) => line.slice(5).trimStart())
      .join('\n');
    if (data) events.push(data);
    index = rest.indexOf('\n\n');
  }
  return { events, rest };
}

export async function readSse(
  body: ReadableStream<Uint8Array>,
  onEvent: (data: string) => void,
): Promise<void> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parsed = parseSseEvents(buffer);
    buffer = parsed.rest;
    parsed.events.forEach(onEvent);
  }
  // A stream that ends without the trailing blank line still carries a frame.
  buffer += decoder.decode();
  parseSseEvents(`${buffer}\n\n`).events.forEach(onEvent);
}
