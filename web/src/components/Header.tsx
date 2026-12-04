import type { Ref } from "react";

import { PlusIcon } from "./icons";
import { LogoMark } from "./LogoMark";
import "./Header.css";

type Props = {
  demo: boolean;
  onAddJob: () => void;
  addDisabled?: boolean; // until the pipeline has loaded
  addButtonRef?: Ref<HTMLButtonElement>; // App returns focus here when the form closes
};

/** Logo, name, the "Demo data" pill when the API says so, and "Add job". Search joins in 6b. */
export function Header({ demo, onAddJob, addDisabled = false, addButtonRef }: Props) {
  return (
    <header className="header">
      <div className="header__brand">
        <LogoMark />
        <span className="header__name">Pipeline</span>
        {demo && <span className="demo-pill">Demo data</span>}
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
