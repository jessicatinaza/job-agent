import { describe, expect, it } from "vitest";

import { BOARD_STATUSES, CLOSED_STATUSES, MOVE_LABEL, STATUS_LABEL, STATUS_ORDER } from "./status";
import statusCss from "./styles/status.css?raw";
import tokensCss from "./styles/tokens.css?raw";

describe("status styling", () => {
  it("lists all eight statuses in DESIGN.md order", () => {
    expect(STATUS_ORDER).toEqual([
      "found", "tailored", "approved", "applied", "interview", "offer", "rejected", "passed",
    ]);
  });

  it("has a move label for every status: 'Move to {Label}', and a verb for passed", () => {
    expect(Object.keys(MOVE_LABEL).sort()).toEqual([...STATUS_ORDER].sort());
    expect(MOVE_LABEL.tailored).toBe("Move to Tailored");
    expect(MOVE_LABEL.passed).toBe("Skip this role");
    expect(Object.values(MOVE_LABEL).filter((label) => /pass/i.test(label))).toEqual([]);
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
