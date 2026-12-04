import { useEffect, useRef, useState } from "react";

import { ANNOUNCE_DELAY_MS, FILTER_TEXT, filterSentence, isFiltering, type TileFilter } from "../filters";
import { useDebounced } from "../useDebounced";
import "./FilterBar.css";

type Props = {
  tile: TileFilter | null; // the tile the loaded list was fetched with, never one still loading
  search: string;
  shown: number; // cards on screen: columns and Closed row
  onClear: () => void;
};

/** The visible bar while filtering, and an always-present live region that announces the
 *  bar's sentence only once it has stopped changing (not on every keystroke). */
export function FilterBar({ tile, search, shown, onClear }: Props) {
  const filtering = isFiltering(tile, search);
  const sentence = filtering ? filterSentence(tile, search, shown) : "";
  const settled = useDebounced(sentence, ANNOUNCE_DELAY_MS);
  const [spoken, setSpoken] = useState("");
  // The previous settled sentence. It starts as the one at mount, so the first render
  // announces nothing, even with a filter already active.
  const previous = useRef(settled);
  useEffect(() => {
    if (settled === previous.current) return; // first render, or nothing changed
    // Non-empty to empty: the filters went away. Otherwise announce the new sentence.
    setSpoken(settled === "" ? FILTER_TEXT.cleared : settled);
    previous.current = settled;
  }, [settled]);

  return (
    <>
      {filtering && (
        <div className="filter-bar">
          <p className="filter-bar__text">{sentence}</p>
          <button type="button" className="button-secondary" onClick={onClear}>
            {FILTER_TEXT.clear}
          </button>
        </div>
      )}
      <p role="status" className="visually-hidden filter-bar__live">
        {spoken}
      </p>
    </>
  );
}
