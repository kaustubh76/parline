import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { Band } from "../../components/Band";
import { Hint } from "../../components/Hint";
import { Providers } from "../../components/Providers";
import { Section } from "../../components/Section";
import { Sticker } from "../../components/Sticker";
import { DotField } from "../DotField";
import { Marquee } from "../Marquee";
import { MotionToggle, useAmbient } from "../MotionPause";

const wrap = (ui: React.ReactNode) => render(<Providers>{ui}</Providers>);

function AmbientProbe() {
  return <output aria-label="ambient">{useAmbient() ? "running" : "still"}</output>;
}

describe("motion pause (WCAG 2.2.2)", () => {
  it("one button pauses every ambient animation, says so, and is remembered", async () => {
    const user = userEvent.setup();
    const { unmount } = wrap(<><MotionToggle /><AmbientProbe /></>);
    const btn = screen.getByRole("button", { name: "Pause background motion" });
    expect(btn).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByLabelText("ambient")).toHaveTextContent("running");
    expect(document.documentElement.dataset.motion).toBe("running");

    await user.click(btn);
    expect(btn).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByLabelText("ambient")).toHaveTextContent("still");
    expect(document.documentElement.dataset.motion).toBe("paused");

    unmount();
    wrap(<><MotionToggle /><AmbientProbe /></>);
    expect(screen.getByRole("button", { name: "Pause background motion" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByLabelText("ambient")).toHaveTextContent("still");
  });
});

describe("Marquee", () => {
  it("reads its items once: every repeat and the moving twin are hidden", () => {
    wrap(
      <Marquee label="Attributes Parline writes" copies={3}>
        <span>parline.verdict</span>
        <span>parline.outcome</span>
      </Marquee>,
    );
    const group = screen.getByRole("group", { name: "Attributes Parline writes" });
    expect(group).toBeInTheDocument();
    // Every set but the first, and the whole moving twin, is aria-hidden.
    const sets = group.querySelectorAll(".marquee__set");
    expect(sets).toHaveLength(3);
    expect(sets[0]).not.toHaveAttribute("aria-hidden");
    expect(sets[1]).toHaveAttribute("aria-hidden", "true");
    const twin = group.parentElement?.querySelectorAll(".marquee__group")[1];
    expect(twin).toHaveAttribute("aria-hidden", "true");
  });
});

describe("Band and Section", () => {
  it("a band floods to its tone and bites with a decorative edge", () => {
    const { container } = render(<Band tone="pink" edge="wave" aria-label="x"><p>inside</p></Band>);
    const band = container.querySelector("section");
    expect(band).toHaveClass("band", "band--pink", "band--edged");
    expect(container.querySelector(".band__edge--wave")).toHaveAttribute("aria-hidden", "true");
  });

  it("no edge means no edge element", () => {
    const { container } = render(<Band tone="ink"><p>inside</p></Band>);
    expect(container.querySelector(".band__edge")).toBeNull();
  });

  it("a section is a labelled band with an optional hint", () => {
    wrap(
      <Section id="demo" eyebrow="Demo" title="Where did it go?" tone="yellow" edge="zigzag" hint={<Hint>Drag the par line</Hint>}>
        <p>body</p>
      </Section>,
    );
    const region = screen.getByRole("region", { name: "Where did it go?" });
    expect(region).toHaveClass("band--yellow");
    expect(screen.getByText("Drag the par line")).toBeInTheDocument();
  });
});

describe("Sticker and Hint", () => {
  it("a sticker carries its tone and tilt", () => {
    render(<Sticker tone="mint" tilt={5}>on par</Sticker>);
    const el = screen.getByText("on par");
    expect(el).toHaveClass("sticker", "sticker--mint");
    expect(el.style.getPropertyValue("--tilt")).toBe("5deg");
  });

  it("a hint bows out once the thing is done", async () => {
    const { rerender } = wrap(<Hint>Drag the par line</Hint>);
    expect(screen.getByText("Drag the par line")).toBeInTheDocument();
    rerender(<Providers><Hint done>Drag the par line</Hint></Providers>);
    await waitFor(() => expect(screen.queryByText("Drag the par line")).toBeNull());
  });
});

describe("DotField", () => {
  it("is a decorative canvas and survives an environment without a 2D context", () => {
    const { container } = wrap(<div style={{ position: "relative", height: 200 }}><DotField /></div>);
    const canvas = container.querySelector("canvas");
    expect(canvas).toHaveAttribute("aria-hidden", "true");
    expect(canvas).toHaveClass("dotfield");
  });
});
