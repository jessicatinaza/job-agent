import { describe, expect, it } from "vitest";

import { BOARD_STATUSES, CLOSED_STATUSES, STATUS_LABEL, STATUS_ORDER } from "./status";
import statusCss from "./styles/status.css?raw";
import tokensCss from "./styles/tokens.css?raw";

describe("status styling", () => {
  it("lists all eight statuses in DESIGN.md order", () => {
    expect(STATUS_ORDER).toEqual([
      "found", "tailored", "approved", "applied", "interview", "offer", "rejected", "passed",
    ]);
  });

  it("splits every status between the board and the Closed row, once each", () => {
    expect([...BOARD_STATUSES, ...CLOSED_STATUSES].sort()).toEqual([...STATUS_ORDER].sort());
    expect(BOARD_STATUSES).toEqual(["found", "tailored", "approved", "applied", "interview", "offer"]);
  });

  it.each(STATUS_ORDER)("%s has a label, a color token and a CSS rule", (status) => {
    expect(STATUS_LABEL[status]).toMatch(/^[A-Z]/);
    expect(tokensCss).toMatch(new RegExp(`--status-${status}:\\s*#[0-9a-f]{6};`));
    expect(statusCss).toContain(`[data-status="${status}"] { --status-color: var(--status-${status}); }`);
  });
});
