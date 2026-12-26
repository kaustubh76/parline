import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { axe } from "jest-axe";
import { describe, expect, it } from "vitest";
import { Providers } from "../../components/Providers";
import { Landing } from "../../pages/Landing";
import { Detector } from "../Detector";
import { Issues } from "../Issues";
import { Statement } from "../Statement";
import { DEMO } from "../../lib/data";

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
  const SET = DEMO.statement_set;
  const pairLabel = (r: string) => r.split("@")[1] ?? r;
  const radio = (s: (typeof SET.statements)[number]) => `${pairLabel(s.from)} → ${pairLabel(s.to)}`;

  it("prints each comparison's real CLI output and exits with the CLI's own code", async () => {
    const user = userEvent.setup();
    wrap(<Statement />);
    expect(screen.getAllByText(SET.source.label, { exact: false }).length).toBeGreaterThan(0);
    for (const s of SET.statements) {
      await user.click(screen.getByRole("radio", { name: radio(s) }));
      expect(screen.getByText(new RegExp(`--from ${s.from} --to ${s.to} --fail-above 0\\.15$`))).toBeInTheDocument();
      await user.click(screen.getByRole("button", { name: "Run in CI" }));
      await user.click(screen.getByRole("button", { name: "Skip" }));
      const out = screen.getByLabelText(new RegExp(`^Statement ${s.from} to ${s.to}`));
      expect(out).toHaveTextContent(`PARLINE STATEMENT repo-scout ${s.from} → ${s.to}`); // whitespace is normalised
      expect(out).toHaveTextContent(`exit ${s.gate.exit}`);
      if (s.gate.stderr) expect(out).toHaveTextContent(s.gate.stderr);
      expect(screen.getByText(s.gate.exit === 3 ? "CI failed: parline statement exited 3; deploy blocked." : "CI passed: deployed.")).toBeInTheDocument();
    }
  });

  it("without the gate, every comparison ships", async () => {
    const user = userEvent.setup();
    wrap(<Statement />);
    const s = SET.statements.find((x) => x.gate.exit === 3) ?? SET.statements[0];
    if (!s) throw new Error("demo.json has no statements");
    await user.click(screen.getByRole("radio", { name: radio(s) }));
    await user.click(screen.getByRole("switch", { name: "Gate with --fail-above 0.15" }));
    expect(screen.getByText(new RegExp(`--from ${s.from} --to ${s.to}$`))).toBeInTheDocument(); // no gate flag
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
