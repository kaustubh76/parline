import { render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Providers } from "../components/Providers";
import { DEMO } from "../lib/data";
import { FIELD } from "../lib/field";
import { Landing } from "./Landing";
import { Start } from "./Start";

describe("landing", () => {
  it("leads with the product's question and links to onboarding and the playground", () => {
    render(<Providers><Landing /></Providers>);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("What should this agent run have cost?");
    expect(screen.getAllByRole("link", { name: /Start onboarding|Get started/ })[0]).toHaveAttribute("href", "/start/");
    for (const a of screen.getAllByRole("link", { name: /Open the playground/ })) expect(a).toHaveAttribute("href", "#playground");
    expect(screen.getByRole("link", { name: "Skip to content" })).toHaveAttribute("href", "#main");
  });

  it("labels the hero's runs and the traces with where they came from", async () => {
    render(<Providers><Landing /></Providers>);
    expect(screen.getAllByText(FIELD.source.label, { exact: false }).length).toBeGreaterThan(0);
    expect((await screen.findAllByText(DEMO.trace_set.source.label, { exact: false }, { timeout: 20_000 })).length).toBeGreaterThan(0);
  }, 30_000);

  it("the hero's par line is a keyboard slider that re-judges the runs", async () => {
    const { default: userEvent } = await import("@testing-library/user-event");
    const user = userEvent.setup();
    render(<Providers><Landing /></Providers>);
    const slider = screen.getByRole("slider", { name: "Par" });
    const before = slider.getAttribute("aria-valuetext") ?? "";
    expect(before).toMatch(/1\.00 times the median of clean runs/);
    slider.focus();
    await user.keyboard("{PageDown}{PageDown}");
    await waitFor(() => expect(slider.getAttribute("aria-valuetext")).not.toBe(before));
    const over = (t: string | null) => Number(new RegExp(`(\\d+) of ${FIELD.runs.length} runs over par`).exec(t ?? "")?.[1]);
    expect(Number.isNaN(over(before))).toBe(false);
    expect(over(slider.getAttribute("aria-valuetext"))).toBeGreaterThanOrEqual(over(before)); // lower par: never fewer over it
    expect(screen.getByRole("button", { name: "Snap to median" })).toBeInTheDocument();
  });
});

describe("onboarding", () => {
  it("renders its headline", () => {
    render(<Providers><Start /></Providers>);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Get started");
  });
});

describe("deep links", () => {
  it("scrolls to the section named in the hash once the page has rendered", async () => {
    const { vi } = await import("vitest");
    const spy = vi.spyOn(Element.prototype, "scrollIntoView");
    window.location.hash = "#issues";
    render(<Providers><Landing /></Providers>);
    await screen.findByRole("contentinfo", {}, { timeout: 20_000 }); // the deferred sections have mounted
    await waitFor(() => expect(spy).toHaveBeenCalled(), { timeout: 20_000 });
    expect(spy.mock.contexts[0]).toHaveProperty("id", "issues");
    spy.mockRestore();
  }, 30_000);
});
