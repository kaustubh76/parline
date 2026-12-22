import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { axe } from "jest-axe";
import { describe, expect, it } from "vitest";
import { Providers } from "../../components/Providers";
import { DETECTOR } from "../../lib/data";
import { Detector } from "../Detector";
import { Guarantees } from "../Guarantees";
import { MarketMarks } from "../MarketMarks";
import { PAD, padPosition, padTokens } from "../market/TokenPad";

const wrap = (ui: React.ReactNode) => render(<Providers>{ui}</Providers>);

describe("token pad", () => {
  it("maps the pad's corners to the sliders' ends and round-trips a point", () => {
    expect(padTokens(0, 1)).toEqual({ tin: PAD.inMin, tout: PAD.outMin });
    expect(padTokens(1, 0)).toEqual({ tin: PAD.inMax, tout: PAD.outMax });
    const p = padPosition(2400, 180);
    const back = padTokens(p.x, p.y);
    expect(Math.abs(back.tin - 2400)).toBeLessThanOrEqual(100);
    expect(Math.abs(back.tout - 180)).toBeLessThanOrEqual(2);
  });

  it("keeps the two sliders as the accessible way in", () => {
    wrap(<MarketMarks />);
    expect(screen.getByRole("slider", { name: /Input tokens/ })).toBeInTheDocument();
    expect(screen.getByRole("slider", { name: /Output tokens/ })).toBeInTheDocument();
  });
});

describe("detector replay", () => {
  it("fires exactly the measured share of 200 trials, per scenario", async () => {
    const user = userEvent.setup();
    wrap(<Detector />);
    for (const row of DETECTOR.rows) {
      await user.click(screen.getByRole("radio", { name: row.scenario }));
      const fired = Math.round(row.fired_final * 200);
      expect(screen.getByText(`${fired}`, { selector: "b" })).toBeInTheDocument();
      expect(document.querySelectorAll(".rep__dot.is-fired")).toHaveLength(fired);
    }
    expect(screen.getByText(/Which dots fire is drawn for the picture; how many is the measurement/)).toBeInTheDocument();
  });
});

describe("try to break it", () => {
  it("each way of breaking the hook cites the test that proves the outcome", async () => {
    const user = userEvent.setup();
    wrap(<Guarantees />);
    await user.click(screen.getByRole("button", { name: /Flood it with traces/ }));
    expect(screen.getByRole("button", { name: /Flood it with traces/ })).toHaveAttribute("aria-pressed", "true");
    expect(await screen.findByText("tests/integration/test_hook.py::test_memory_is_bounded")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Throw inside the hook/ }));
    expect(await screen.findByText("tests/integration/test_hook_more.py::test_internal_failure_leaves_the_span_exactly_as_it_arrived")).toBeInTheDocument();
    expect(screen.getByText(/the span leaves exactly as it arrived/)).toBeInTheDocument();
    expect(screen.getByText("Limits, stated plainly")).toBeInTheDocument();
  });

  it("has no axe violations", async () => {
    const { container } = wrap(<Guarantees />);
    const r = await axe(container, { rules: { "color-contrast": { enabled: false } } });
    expect(r.violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
  });
});
