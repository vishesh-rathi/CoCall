// The meeting page's live websocket, kept open: reconnected when it drops, falls silent or the
// network comes back.

import { freshSession, type LiveMessage, liveTranscriptUrl, parseLiveMessage } from "@/lib/api";
import { retryDelay } from "@/lib/reading";

/** The meeting isn't this person's to see. */
const NO_ACCESS = 1008;
/** The backend's own code for a connection without a valid session. */
const NOT_SIGNED_IN = 4401;
/** A connection not subscribed by then is given up: a browser may wait minutes on a dead one. */
const CONNECT_TIMEOUT_MS = 15_000;
/** The backend pings every 15 s, so a connection this quiet is dead even if no close came. */
const SILENT_FOR_MS = 40_000;

type Handlers = {
  /** Every message, `subscribed` first on each connection; never a ping. */
  onMessage: (message: LiveMessage) => void;
  /** The connection was lost or never made; another is on its way. */
  onDown: () => void;
  /** Final: no further connection is made. */
  onRefused: () => void;
  /** Final: no further connection is made. */
  onSignedOut: () => void;
};

/** Keeps the meeting's live websocket connected until the returned function is called. */
export function keepLive(meetingId: string, handlers: Handlers): () => void {
  /** Attempts in a row that never got as far as `subscribed`. */
  let failures = 0;
  let retry: ReturnType<typeof setTimeout> | undefined;
  let abandon: () => void = () => undefined;

  function connect() {
    clearTimeout(retry);
    retry = undefined;
    let over = false;
    let subscribed = false;
    let pinged = false;
    let socket: WebSocket | undefined;
    let deadline = setTimeout(lost, CONNECT_TIMEOUT_MS);

    function end() {
      over = true;
      clearTimeout(deadline);
      socket?.close();
    }
    function lost() {
      if (over) return;
      end();
      retry = setTimeout(connect, retryDelay(failures++));
      handlers.onDown();
    }
    abandon = end;

    // The session cookie may have gone stale: connecting with it would only be refused.
    freshSession().then(open, (error: unknown) => {
      console.warn("Couldn't renew the session before connecting", error);
      lost();
    });

    function open() {
      if (over) return;
      socket = new WebSocket(liveTranscriptUrl(meetingId));
      socket.onmessage = (event: MessageEvent<unknown>) => {
        if (over) return;
        const message = parseLiveMessage(event.data);
        // Armed by the first ping, so a backend that sends none isn't taken for dead.
        pinged ||= message?.type === "ping";
        if (subscribed && pinged) {
          clearTimeout(deadline);
          deadline = setTimeout(lost, SILENT_FOR_MS);
        }
        if (message === null) {
          console.warn("Unrecognized meeting update");
          if (!subscribed) lost();
          return;
        }
        if (message.type === "ping") return;
        if (message.type === "subscribed") {
          clearTimeout(deadline);
          subscribed = true;
          failures = 0;
        }
        handlers.onMessage(message);
      };
      socket.onclose = (event: CloseEvent) => {
        if (over) return;
        if (event.code === NO_ACCESS || event.code === NOT_SIGNED_IN) {
          stop();
          if (event.code === NO_ACCESS) handlers.onRefused();
          else handlers.onSignedOut();
          return;
        }
        lost();
      };
    }
  }

  function onOnline() {
    // Whatever was open belongs to the network that went away.
    abandon();
    failures = 0;
    handlers.onDown();
    connect();
  }
  function onVisible() {
    if (document.visibilityState !== "visible" || retry === undefined) return;
    failures = 0;
    connect();
  }
  function stop() {
    abandon();
    clearTimeout(retry);
    window.removeEventListener("online", onOnline);
    document.removeEventListener("visibilitychange", onVisible);
  }

  window.addEventListener("online", onOnline);
  document.addEventListener("visibilitychange", onVisible);
  connect();
  return stop;
}
