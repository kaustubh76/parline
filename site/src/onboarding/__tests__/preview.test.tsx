import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { Providers } from "../../components/Providers";
import { Start } from "../../pages/Start";

describe("the live span preview", () => {
  it("re-renders the span as the choices change: local hosting writes market-mid costs", async () => {
    const user = userEvent.setup();
    render(<Providers><Start /></Providers>);
    const preview = screen.getByRole("complementary", { name: /Your agent span in Sentry/ });
    expect(within(preview).getByText(/write_cost=billed_only/)).toBeInTheDocument();
    expect(within(preview).getByText(/OpenRouter returns each call's bill/)).toBeInTheDocument();

    await user.click(screen.getByRole("radio", { name: /Local or self-hosted/ }));
    expect(within(preview).getByText(/write_cost=market/)).toBeInTheDocument();
    expect(within(preview).getByText("market_mid_equivalent")).toBeInTheDocument();
    expect(within(preview).getByText(/Over par at ≥ 2\.00× a firm par/)).toBeInTheDocument();
    expect(within(preview).getByRole("button", { name: "Copy Explore query" })).toBeInTheDocument();
  });
});
