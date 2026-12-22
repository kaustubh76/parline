import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { axe } from "jest-axe";
import { describe, expect, it } from "vitest";
import { Providers } from "../../components/Providers";
import { Landing } from "../../pages/Landing";
import { Detector } from "../Detector";
import { Issues } from "../Issues";
import { Statement } from "../Statement";

const wrap = (ui: React.ReactNode) => render(<Providers>{ui}</Providers>);

describe("issues", () => {
  it("flips a card to the issue's real title and fingerprint", async () => {
    wrap(<Issues />);
    const flip = screen.getByRole("button", { name: /Show the issue: Over par/ });
    await userEvent.click(flip);
    expect(flip).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText("[repo-scout/release_lookup] 2.5x par: $0.0045 over par, mostly retries that bought nothing")).toBeInTheDocument();
  });

  it("shows the regression title as a template, never a made-up number", () => {
    wrap(<Issues />);
    expect(screen.getByText(/spend per successful run \+x% in <release>/)).toBeInTheDocument();
  });
});

describe("statement", () => {
  it("prints the real CLI output; Skip shows it all; pairs switch", async () => {
    wrap(<Statement />);
    await userEvent.click(screen.getByRole("button", { name: "Skip" }));
    const out = screen.getByLabelText(/^Statement repo-scout@v1 to repo-scout@v3/);
    expect(out).toHaveTextContent("PARLINE STATEMENT repo-scout repo-scout@v1 → repo-scout@v3"); // whitespace is normalised
    expect(out).toHaveTextContent("spend/success");
    await userEvent.click(screen.getByRole("radio", { name: "v1 → v2" }));
    expect(screen.getByRole("button", { name: "Copy statement command" })).toBeInTheDocument();
    expect(screen.getByText(/--from repo-scout@v1 --to repo-scout@v2/)).toBeInTheDocument();
    expect(screen.getAllByText(/scripted demo · synthetic numbers/).length).toBeGreaterThan(0);
  });
});

describe("detector", () => {
  it("adds the prototype series on request", async () => {
    wrap(<Detector />);
    expect(screen.queryByText(/prototype:/)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("switch", { name: "Compare with the prototype" }));
    expect(screen.getByText(/prototype:/)).toBeInTheDocument();
    expect(screen.getByText("false alarms")).toBeInTheDocument();
  });
});

describe("the whole landing page", () => {
  it("says it is independent of Sentry, and passes axe", async () => {
    const { container } = wrap(<Landing />);
    const footer = await screen.findByRole("contentinfo", {}, { timeout: 20_000 }); // below-the-fold sections mount after first paint
    expect(within(footer).getByText(/not affiliated with or endorsed by Sentry/)).toBeInTheDocument();
    const r = await axe(container, { rules: { "color-contrast": { enabled: false } } });
    expect(r.violations.map((v) => `${v.id}: ${v.help} (${v.nodes.length})`)).toEqual([]);
  }, 30_000);
});
