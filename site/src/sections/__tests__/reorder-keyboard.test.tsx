import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { Providers } from "../../components/Providers";
import { Playground } from "../Playground";

const items = () => within(screen.getByRole("list", { name: /Steps of the run/ })).getAllByRole("listitem");

describe("playground steps reorder from the keyboard (Motion's Reorder: Space, arrows, Esc)", () => {
  it("Space grabs, ArrowUp moves, Space drops", async () => {
    const user = userEvent.setup();
    render(<Providers><Playground /></Providers>);
    const before = items().map((li) => li.getAttribute("aria-label"));
    const second = items()[1];
    expect(second).toBeDefined();
    if (!second) return;
    expect(second.tabIndex).toBeGreaterThanOrEqual(-1);
    second.focus();
    expect(second).toHaveFocus();
    await user.keyboard(" ");
    await user.keyboard("{ArrowUp}");
    await user.keyboard(" ");
    const after = items().map((li) => li.getAttribute("aria-label"));
    expect(after).not.toEqual(before);
    expect(after[0]).toMatch(/tool call get_latest_release/);
  });
});
