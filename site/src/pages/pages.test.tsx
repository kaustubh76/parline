import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Landing } from "./Landing";
import { Start } from "./Start";

describe("pages", () => {
  it("landing renders its headline", () => {
    render(<Landing />);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Parline");
  });

  it("onboarding renders its headline", () => {
    render(<Start />);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Get started");
  });
});
