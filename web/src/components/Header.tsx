import type { KeyboardEvent, Ref } from "react";

import { FILTER_TEXT } from "../filters";
import { PlusIcon } from "./icons";
import { LogoMark } from "./LogoMark";
import "./Header.css";

type Props = {
  demo: boolean;
  dbName?: string | null; // from GET /api/session; null until it has loaded
  onAddJob: () => void;
  addDisabled?: boolean; // until the pipeline has loaded
  addButtonRef?: Ref<HTMLButtonElement>; // App returns focus here when the form closes
  search: string;
  onSearchChange: (search: string) => void;
  searchRef?: Ref<HTMLInputElement>; // "Clear filters" puts focus here
};

/** Logo, name, the "Demo data" pill when the API says so, search, and "Add job". */
export function Header({ demo, dbName = null, onAddJob, addDisabled = false, addButtonRef, search, onSearchChange, searchRef }: Props) {
  const shownDb = dbName === null ? "" : fileName(dbName); // "" shows nothing, never "Database: "
  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key === "Escape" && search !== "") {
      event.preventDefault();
      onSearchChange(""); // the same in every browser; focus stays in the field
    }
  };
  return (
    <header className="header">
      <div className="header__brand">
        <LogoMark />
        <span className="header__name">Pipeline</span>
        {demo && <span className="demo-pill">Demo data</span>}
        {shownDb && (
          <span className="header__db">
            <span className="visually-hidden">Database: </span>
            {shownDb}
          </span>
        )}
      </div>
      <div className="header__search">
        <label htmlFor="search" className="visually-hidden">
          {FILTER_TEXT.searchLabel}
        </label>
        <input
          id="search"
          ref={searchRef}
          type="search"
          className="search-input"
          placeholder={FILTER_TEXT.searchPlaceholder}
          value={search}
          onChange={(e) => onSearchChange(e.target.value)}
          onKeyDown={onKeyDown}
        />
      </div>
      <button
        ref={addButtonRef}
        type="button"
        className="button-primary header__add"
        onClick={onAddJob}
        disabled={addDisabled}
      >
        <PlusIcon />
        Add job
      </button>
    </header>
  );
}

/** Only the last part of a path. The API already sends just the file name; this makes sure a
 *  folder path (which can include a person's name) never reaches the page, or a screenshot. */
function fileName(name: string): string {
  return name.split(/[\\/]/).pop()!;
}
