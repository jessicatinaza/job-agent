/** 32px accent tile with three ascending bars (DESIGN.md "Logo mark"). Decorative. */
export function LogoMark() {
  return (
    <svg className="logo-mark" viewBox="0 0 32 32" aria-hidden="true" focusable="false">
      <rect className="logo-mark__tile" width="32" height="32" rx="8" />
      <rect className="logo-mark__bar" x="8" y="17" width="4" height="7" rx="1" />
      <rect className="logo-mark__bar" x="14" y="12" width="4" height="12" rx="1" />
      <rect className="logo-mark__bar" x="20" y="7" width="4" height="17" rx="1" />
    </svg>
  );
}
