"use client";

import {
  type ComponentProps,
  createElement,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import { toast } from "sonner";

import { CorrectionToast } from "@/components/verdicts/CorrectionToast";
import { useStored } from "@/hooks/useStored";
import type { Utterance, Verdict } from "@/lib/api";
import {
  type Announced,
  announcements,
  desktopAlerts,
  DESKTOP_NOTIFICATION,
  readIds,
  titleWithUnread,
  waitingAlert,
  withoutRead,
  withoutUnread,
  withRead,
} from "@/lib/corrections";
import { jumpToUtterance } from "@/lib/transcript";

/**
 * Tells the Owner and Delegates watching a meeting about each Correction as it lands: a toast on
 * the page, a content-free desktop notification if they turned those on and the tab is in the
 * background, and the count of unread ones in the tab's title. A Correction stays unread, in this browser,
 * until it's opened or everything is marked read.
 *
 * Corrections already there when the page opens are summed up in one toast, not one each.
 */
export function useCorrectionAlerts({
  meetingId,
  corrections,
  utterances,
  ready,
  onShow,
}: {
  meetingId: string;
  /** Oldest first. */
  corrections: Verdict[];
  utterances: Utterance[];
  /** Whether everything stored before the page opened is in, so what follows is news. */
  ready: boolean;
  /** Called before a line is shown, to uncover the Transcript. */
  onShow: () => void;
}) {
  const [storedRead, storeRead] = useStored(`cocall.correctionsRead.${meetingId}`);
  const read = useMemo(() => readIds(storedRead), [storedRead]);
  const unread = useMemo(
    () => new Set(corrections.map((c) => c.id).filter((id) => !read.has(id))),
    [corrections, read],
  );
  const desktop = useDesktopAlerts();

  const storedNow = useRef(storedRead);
  useEffect(() => {
    storedNow.current = storedRead;
  });
  function markRead(...ids: number[]) {
    storedNow.current = withRead(storedNow.current, ids);
    storeRead(storedNow.current);
    for (const id of ids) toast.dismiss(toastId(id));
  }

  function open(correction: Verdict) {
    markRead(correction.id);
    onShow();
    jumpToUtterance(correction.utterance_id);
  }

  const markAllRead = () => markRead(...corrections.map((c) => c.id));

  /** A Correction read before it came to say something else hasn't been read. */
  const markUnread = useCallback(
    (ids: number[]) => {
      if (!ids.some((id) => readIds(storedNow.current).has(id))) return;
      storedNow.current = withoutRead(storedNow.current, ids);
      storeRead(storedNow.current);
    },
    [storeRead],
  );

  // Each Correction is announced once per page, and again if what it says changes; the effect
  // runs only as Corrections come in.
  const previous = useRef<Verdict[]>([]);
  const announced = useRef<Announced | null>(null);
  const latest = useRef({ open, read, utterances, notify: desktop.notify });
  useEffect(() => {
    latest.current = { open, read, utterances, notify: desktop.notify };
  });
  useEffect(() => {
    const current = new Map(corrections.map((item) => [item.id, item.correction]));
    for (const old of previous.current) {
      if (current.get(old.id) === old.correction) continue;
      toast.dismiss(WAITING_TOAST);
      // One still there is announced again below, in the same toast: dismissing it first would
      // take the new one along.
      if (!current.has(old.id)) toast.dismiss(toastId(old.id));
    }
    previous.current = corrections;
    const now = announcements({
      announced: announced.current,
      corrections,
      ready,
      ...latest.current,
    });
    const known = announced.current;
    announced.current = now.announced;
    markUnread(
      now.news.flatMap((item) =>
        item.kind === "arrived" && known?.has(item.correction.id) ? [item.correction.id] : [],
      ),
    );
    for (const item of now.news) {
      if (item.kind === "waiting") {
        const { newest, ...alert } = waitingAlert(item.waiting);
        showAlert(WAITING_TOAST, { ...alert, onShow: () => latest.current.open(newest) });
        continue;
      }
      const { correction, speaker } = item;
      const show = () => latest.current.open(correction);
      showAlert(toastId(correction.id), {
        title: "Correction",
        correction: correction.correction,
        said: { speaker, claim: correction.claim },
        showLabel: "Show in Transcript",
        onShow: show,
      });
      latest.current.notify(correction, show);
    }
  }, [corrections, ready, markUnread]);

  // Once nothing is unread, a summary of unread ones is stale.
  useEffect(() => {
    if (unread.size === 0) toast.dismiss(WAITING_TOAST);
  }, [unread.size]);

  // Alerts belong to this meeting's page: leaving it takes them along.
  useEffect(
    () => () => {
      toast.dismiss(WAITING_TOAST);
      for (const id of announced.current?.keys() ?? []) toast.dismiss(toastId(id));
    },
    [],
  );

  useUnreadInTitle(unread.size);

  return { unread, open, markAllRead, desktop };
}

const toastId = (correctionId: number) => `correction-${correctionId}`;
const WAITING_TOAST = "corrections-waiting";

/** It stays until opened or dismissed: in the middle of a call, a timed one is easily missed. */
function showAlert(id: string, alert: Omit<ComponentProps<typeof CorrectionToast>, "onDismiss">) {
  toast.custom(
    () => createElement(CorrectionToast, { ...alert, onDismiss: () => toast.dismiss(id) }),
    { position: "top-center", duration: Infinity, id },
  );
}

/** "(2) …" in the tab's title while there are unread Corrections, for a tab in the background. */
function useUnreadInTitle(count: number) {
  useEffect(() => {
    document.title = titleWithUnread(document.title, count);
    return () => {
      document.title = withoutUnread(document.title);
    };
  }, [count]);
}

const PERMISSION_ASKED = "cocall:notification-permission";

function notificationPermission(): NotificationPermission | "unsupported" {
  return "Notification" in window ? Notification.permission : "unsupported";
}

/** The browser has no event for a changed permission; re-read it when we've asked, or on return. */
function onPermissionAsked(onChange: () => void) {
  window.addEventListener(PERMISSION_ASKED, onChange);
  window.addEventListener("focus", onChange);
  return () => {
    window.removeEventListener(PERMISSION_ASKED, onChange);
    window.removeEventListener("focus", onChange);
  };
}

/**
 * Desktop notifications for Corrections, for a page left in a background tab. Off until the
 * reader turns them on, which is when the browser asks for permission.
 */
function useDesktopAlerts() {
  const [wanted, storeWanted] = useStored("cocall.desktopAlerts");
  const permission = useSyncExternalStore(
    onPermissionAsked,
    notificationPermission,
    () => "unsupported" as const,
  );

  // Chrome on Android has `Notification` and grants permission, but throws when a page makes one.
  const [refused, setRefused] = useState(false);
  const state = desktopAlerts(refused ? "unsupported" : permission, wanted);

  async function toggle() {
    if (state === "on") {
      storeWanted("off");
      return;
    }
    if (permission === "unsupported" || permission === "denied") return;
    const granted = permission === "granted" ? "granted" : await Notification.requestPermission();
    window.dispatchEvent(new Event(PERMISSION_ASKED));
    if (granted === "granted") storeWanted("on");
  }

  function notify(correction: Verdict, onClick: () => void) {
    if (state !== "on" || document.visibilityState === "visible") return;
    let notification: Notification;
    try {
      notification = new Notification(DESKTOP_NOTIFICATION.title, {
        body: DESKTOP_NOTIFICATION.body,
        tag: toastId(correction.id),
      });
    } catch {
      setRefused(true);
      return;
    }
    notification.onclick = () => {
      window.focus();
      onClick();
      notification.close();
    };
  }

  return { state, toggle, notify };
}
