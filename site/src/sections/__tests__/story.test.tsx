import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { axe } from "jest-axe";
import { describe, expect, it } from "vitest";
import { Providers } from "../../components/Providers";
import { heroTrace } from "../../lib/data";
import { demoIssue, isHiddenFailure, spanKind } from "../../lib/trace";
import { SpanStory } from "../SpanStory";
import { XRay } from "../XRay";

const wrap = (ui: React.ReactNode) => render(<Providers>{ui}</Providers>);
const trace = heroTrace();
const agent = trace.spans.find((s) => spanKind(s.op) === "agent");
const tools = trace.spans.filter((s) => spanKind(s.op) === "tool");

describe("demoIssue: the issue rule on the demo run", () => {
  it("raises nothing on a provisional par, and says what a firm par would raise", () => {
    if (!agent) throw new Error("no agent span");
    const i = demoIssue(agent, trace);
    expect(i?.provisional).toBe(true);
    expect(i?.raised).toBeNull();
    expect(i?.withFirmPar?.kind).toBe("over_par");
    expect(i?.withFirmPar?.title).toMatch(/^\[repo-scout\/release_lookup\] 3\.7x par: \$0\.0015 over par, /);
  });
});

describe("X-ray scanner", () => {
  it("is a labelled section whose scanner is a keyboard slider", async () => {
    const user = userEvent.setup();
    wrap(<XRay />);
    expect(screen.getByRole("region", { name: /Sentry sees ok\. Parline sees a 404\./ })).toBeInTheDocument();
    const scanner = screen.getByRole("slider", { name: "Scanner" });
    const start = Number(scanner.getAttribute("aria-valuenow"));
    scanner.focus();
    await user.keyboard("{ArrowLeft}{ArrowLeft}");
    expect(Number(scanner.getAttribute("aria-valuenow"))).toBe(start - 8);
    await user.keyboard("{Home}");
    expect(scanner).toHaveAttribute("aria-valuenow", "0");
    expect(scanner.getAttribute("aria-valuetext")).toMatch(/Sentry alone.*Parline adds/);
    expect(screen.queryByText("Drag the scanner")).toBeNull(); // the hint bows out once used
  });

  it("tells a screen reader what the picture shows: hidden failures and the verdict", () => {
    wrap(<XRay />);
    const hidden = tools.filter(isHiddenFailure).length;
    expect(hidden).toBeGreaterThan(0);
    expect(screen.getByText(new RegExp(`${hidden} of ${tools.length} tool calls returned notfound behind an ok status`))).toBeInTheDocument();
  });

  it("pins the three gaps a cost chart leaves open", () => {
    wrap(<XRay />);
    const list = screen.getByRole("list", { name: "What a cost chart alone leaves open" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(3);
  });

  it("has no axe violations", async () => {
    const { container } = wrap(<XRay />);
    const results = await axe(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
  });
});

describe("Life of a span", () => {
  it("keeps the #how anchor and tells the three stops (still frames on small screens)", () => {
    wrap(<SpanStory />);
    const region = screen.getByRole("region", { name: /One line in sentry_sdk\.init\. Three stops\./ });
    expect(region).toHaveAttribute("id", "how");
    for (const t of ["Your agent emits spans", "Parline judges the run", "Sentry holds the answer"]) {
      expect(screen.getByRole("heading", { name: t })).toBeInTheDocument();
    }
  });

  it("shows the real outcome and attributes, and is honest about the issue", () => {
    wrap(<SpanStory />);
    expect(screen.getAllByText("notfound").length).toBeGreaterThan(0);
    expect(screen.getAllByText("parline.verdict").length).toBeGreaterThan(0);
    expect(screen.getByText(/par is provisional \(1 clean run\), and a provisional par never pages anyone/)).toBeInTheDocument();
    expect(screen.getByText(/^\[repo-scout\/release_lookup\] 3\.7x par/)).toBeInTheDocument();
  });

  it("has no axe violations", async () => {
    const { container } = wrap(<SpanStory />);
    const results = await axe(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
  });
});
