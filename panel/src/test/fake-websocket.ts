import { act } from "@testing-library/react";
import { vi } from "vitest";

/** A stand-in for the browser WebSocket that the test drives from the server's side. */
export class FakeWebSocket {
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  static readonly CLOSING = 2;
  static readonly CLOSED = 3;

  readyState = FakeWebSocket.CONNECTING;
  onopen: ((event: Event) => void) | null = null;
  onmessage: ((event: MessageEvent) => void) | null = null;
  onclose: ((event: CloseEvent) => void) | null = null;
  onerror: ((event: Event) => void) | null = null;

  constructor(readonly url: string) {}

  close() {
    this.readyState = FakeWebSocket.CLOSED;
  }

  /** The server accepts the connection and sends a message. */
  serverSends(message: unknown) {
    act(() => {
      if (this.readyState === FakeWebSocket.CONNECTING) {
        this.readyState = FakeWebSocket.OPEN;
        this.onopen?.(new Event("open"));
      }
      this.onmessage?.(new MessageEvent("message", { data: JSON.stringify(message) }));
    });
  }

  /** The server or the network ends the connection. */
  serverCloses(code: number) {
    act(() => {
      this.readyState = FakeWebSocket.CLOSED;
      this.onclose?.(new CloseEvent("close", { code }));
    });
  }
}

/** Stubs the global WebSocket; returns every socket the code under test opens, in order. */
export function fakeWebSockets(): FakeWebSocket[] {
  const sockets: FakeWebSocket[] = [];
  vi.stubGlobal(
    "WebSocket",
    class extends FakeWebSocket {
      constructor(url: string) {
        super(url);
        sockets.push(this);
      }
    },
  );
  return sockets;
}
