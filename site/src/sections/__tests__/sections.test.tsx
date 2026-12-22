import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { axe } from "jest-axe";
import { describe, expect, it, vi } from "vitest";
import { Providers } from "../../components/Providers";
import { presetState } from "../../lib/playground";
import { encodeState } from "../../lib/shareState";
import { Playground } from "../Playground";
import { SpanInspector } from "../SpanInspector";

const renderPg = () => render(<Providers><Playground /></Providers>);
const steps = () => within(screen.getByRole("list", { name: /Steps of the run/ })).getAllByRole("listitem");
const step = (i: number) => {
  const s = steps()[i];
  if (!s) throw new Error(`no step ${i}`);
  return s;
};

describe("ledger playground", () => {
  it("opens on the spec's worked example: 1.73× par, the waste turn tagged, no issue below 2×", () => {
    renderPg();
    expect(screen.getAllByText("over par").length).toBeGreaterThan(0);
    expect(screen.getByText("1.73×", { selector: ".sr-only" })).toBeInTheDocument();
    expect(within(step(2)).getByText("waste")).toBeInTheDocument();
    expect(screen.getByText(/below the 2.0× issue threshold/)).toBeInTheDocument();
    expect(screen.getByLabelText("adds up exactly")).toBeInTheDocument();
  });

  it("a retry storm opens the real Over par issue, and a provisional par silences it", async () => {
    renderPg();
    await userEvent.click(screen.getByRole("button", { name: "Retry storm" }));
    expect(screen.getByText("[repo-scout/release_lookup] 2.5x par: $0.0045 over par, mostly retries that bought nothing")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("switch", { name: /Par is provisional/ }));
    expect(screen.queryByText(/2.5x par: \$0.0045/)).not.toBeInTheDocument();
    expect(screen.getByText(/Par is provisional \(fewer than 5 clean runs\)/)).toBeInTheDocument();
  });

  it("a broken path is blind spend: the whole cost, with the blind-spend title", async () => {
    renderPg();
    await userEvent.click(screen.getByRole("button", { name: "Clean run" }));
    await userEvent.click(screen.getByRole("switch", { name: /Path broken/ }));
    expect(screen.getAllByText("blind spend").length).toBeGreaterThan(0);
    expect(screen.getByText("[repo-scout/release_lookup] blind spend: the run failed and $0.0030 bought nothing")).toBeInTheDocument();
  });

  it("editing a tool's outcome recomputes the waste", async () => {
    renderPg();
    expect(within(step(2)).queryByText("waste")).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Outcome of step 2" }), "ok");
    expect(within(step(2)).queryByText("waste")).not.toBeInTheDocument();
  });

  it("adds and removes steps", async () => {
    renderPg();
    const before = steps().length;
    await userEvent.click(screen.getByRole("button", { name: "Add model call" }));
    await userEvent.click(screen.getByRole("button", { name: "Add tool call" }));
    expect(steps().length).toBe(before + 2);
    await userEvent.click(screen.getByRole("button", { name: "Remove step 1" }));
    expect(steps().length).toBe(before + 1);
  });

  it("shares a run as a link that restores it", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });
    Object.defineProperty(window, "isSecureContext", { configurable: true, value: true });
    renderPg();
    await userEvent.click(screen.getByRole("button", { name: "Pricier host" }));
    await userEvent.click(screen.getByRole("button", { name: "Share this run" }));
    const url = String(writeText.mock.calls[0]?.[0]);
    expect(url).toMatch(/#run=[A-Za-z0-9_-]+$/);
    expect(await screen.findByText("Link to this run copied")).toBeInTheDocument();
  });

  it("loads a shared run from the URL, and refuses a mangled one", () => {
    window.location.hash = `#run=${encodeState(presetState("retry-storm"))}`;
    const first = renderPg();
    expect(screen.getByText(/2.5x par: \$0.0045 over par/)).toBeInTheDocument();
    first.unmount();
    window.location.hash = "#run=not-a-run";
    renderPg();
    expect(screen.getByText(/couldn't be read/)).toBeInTheDocument();
    expect(screen.getByText("1.73×", { selector: ".sr-only" })).toBeInTheDocument();
  });

  it("has no axe violations", async () => {
    const { container } = renderPg();
    const r = await axe(container, { rules: { "color-contrast": { enabled: false } } });
    expect(r.violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
  });
});

describe("span inspector", () => {
  const renderSi = () => render(<Providers><SpanInspector /></Providers>);

  it("shows the hidden failure on the tool span and can hide SDK attributes", async () => {
    renderSi();
    expect(screen.getByText(/GitHub said 404; the span says ok/)).toBeInTheDocument();
    expect(screen.getByText("parline.outcome")).toBeInTheDocument();
    expect(screen.getByText("gen_ai.tool.name")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("switch", { name: "Only what Parline adds" }));
    expect(screen.queryByText("gen_ai.tool.name")).not.toBeInTheDocument();
    expect(screen.getByText("parline.outcome")).toBeInTheDocument();
  });

  it("switches to the agent span and its ledger", async () => {
    renderSi();
    await userEvent.click(screen.getByRole("radio", { name: "Agent run" }));
    expect(screen.getByText("parline.over_par.usd")).toBeInTheDocument();
    expect(screen.getByText("parline.dominant")).toBeInTheDocument();
  });

  it("write_cost: billed_only writes nothing without a bill; market writes the host price; a bill is always written", async () => {
    renderSi();
    expect(screen.getByText(/billed_only writes only real bills/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("radio", { name: "market" }));
    expect(screen.getByText("host_price")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("switch", { name: /Provider returned a bill/ }));
    expect(screen.getByText("billed")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("switch", { name: /A cost is already on the span/ }));
    expect(screen.getByText(/never overwrites it/)).toBeInTheDocument();
  });

  it("has no axe violations", async () => {
    const { container } = renderSi();
    const r = await axe(container, { rules: { "color-contrast": { enabled: false } } });
    expect(r.violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
  });
});
