/**
 * Incremental parser of the Server-Sent Events wire format (WHATWG spec subset).
 *
 * The response body arrives in arbitrary chunks (a frame can be split in two);
 * `push` buffers until a blank line closes the frame. Comment lines (`: keep-alive`)
 * are ignored, `retry:` updates the reconnection delay and `id:` is kept so the
 * client can resume with `Last-Event-ID`.
 */
export interface SseEvent {
  event: string;
  data: string;
  id: string | null;
}

export interface SseParser {
  push(chunk: string): void;
  lastEventId(): string | null;
  retryMs(): number | null;
}

export function createSseParser(onEvent: (event: SseEvent) => void): SseParser {
  let buffer = "";
  let lastId: string | null = null;
  let retry: number | null = null;
  let eventName = "";
  let dataLines: string[] = [];
  let frameId: string | null = null;

  function dispatch() {
    if (frameId !== null) lastId = frameId;
    if (dataLines.length > 0) {
      onEvent({ event: eventName || "message", data: dataLines.join("\n"), id: frameId ?? lastId });
    }
    eventName = "";
    dataLines = [];
    frameId = null;
  }

  function line(text: string) {
    if (text === "") {
      dispatch();
      return;
    }
    if (text.startsWith(":")) return; // comment: keep-alive
    const colon = text.indexOf(":");
    const field = colon === -1 ? text : text.slice(0, colon);
    let value = colon === -1 ? "" : text.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "event") eventName = value;
    else if (field === "data") dataLines.push(value);
    else if (field === "id" && !value.includes("\0")) frameId = value;
    else if (field === "retry" && /^\d+$/.test(value)) retry = Number(value);
  }

  return {
    push(chunk: string) {
      buffer += chunk;
      const parts = buffer.split(/\r\n|\r|\n/);
      buffer = parts.pop() ?? "";
      for (const part of parts) line(part);
    },
    lastEventId: () => lastId,
    retryMs: () => retry,
  };
}
