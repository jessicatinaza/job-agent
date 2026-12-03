import { LogoMark } from "./LogoMark";
import "./Header.css";

/** Logo, name, and the "Demo data" pill when the API says the demo database is in use.
 *  Search and "Add job" join this row in stage 6. */
export function Header({ demo }: { demo: boolean }) {
  return (
    <header className="header">
      <div className="header__brand">
        <LogoMark />
        <span className="header__name">Pipeline</span>
        {demo && <span className="demo-pill">Demo data</span>}
      </div>
    </header>
  );
}
