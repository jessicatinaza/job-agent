import type { Summary } from "../api/client";
import { FILTER_TEXT, tileName, type TileFilter } from "../filters";
import { CheckIcon } from "./icons";
import "./Hero.css";

const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** Wording only: every number comes from the API's Summary as-is. */
export function headline(active: number): string {
  return `${count(active, "role", "roles")} in motion`;
}

export function summarySentence(summary: Summary): string {
  if (summary.total === 0) return "Nothing tracked yet.";
  const tracking = `Tracking ${count(summary.total, "role", "roles")}.`;
  if (summary.interview_rate === null) return `${tracking} No applications sent yet.`;
  const applications = count(summary.ever.applied, "application", "applications");
  return `${tracking} ${applications} so far, and ${summary.interview_rate}% reached an interview.`;
}

// Every number is the API's: ever-reached for Applied and Interviews, current for Offers.
const TILES: { tile: TileFilter; label: string; hint: string; value: (s: Summary) => number }[] = [
  { tile: "applied", label: "Applied", hint: "ever reached", value: (s) => s.ever.applied },
  { tile: "interview", label: "Interviews", hint: "ever reached", value: (s) => s.ever.interview },
  { tile: "offer", label: "Offers", hint: "right now", value: (s) => s.current.offer },
];

type Props = { summary: Summary; pressedTile: TileFilter | null; onToggleTile: (tile: TileFilter) => void };

export function Hero({ summary, pressedTile, onToggleTile }: Props) {
  return (
    <section className="hero" aria-labelledby="hero-headline">
      <div className="hero__text">
        <p className="section-label">Job search</p>
        <h1 id="hero-headline" className="hero__headline">
          {headline(summary.active)}
        </h1>
        <p className="hero__summary">{summarySentence(summary)}</p>
      </div>
      <div className="stat-tiles" role="group" aria-label={FILTER_TEXT.group}>
        {TILES.map(({ tile, label, hint, value }) => (
          <StatTile
            key={tile}
            tile={tile}
            label={label}
            hint={hint}
            value={value(summary)}
            pressed={pressedTile === tile}
            onToggle={onToggleTile}
          />
        ))}
      </div>
    </section>
  );
}

type TileProps = {
  tile: TileFilter;
  label: string;
  hint: string;
  value: number;
  pressed: boolean;
  onToggle: (tile: TileFilter) => void;
};

/** A toggle button. At 0 it's dimmed with aria-disabled (still focusable, so turning off an
 *  active tile at 0 doesn't drop focus), unless it's the active filter. */
function StatTile({ tile, label, hint, value, pressed, onToggle }: TileProps) {
  const off = value === 0 && !pressed;
  return (
    <button
      type="button"
      className="stat-tile"
      aria-pressed={pressed}
      aria-disabled={off || undefined}
      aria-label={tileName(tile, label, value)}
      onClick={() => !off && onToggle(tile)}
    >
      <span className="stat-tile__label">
        {pressed && <CheckIcon />}
        {label}
      </span>
      <span className="stat-tile__value">{value}</span>
      <span className="stat-tile__hint">{hint}</span>
    </button>
  );
}
