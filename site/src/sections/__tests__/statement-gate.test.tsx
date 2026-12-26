import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { Providers } from "../../components/Providers";
import { Statement } from "../Statement";

/* The shipped statements may all pass the gate (real data decides). The failing path is
 * pinned here on the first statement, with a gate the CLI rule would give a lower bound of +50%. */
const { STDERR } = vi.hoisted(() => ({
  STDERR: "GATE: spend per success rose by at least +50% (90% lower bound) > +15%",
}));
vi.mock("../../lib/data", async (importOriginal) => {
  const real = await importOriginal<typeof import("../../lib/data")>();
  const [first] = real.DEMO.statement_set.statements;
  const failing = { ...first, gate: { threshold: 0.15, lower: 0.5, exit: 3, stderr: STDERR } };
  return { ...real, DEMO: { ...real.DEMO, statement_set: { ...real.DEMO.statement_set, statements: [failing] } } };
});

describe("statement: a failing gate", () => {
  it("prints the gate line, exits 3 and blocks the deploy", async () => {
    const user = userEvent.setup();
    render(<Providers><Statement /></Providers>);
    await user.click(screen.getByRole("button", { name: "Run in CI" }));
    await user.click(screen.getByRole("button", { name: "Skip" }));
    const out = screen.getByLabelText(/^Statement /);
    expect(out).toHaveTextContent(STDERR);
    expect(out).toHaveTextContent("exit 3");
    expect(screen.getByText("CI failed: parline statement exited 3; deploy blocked.")).toBeInTheDocument();
  });
});
