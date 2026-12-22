import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Providers } from "../components/Providers";
import { Landing } from "./Landing";
import { Start } from "./Start";

describe("landing", () => {
  it("leads with the product's question and links to onboarding and the playground", () => {
    render(<Providers><Landing /></Providers>);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("What should this agent run have cost?");
    expect(screen.getAllByRole("link", { name: /Start onboarding|Get started/ })[0]).toHaveAttribute("href", "/start/");
    expect(screen.getByRole("link", { name: /Open the playground/ })).toHaveAttribute("href", "#playground");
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
