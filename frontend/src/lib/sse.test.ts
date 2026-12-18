import { describe, expect, it } from 'vitest';
import { parseSseEvents, readSse } from './sse';

describe('parseSseEvents', () => {
  it('splits complete frames and keeps the partial tail', () => {
    const { events, rest } = parseSseEvents('data: one\n\ndata: two\n\ndata: par');

    expect(events).toEqual(['one', 'two']);
    expect(rest).toBe('data: par');
  });

  it('ignores comments and frames without data', () => {
    const { events } = parseSseEvents(': keep-alive\n\nevent: anomaly\n\n');

    expect(events).toEqual([]);
  });

  it('joins multiline data fields', () => {
    const { events } = parseSseEvents('data: line one\ndata: line two\n\n');

    expect(events).toEqual(['line one\nline two']);
  });
});

function streamOf(chunks: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  return new ReadableStream({
    start(controller) {
      chunks.forEach((chunk) => controller.enqueue(encoder.encode(chunk)));
      controller.close();
    },
  });
}

describe('readSse', () => {
  it('emits events split across chunk boundaries', async () => {
    const seen: string[] = [];

    await readSse(streamOf(['data: {"a"', ': 1}\n\ndata: 2\n\n']), (data) => seen.push(data));

    expect(seen).toEqual(['{"a": 1}', '2']);
  });

  it('flushes a final frame without a trailing blank line', async () => {
    const seen: string[] = [];

    await readSse(streamOf(['data: last']), (data) => seen.push(data));

    expect(seen).toEqual(['last']);
  });
});
