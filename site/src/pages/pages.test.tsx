import { render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Providers } from "../components/Providers";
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

  it("labels the hero trace's numbers as synthetic", () => {
    render(<Providers><Landing /></Providers>);
    expect(screen.getAllByText(/scripted demo · synthetic numbers/).length).toBeGreaterThan(0);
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
    await screen.findByRole("contentinfo", {}, { timeout: 5000 }); // the deferred sections have mounted
    await waitFor(() => expect(spy).toHaveBeenCalled(), { timeout: 5000 });
    expect(spy.mock.contexts[0]).toHaveProperty("id", "issues");
    spy.mockRestore();
  });
});
