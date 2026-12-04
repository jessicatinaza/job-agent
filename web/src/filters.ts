import type { Job, Status } from "./api/client";
import { STATUS_LABEL } from "./status";

/** The three stat tiles that filter the board. */
export type TileFilter = "applied" | "interview" | "offer";

/** How long the filter summary must stay the same before it's announced. */
export const ANNOUNCE_DELAY_MS = 500;

/** Every sentence search and filtering show, in one place. */
export const FILTER_TEXT = {
  group: "Filter the board",
  searchLabel: "Search roles",
  searchPlaceholder: "Company or title",
  clear: "Clear filters",
  cleared: "Filters cleared.",
  none: "No roles match these filters.",
  noMatches: "No matches",
  noClosedMatches: "No closed roles match",
} as const;

/** The ?reached= value for a tile. "Ever reached" depends on history, which only the API
 *  has, so Applied and Interviews ask it; Offers ("right now") filters the loaded list. */
export function apiReached(tile: TileFilter | null): Status | undefined {
  return tile === "applied" || tile === "interview" ? tile : undefined;
}

/** "that reached Applied", "that reached Interview", "in Offer right now". */
export function tilePhrase(tile: TileFilter): string {
  return tile === "offer" ? `in ${STATUS_LABEL.offer} right now` : `that reached ${STATUS_LABEL[tile]}`;
}

/** Company or title contains the search text, ignoring case and surrounding spaces. */
export function matchesSearch(job: Job, search: string): boolean {
  const q = search.trim().toLocaleLowerCase();
  return q === "" || job.company.toLocaleLowerCase().includes(q) || job.title.toLocaleLowerCase().includes(q);
}

export function isFiltering(tile: TileFilter | null, search: string): boolean {
  return tile !== null || search.trim() !== "";
}

/** The cards to draw: the loaded list (already "ever reached" from the API for Applied
 *  and Interviews), then the Offers equality, then the search. */
export function visibleJobs(jobs: Job[], tile: TileFilter | null, search: string): Job[] {
  return jobs.filter((job) => (tile !== "offer" || job.status === "offer") && matchesSearch(job, search));
}

const roles = (n: number) => `${n} ${n === 1 ? "role" : "roles"}`;

/** The filter bar's sentence. `shown` is how many cards are on screen (columns and Closed row). */
export function filterSentence(tile: TileFilter | null, search: string, shown: number): string {
  if (shown === 0) return FILTER_TEXT.none;
  const q = search.trim();
  return `Showing ${roles(shown)}${tile ? ` ${tilePhrase(tile)}` : ""}${q ? `, matching "${q}"` : ""}.`;
}

/** A tile's accessible name: the visible label first (WCAG 2.5.3, Label in Name). */
export function tileName(tile: TileFilter, label: string, value: number): string {
  return `${label}: ${roles(value)}. Show the roles ${tilePhrase(tile)}.`;
}
