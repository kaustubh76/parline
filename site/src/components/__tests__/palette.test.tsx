import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { axe } from "jest-axe";
import { Bell, Gauge } from "lucide-react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Command } from "../../lib/commands";
import { Landing } from "../../pages/Landing";
import { Start } from "../../pages/Start";
import { CommandPalette } from "../CommandPalette";
import { Providers } from "../Providers";

/** Render inside a #root, like the real pages, so the modal can make it inert. */
function mount(ui: React.ReactNode) {
  const root = document.createElement("div");
  root.id = "root";
  document.body.appendChild(root);
  return render(<Providers>{ui}</Providers>, { container: root });
}

afterEach(() => {
  document.getElementById("root")?.remove();
  document.documentElement.removeAttribute("data-theme");
});

const ran: string[] = [];
const COMMANDS: Command[] = [
  { id: "a", group: "Go to", label: "The par line", icon: Gauge, run: () => ran.push("a") },
  { id: "b", group: "Go to", label: "Issues", icon: Bell, run: () => ran.push("b") },
  { id: "c", group: "Do", label: "Run the CI gate", keywords: ["statement"], icon: Bell, run: () => ran.push("c") },
];

describe("command palette", () => {
  it("opens with Ctrl+K and ⌘K, as a modal: dialog semantics, the page behind inert", async () => {
    const user = userEvent.setup();
    mount(<CommandPalette commands={COMMANDS} />);
    await user.keyboard("{Control>}k{/Control}");
    const dialog = await screen.findByRole("dialog", { name: "Command palette" });
    expect(dialog).toHaveAttribute("aria-modal", "true");
    expect(document.getElementById("root")).toHaveAttribute("inert");
    expect(screen.getByRole("combobox", { name: "Type a command or a section" })).toHaveFocus();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(document.getElementById("root")).not.toHaveAttribute("inert");
    await user.keyboard("{Meta>}k{/Meta}");
    expect(await screen.findByRole("dialog", { name: "Command palette" })).toBeInTheDocument();
  });

  it("filters, moves with the arrows, runs with Enter, and gives focus back to its opener", async () => {
    const user = userEvent.setup();
    ran.length = 0;
    mount(<CommandPalette commands={COMMANDS} />);
    const opener = screen.getByRole("button", { name: /Command palette/ });
    await user.click(opener);
    const input = await screen.findByRole("combobox", { name: "Type a command or a section" });
    expect(screen.getAllByRole("option")).toHaveLength(3);
    await user.keyboard("{ArrowDown}");
    const second = screen.getAllByRole("option")[1];
    expect(input.getAttribute("aria-activedescendant")).toBe(second?.id);
    expect(second).toHaveAttribute("aria-selected", "true");
    await user.keyboard("{ArrowUp}{ArrowUp}"); // wraps to the last
    expect(screen.getAllByRole("option")[2]).toHaveAttribute("aria-selected", "true");

    await user.type(input, "stat"); // a keyword
    expect(screen.getAllByRole("option").map((o) => o.textContent)).toEqual(["Run the CI gate"]);
    await user.keyboard("{Enter}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await waitFor(() => expect(ran).toEqual(["c"]));
    await waitFor(() => expect(opener).toHaveFocus());
  });

  it("Escape clears the query first, then closes; nothing matching says so", async () => {
    const user = userEvent.setup();
    mount(<CommandPalette commands={COMMANDS} />);
    await user.click(screen.getByRole("button", { name: /Command palette/ }));
    const input = await screen.findByRole("combobox", { name: "Type a command or a section" });
    await user.type(input, "zzz");
    expect(screen.getByText(/No command matches/)).toBeInTheDocument();
    expect(screen.getByText("No commands match")).toBeInTheDocument(); // the live region
    await user.keyboard("{Escape}");
    expect(input).toHaveValue("");
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("has no axe violations while open", async () => {
    const user = userEvent.setup();
    mount(<CommandPalette commands={COMMANDS} />);
    await user.click(screen.getByRole("button", { name: /Command palette/ }));
    await screen.findByRole("dialog");
    const r = await axe(document.body, { rules: { "color-contrast": { enabled: false } } });
    expect(r.violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
  });
});

describe("the palette on the pages", () => {
  it("landing: loads a preset into the playground, switches the theme, runs the CI gate", async () => {
    const user = userEvent.setup();
    const scroll = vi.spyOn(Element.prototype, "scrollIntoView");
    mount(<Landing />);
    await screen.findByRole("contentinfo", {}, { timeout: 20_000 }); // the rest of the page is in

    const open = async (q: string) => {
      await user.keyboard("{Control>}k{/Control}");
      const input = await screen.findByRole("combobox", { name: "Type a command or a section" });
      await user.type(input, q);
      await user.keyboard("{Enter}");
      await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    };

    await open("retry");
    await waitFor(() => expect(window.location.hash).toMatch(/^#run=/));

    expect(screen.getByRole("button", { name: "Switch to light theme" })).toBeInTheDocument();
    await open("light theme");
    await waitFor(() => expect(document.documentElement.dataset.theme).toBe("light"));
    await waitFor(() => expect(screen.getByRole("button", { name: "Switch to dark theme" })).toBeInTheDocument());

    await open("run the"); // "ci gate" alone also matches the section jump, which ranks first
    const statement = screen.getByRole("region", { name: /Spend per successful run/ });
    await waitFor(() => expect(within(statement).getByRole("button", { name: "Skip" })).toBeInTheDocument());
    scroll.mockRestore();
  }, 30_000);

  it("onboarding: every step is a command, and Start over is one", async () => {
    const user = userEvent.setup();
    mount(<Start />);
    await user.keyboard("{Control>}k{/Control}");
    await screen.findByRole("combobox", { name: "Type a command or a section" });
    const options = screen.getAllByRole("option").map((o) => o.textContent);
    expect(options.filter((t) => t.startsWith("Step "))).toHaveLength(6);
    expect(options.some((t) => t.startsWith("Start over"))).toBe(true);
    expect(options.some((t) => t.startsWith("Back to the overview"))).toBe(true);
  });
});
