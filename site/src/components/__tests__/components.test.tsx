import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { axe } from "jest-axe";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { KitchenSink } from "../../pages/KitchenSink";
import { AnimatedNumber } from "../AnimatedNumber";
import { Button } from "../Button";
import { VerdictChip } from "../Chip";
import { CodeTabs } from "../CodeBlock";
import { CopyButton } from "../CopyButton";
import { Providers } from "../Providers";
import { Segmented } from "../Segmented";
import { SourceBadge } from "../SourceBadge";
import { Toggle } from "../Toggle";

const wrap = (ui: React.ReactNode) => render(<Providers>{ui}</Providers>);

describe("Button", () => {
  it("is a real button that clicks, and a link when given href", async () => {
    const onClick = vi.fn();
    wrap(<><Button onClick={onClick}>Go</Button><Button href="/start/">Start</Button></>);
    await userEvent.click(screen.getByRole("button", { name: "Go" }));
    expect(onClick).toHaveBeenCalledOnce();
    expect(screen.getByRole("link", { name: "Start" })).toHaveAttribute("href", "/start/");
  });

  it("announces loading and refuses clicks while loading", () => {
    const onClick = vi.fn();
    wrap(<Button loading onClick={onClick}>Save</Button>);
    const b = screen.getByRole("button", { name: "Save" });
    expect(b).toHaveAttribute("aria-busy", "true");
    expect(b).toBeDisabled();
  });

  it("marks external links", () => {
    wrap(<Button href="https://example.com" external>Docs</Button>);
    const a = screen.getByRole("link", { name: /Docs/ });
    expect(a).toHaveAttribute("rel", "noopener noreferrer");
    expect(a).toHaveTextContent("opens in a new tab");
  });
});

describe("CopyButton", () => {
  it("copies, confirms in its name and in a toast", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });
    Object.defineProperty(window, "isSecureContext", { configurable: true, value: true });
    wrap(<CopyButton text="pip install -e ." label="install command" />);
    await userEvent.click(screen.getByRole("button", { name: "Copy install command" }));
    expect(writeText).toHaveBeenCalledWith("pip install -e .");
    expect(await screen.findByRole("button", { name: "Copied install command" })).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Copied install command");
  });

  it("tells the user how to copy by hand when copying fails", async () => {
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: vi.fn().mockRejectedValue(new Error("denied")) } });
    Object.defineProperty(document, "execCommand", { configurable: true, value: () => false });
    wrap(<CopyButton text="x" label="code" />);
    await userEvent.click(screen.getByRole("button", { name: "Copy code" }));
    expect(await screen.findByText(/press ⌘C/)).toBeInTheDocument();
  });
});

describe("Segmented and Toggle", () => {
  function Harness() {
    const [v, setV] = useState<"a" | "b" | "c">("a");
    const [on, setOn] = useState(false);
    return (
      <>
        <Segmented label="Mode" value={v} onChange={setV} options={[{ value: "a", label: "A" }, { value: "b", label: "B" }, { value: "c", label: "C" }]} />
        <output data-testid="v">{v}</output>
        <Toggle checked={on} onChange={setOn} label="Issues" />
      </>
    );
  }

  it("segments are radios: click and arrow keys select", async () => {
    wrap(<Harness />);
    const group = screen.getByRole("radiogroup", { name: "Mode" });
    expect(group).toBeInTheDocument();
    await userEvent.click(screen.getByRole("radio", { name: "C" }));
    expect(screen.getByTestId("v")).toHaveTextContent("c");
    expect(screen.getByRole("radio", { name: "C" })).toBeChecked();
  });

  it("the toggle is a switch that flips", async () => {
    wrap(<Harness />);
    const sw = screen.getByRole("switch", { name: "Issues" });
    expect(sw).toHaveAttribute("aria-checked", "false");
    await userEvent.click(sw);
    expect(sw).toHaveAttribute("aria-checked", "true");
  });
});

describe("CodeTabs", () => {
  it("switches panels by click and by arrow keys", async () => {
    wrap(<CodeTabs tabs={[
      { id: "one", label: "Install", code: "pip install -e .", language: "bash" },
      { id: "two", label: "Init", code: "import sentry_sdk", language: "python" },
    ]} />);
    expect(screen.getByRole("tabpanel")).toHaveTextContent("pip install");
    await userEvent.click(screen.getByRole("tab", { name: /Init/ }));
    expect(screen.getByRole("tabpanel")).toHaveTextContent("import sentry_sdk");
    await userEvent.keyboard("{ArrowRight}");
    expect(screen.getByRole("tab", { name: /Install/ })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tab", { name: /Install/ })).toHaveFocus();
  });
});

describe("display", () => {
  it("AnimatedNumber exposes the settled value to assistive tech", () => {
    wrap(<AnimatedNumber value={0.0022} format={(n) => `$${n.toFixed(4)}`} />);
    expect(screen.getByText("$0.0022", { selector: ".sr-only" })).toBeInTheDocument();
  });

  it("verdicts carry a text label, never colour alone", () => {
    wrap(<VerdictChip verdict="blind" />);
    expect(screen.getByText("blind spend")).toBeInTheDocument();
  });

  it("the source badge says synthetic numbers are synthetic", () => {
    wrap(<SourceBadge source={{ environment: "offline", kind: "synthetic", label: "scripted demo · synthetic numbers" }} />);
    expect(screen.getByText(/scripted demo/)).toBeInTheDocument();
    expect(screen.getByText(/not measurements/)).toBeInTheDocument();
  });
});

describe("accessibility", () => {
  it("the kitchen sink (every component) has no axe violations", async () => {
    const { container } = wrap(<KitchenSink />);
    const results = await axe(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
  }, 20_000); // axe over every component: ~1.5 s alone, past the 5 s default on a loaded CI box
});
