import { postingLink } from "../links";
import { ExternalIcon } from "./icons";
import "./PostingLink.css";

export const LINK_TEXT = {
  view: "View posting on",
  newTab: ", opens in a new tab", // the comma joins it to the host the same way in every name computation
  notWeb: "Saved link (not a web address):",
} as const;

/**
 * The panel's link to the posting, and the only link in the app (safety.test.ts pins its
 * shape). The address comes from postingLink, so only an http(s) web address becomes a link.
 * Saved text that isn't one (rows from before the server check) is shown as plain text.
 */
export function PostingLink({ url }: { url: string | null }) {
  if (url === null) return null;
  const link = postingLink(url);
  if (link === null) {
    return (
      <p className="posting">
        {LINK_TEXT.notWeb} <span className="posting__text">{url}</span>
      </p>
    );
  }
  return (
    <p className="posting">
      <a className="posting__link" href={link.address} target="_blank" rel="noopener noreferrer">
        {LINK_TEXT.view} <span className="posting__host">{link.host}</span>
        <ExternalIcon />
        <span className="visually-hidden">{LINK_TEXT.newTab}</span>
      </a>
    </p>
  );
}
