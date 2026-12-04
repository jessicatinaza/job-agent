/**
 * The posting-URL rule, shared by the Add job form and the panel's link. It matches the
 * server's check (`_is_web_address` in src/job_agent/tracker/repository.py) on trimmed
 * text, and both sides trim first: an absolute http or https URL written with "//" and a
 * host, a valid port if any, and no ASCII control characters.
 */
const CONTROL = /[\u0000-\u001f\u007f]/;
// "http://" or "https://" as typed, then a host part with no slash, backslash, "?" or "#",
// ending the text or followed by one of "/", "?" and "#". This refuses the forms the browser
// would repair, such as "http:example.com", "https:///x" and "https://exa\mple.com" (the
// browser reads a backslash as a slash).
const WEB_START = /^https?:\/\/[^/\\?#]+(?:[/?#]|$)/i;

function webAddress(text: string): URL | null {
  if (CONTROL.test(text) || !WEB_START.test(text)) return null;
  let url: URL;
  try {
    url = new URL(text); // throws for a bad port or a space in the host
  } catch {
    return null;
  }
  // No protocol check here: WEB_START has already fixed the scheme to http or https.
  return url.hostname !== "" ? url : null;
}

export function isWebAddress(text: string): boolean {
  return webAddress(text) !== null;
}

/** A saved posting as a link: the parsed address (what was checked is what the browser
 *  opens) and the host to show. Null when there's no URL, or the saved text isn't a web
 *  address. (The word for a link's target is avoided here: safety.test.ts allows it only
 *  in PostingLink.tsx.) */
export function postingLink(text: string | null): { address: string; host: string } | null {
  const url = text === null ? null : webAddress(text);
  return url && { address: url.toString(), host: url.host };
}
