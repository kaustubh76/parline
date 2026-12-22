import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { axe } from "jest-axe";
import { describe, expect, it, vi } from "vitest";
import { Providers } from "../../components/Providers";
import { Start } from "../../pages/Start";

const renderWizard = () => render(<Providers><Start /></Providers>);
const next = () => screen.getByRole("button", { name: /^(Next|Finish)/ });
const heading = () => screen.getByRole("heading", { level: 1 });
const codeOf = (title: string) => screen.getByText(title, { selector: ".code__title" }).closest("figure");

async function noAxeViolations(container: HTMLElement) {
  const r = await axe(container, { rules: { "color-contrast": { enabled: false } } });
  expect(r.violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
}

describe("onboarding wizard", () => {
  // One test on purpose: each step builds on the last. Six axe scans make it slow under a
  // parallel full run (it timed out at the 5 s default), so it gets an explicit budget.
  it("walks all six steps, producing working setup at each", { timeout: 30_000 }, async () => {
    const user = userEvent.setup();
    const { container } = renderWizard();

    // 1. stack: a local model gets the market recommendation
    expect(heading()).toHaveTextContent("Get started: your stack");
    expect(window.location.hash).toBe("#stack");
    await user.click(screen.getByRole("radio", { name: /Local or self-hosted/ }));
    expect(screen.getByText("Recommended write_cost").parentElement).toHaveTextContent("market");
    await user.click(screen.getByRole("radio", { name: "2.x" }));
    expect(screen.getByText(/it needs SDK 3.1\+/)).toBeInTheDocument();
    await noAxeViolations(container);

    // 2. install: the SDK upgrade, and no PyPI claim
    await user.click(next());
    expect(await screen.findByRole("heading", { level: 1, name: "Install" })).toBeInTheDocument();
    expect(window.location.hash).toBe("#install");
    const install = codeOf("terminal");
    expect(install).toHaveTextContent('pip install --upgrade "sentry-sdk>=3.1,<4"');
    expect(install).toHaveTextContent("pip install -e .");
    expect(install).not.toHaveTextContent(/pip install parline\b/);
    await noAxeViolations(container);

    // 3. init: validation blocks Next; the code follows the form
    await user.click(next());
    expect(await screen.findByRole("heading", { level: 1, name: "Initialise" })).toBeInTheDocument();
    expect(codeOf("app.py")).toHaveTextContent('write_cost="market"'); // carried from step 1
    const agent = screen.getByLabelText("Agent name");
    await user.clear(agent);
    expect(screen.getByRole("alert")).toHaveTextContent(/Name the agent/);
    expect(next()).toBeDisabled();
    await user.type(agent, "support-bot");
    expect(next()).toBeEnabled();
    await user.click(screen.getByRole("switch", { name: /Blind-spend issues/ }));
    expect(codeOf("app.py")).toHaveTextContent("blind_spend_issues=False");
    await user.type(screen.getByLabelText("Evidence tools (optional)"), "lookup_order{Enter}");
    expect(codeOf("app.py")).toHaveTextContent('evidence={"support-bot": {"lookup_order"}}');
    await noAxeViolations(container);

    // 4. label: tasks drive the run label
    await user.click(next());
    expect(await screen.findByRole("heading", { level: 1, name: "Label your runs" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Remove default" }));
    expect(next()).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "+ release_lookup" }));
    expect(next()).toBeEnabled();
    expect(screen.getByText(/run · release_lookup/)).toBeInTheDocument();
    expect(codeOf("run · release_lookup")).toHaveTextContent('"parline.task": "release_lookup"');
    await noAxeViolations(container);

    // 5. verify: links stay disabled until there is an org, then point into it
    await user.click(next());
    expect(await screen.findByRole("heading", { level: 1, name: "See it in Sentry" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Open Explore/ })).toBeDisabled();
    await user.type(screen.getByLabelText("Sentry organization slug"), "acme");
    const explore = screen.getByRole("link", { name: /Open Explore/ });
    expect(explore).toHaveAttribute("href", "https://acme.sentry.io/explore/traces/?query=span.op%3Agen_ai.invoke_agent&statsPeriod=24h&environment=production");
    expect(explore).toHaveAttribute("target", "_blank");
    await user.click(screen.getByRole("checkbox", { name: /Tool spans carry parline.outcome/ }));
    expect(screen.getByRole("checkbox", { name: /Tool spans carry parline.outcome/ })).toHaveAttribute("aria-checked", "true");
    await noAxeViolations(container);

    // 6. done: the summary and a real download
    const createObjectURL = vi.fn(() => "blob:parline");
    Object.defineProperty(URL, "createObjectURL", { configurable: true, value: createObjectURL });
    Object.defineProperty(URL, "revokeObjectURL", { configurable: true, value: vi.fn() });
    await user.click(next());
    expect(await screen.findByRole("heading", { level: 1, name: "Done" })).toBeInTheDocument();
    const summary = screen.getByText("agent").closest("dl");
    expect(summary).not.toBeNull();
    if (summary) expect(within(summary).getByText("support-bot")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Download parline_setup.py" }));
    expect(createObjectURL).toHaveBeenCalledOnce();
    expect(await screen.findByText("parline_setup.py downloaded")).toBeInTheDocument();
    await noAxeViolations(container);
  });

  it("keeps progress across a reload and lets the rail jump back", async () => {
    const user = userEvent.setup();
    const first = renderWizard();
    await user.click(screen.getByRole("radio", { name: /Local or self-hosted/ }));
    await user.click(next());
    await screen.findByRole("heading", { level: 1, name: "Install" });
    first.unmount();

    renderWizard();
    expect(heading()).toHaveTextContent("Install"); // the hash kept the step
    await user.click(screen.getByRole("button", { name: /Your stack/ }));
    expect(await screen.findByRole("radio", { name: /Local or self-hosted/ })).toHaveAttribute("aria-checked", "true");
  });

  it("starts over on request", async () => {
    const user = userEvent.setup();
    renderWizard();
    await user.click(screen.getByRole("radio", { name: /Local or self-hosted/ }));
    await user.click(screen.getByRole("button", { name: "Start over" }));
    expect(screen.getByRole("radio", { name: /OpenRouter/ })).toHaveAttribute("aria-checked", "true");
  });
});
