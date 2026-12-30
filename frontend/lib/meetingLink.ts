/** A link to a call on a platform CoCall joins (the backend checks it again), scheme or not. */
const CALL_LINK =
  /(?<![\w.@-])(?:https?:\/\/)?(?:[a-z0-9-]+\.)*(?:meet\.google\.com|zoom\.us|zoom\.com|teams\.microsoft\.com|teams\.live\.com)\/[^\s<>"']+/i;

const withScheme = (link: string) => (/^https?:\/\//i.test(link) ? link : `https://${link}`);

/** The link to a call in `text`, such as a whole pasted invite, or null if it holds none. */
export function callLinkIn(text: string): string | null {
  const found = CALL_LINK.exec(text)?.[0].replace(/[.,;:!?)\]]+$/, "");
  return found ? withScheme(found) : null;
}

/** What to join for what was typed: the call's link in it, else the text itself as a link. */
export function typedCallLink(typed: string): string {
  const text = typed.trim();
  return callLinkIn(text) ?? withScheme(text);
}
