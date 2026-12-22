import type { HelixEvent } from "./events";

function toEvent(frame: string): HelixEvent | null {
  let name = "";
  const data: string[] = [];
  for (const line of frame.split("\n")) {
    if (line.startsWith(":")) continue;
    const colon = line.indexOf(":");
    const field = colon < 0 ? line : line.slice(0, colon);
    const value = colon < 0 ? "" : line.slice(colon + 1).replace(/^ /, "");
    if (field === "event") name = value;
    else if (field === "data") data.push(value);
  }
  if (!name || data.length === 0) return null;
  return { event: name, data: JSON.parse(data.join("\n")) } as HelixEvent;
}

/** text/event-stream body → typed events. Heartbeats and frames without `event:` are skipped. */
export async function* parseSSE(stream: ReadableStream<Uint8Array>): AsyncIterable<HelixEvent> {
  // Cast: TS DOM types disagree on TextDecoderStream's writable buffer type.
  const reader = stream.pipeThrough(new TextDecoderStream() as unknown as TransformStream<Uint8Array, string>).getReader();
  let buffer = "";
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) return; // an unterminated last frame is incomplete: drop it
      buffer += value;
      // A trailing \r may be the first half of a CRLF split across chunks: normalise it later.
      const tail = buffer.endsWith("\r") ? 1 : 0;
      buffer = buffer.slice(0, buffer.length - tail).replace(/\r\n?/g, "\n") + buffer.slice(buffer.length - tail);
      let end: number;
      while ((end = buffer.indexOf("\n\n")) >= 0) {
        const event = toEvent(buffer.slice(0, end));
        buffer = buffer.slice(end + 2);
        if (event) yield event;
      }
    }
  } finally {
    reader.releaseLock();
  }
}
