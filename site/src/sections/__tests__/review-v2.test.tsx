import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { Providers } from "../../components/Providers";
import { ParField } from "../hero/ParField";

const wrap = () => render(<Providers><ParField /></Providers>);

describe("review fixes (v2)", () => {
  it("the par handle's keys move par only: they never inspect or pin a run", async () => {
    const user = userEvent.setup();
    wrap();
    const slider = screen.getByRole("slider", { name: "Par" });
    slider.focus();
    await user.keyboard("{ArrowRight}{End}{Enter}");
    expect(screen.queryByRole("button", { name: "Close run" })).toBeNull(); // nothing pinned
    expect(document.querySelector(".bar--focus")).toBeNull(); // nothing inspected
    expect(slider.getAttribute("aria-valuetext")).not.toMatch(/1\.00 times/); // par did move
  });

  it("opening the same run twice reloads it the second time", async () => {
    const user = userEvent.setup();
    wrap();
    const plot = screen.getByRole("group", { name: /synthetic runs as bars/ });
    plot.focus();
    await user.keyboard("{ArrowRight}{Enter}");
    const open = screen.getByRole("button", { name: "Open in the playground" });
    await user.click(open);
    expect(window.location.hash).toMatch(/^#run=/);
    const spy = vi.spyOn(window, "dispatchEvent");
    await user.click(open); // same hash: no native hashchange, so the page sends one
    expect(spy.mock.calls.some(([e]) => e instanceof HashChangeEvent)).toBe(true);
    spy.mockRestore();
  });
});
