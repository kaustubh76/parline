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
  it("is a deck: Next brings Over par to the top, and turning it shows the real title", async () => {
    const user = userEvent.setup();
    wrap(<Issues />);
    expect(screen.getByText("1")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Next" }));
    const flip = screen.getByRole("button", { name: /Show the issue: Over par/ });
    await user.click(flip);
    expect(flip).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText("[repo-scout/release_lookup] 2.5x par: $0.0045 over par, mostly retries that bought nothing")).toBeInTheDocument();
    // only the top card is live: the others are inert, so their flip buttons are out of reach
    expect(screen.queryByRole("button", { name: /Show the issue: Blind spend/ })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Previous" }));
    expect(screen.getByRole("button", { name: /Show the issue: Blind spend/ })).toHaveAttribute("aria-pressed", "false");
  });

  it("shows the regression title as a template, never a made-up number", () => {
    wrap(<Issues />);
    expect(screen.getByText(/spend per successful run \+x% in <release>/)).toBeInTheDocument();
  });
});

describe("statement: run it in CI", () => {
  it("prints the real CLI output, and a pricier release fails the gate with exit 3", async () => {
    const user = userEvent.setup();
    wrap(<Statement />);
    await user.click(screen.getByRole("button", { name: "Run in CI" }));
    await user.click(screen.getByRole("button", { name: "Skip" }));
    const out = screen.getByLabelText(/^Statement repo-scout@v1 to repo-scout@v2/);
    expect(out).toHaveTextContent("PARLINE STATEMENT repo-scout repo-scout@v1 → repo-scout@v2"); // whitespace is normalised
    expect(out).toHaveTextContent("GATE: spend per success rose by at least +112% (90% lower bound) > +15%");
    expect(out).toHaveTextContent("exit 3");
    expect(screen.getByText("CI failed: parline statement exited 3; deploy blocked.")).toBeInTheDocument();
    expect(screen.getByText(/--from repo-scout@v1 --to repo-scout@v2 --fail-above 0\.15$/)).toBeInTheDocument();
    expect(screen.getAllByText(/scripted demo · synthetic numbers/).length).toBeGreaterThan(0);
  });

  it("a cheaper release passes, and without the gate even the pricier one ships", async () => {
    const user = userEvent.setup();
    wrap(<Statement />);
    await user.click(screen.getByRole("radio", { name: "v1 → v3" }));
    await user.click(screen.getByRole("button", { name: "Run in CI" }));
    await user.click(screen.getByRole("button", { name: "Skip" }));
    expect(screen.getByLabelText(/^Statement repo-scout@v1 to repo-scout@v3/)).toHaveTextContent("exit 0");
    expect(screen.getByText("CI passed: deployed.")).toBeInTheDocument();

    await user.click(screen.getByRole("radio", { name: "v1 → v2" }));
    await user.click(screen.getByRole("switch", { name: "Gate with --fail-above 0.15" }));
    expect(screen.getByText(/--from repo-scout@v1 --to repo-scout@v2$/)).toBeInTheDocument(); // no gate flag
    await user.click(screen.getByRole("button", { name: "Run in CI" }));
    await user.click(screen.getByRole("button", { name: "Skip" }));
    expect(screen.getByText("CI passed: deployed.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Copy statement command" })).toBeInTheDocument();
  });
});

describe("detector", () => {
  it("adds the prototype series on request", async () => {
    wrap(<Detector />);
    expect(screen.queryByText(/prototype:/)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("switch", { name: "Compare with the prototype" }));
    expect(screen.getByText(/prototype:/)).toBeInTheDocument();
    expect(screen.getAllByText("false alarms").length).toBeGreaterThan(0); // the table and the replay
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
