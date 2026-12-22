import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { Providers } from "../../components/Providers";
import { DEFAULT_STATE, STORAGE_KEY, STORAGE_VERSION } from "../../lib/onboarding";
import { exploreAgentRuns } from "../../lib/sentryLinks";
import { saveState } from "../../lib/storage";
import { Start } from "../../pages/Start";

const renderWizard = () => render(<Providers><Start /></Providers>);
const h1 = () => screen.getByRole("heading", { level: 1 });

describe("code review findings (each reproduced, then fixed)", () => {
  it("1. the skip link keeps the user on their step", async () => {
    const user = userEvent.setup();
    window.location.hash = "#verify";
    renderWizard();
    expect(h1()).toHaveTextContent("See it in Sentry");
    await user.click(screen.getByRole("link", { name: "Skip to the step" }));
    await new Promise((r) => setTimeout(r, 50));
    expect(h1()).toHaveTextContent("See it in Sentry");
  });

  it("2. after Next, focus lands on the new step's heading", async () => {
    const user = userEvent.setup();
    renderWizard();
    await user.click(screen.getByRole("button", { name: /^Next/ }));
    await waitFor(() => expect(screen.getByRole("heading", { level: 1, name: "Install" })).toHaveFocus());
  });

  it("4. the rail cannot jump past a step that is blocked", async () => {
    const user = userEvent.setup();
    saveState(STORAGE_KEY, STORAGE_VERSION, { ...DEFAULT_STATE, reached: 5 });
    window.location.hash = "#init";
    renderWizard();
    await user.clear(screen.getByLabelText("Agent name"));
    await user.click(screen.getByRole("button", { name: /Your stack/ }));
    await screen.findByRole("heading", { level: 1, name: /your stack/ });
    const done = screen.getByRole("button", { name: /^Done/ }); // the step number is aria-hidden
    expect(done).toBeDisabled(); // past a blocked step: not offered at all
    await user.click(done);
    await new Promise((r) => setTimeout(r, 50));
    expect(h1()).not.toHaveTextContent("Done");
  });

  it("4b. a #done link with an invalid setup lands on the first blocked step", () => {
    saveState(STORAGE_KEY, STORAGE_VERSION, { ...DEFAULT_STATE, setup: { ...DEFAULT_STATE.setup, agent: "" } });
    window.location.hash = "#done";
    renderWizard();
    expect(h1()).toHaveTextContent("Initialise");
  });

  it("5. a self-hosted URL without a scheme still links (https assumed)", () => {
    expect(exploreAgentRuns({ org: "acme", host: "sentry.acme.internal", environment: "", period: "24h" }))
      .toBe("https://sentry.acme.internal/organizations/acme/explore/traces/?query=span.op%3Agen_ai.invoke_agent&statsPeriod=24h");
  });
});

describe("accessibility audit findings", () => {
  it("the hosting choice is a radiogroup: one tab stop, arrows move the choice", async () => {
    const user = userEvent.setup();
    renderWizard();
    const openrouter = screen.getByRole("radio", { name: /OpenRouter/ });
    const local = screen.getByRole("radio", { name: /Local or self-hosted/ });
    expect(openrouter).toHaveAttribute("tabindex", "0");
    expect(local).toHaveAttribute("tabindex", "-1");
    openrouter.focus();
    await user.keyboard("{ArrowLeft}");
    expect(local).toHaveAttribute("aria-checked", "true");
    expect(screen.getByText("Recommended write_cost").parentElement).toHaveTextContent("market");
  });
});
