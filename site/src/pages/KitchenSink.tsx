import { ArrowRight, Play } from "lucide-react";
import { useState } from "react";
import { AnimatedNumber } from "../components/AnimatedNumber";
import { Button } from "../components/Button";
import { Band, type BandTone } from "../components/Band";
import { Card } from "../components/Card";
import { CauseTag, Chip, VerdictChip } from "../components/Chip";
import { CodeBlock, CodeTabs } from "../components/CodeBlock";
import { CopyButton } from "../components/CopyButton";
import { Hint } from "../components/Hint";
import { Logo } from "../components/Logo";
import { Section } from "../components/Section";
import { Segmented } from "../components/Segmented";
import { SourceBadge } from "../components/SourceBadge";
import { Sticker } from "../components/Sticker";
import { ThemeToggle } from "../components/ThemeToggle";
import { Toggle } from "../components/Toggle";
import { DEMO } from "../lib/data";
import { COMPONENTS, type Verdict } from "../lib/ledger";
import { money } from "../lib/money";
import { DEFAULT_SETUP, initSnippet } from "../lib/snippet";
import type { WriteCostMode } from "../lib/writeCost";
import { DotField } from "../motion/DotField";
import { Marquee } from "../motion/Marquee";
import { MotionToggle } from "../motion/MotionPause";

const VERDICTS: Verdict[] = ["on_par", "over_par", "far_over_par", "blind", "no_par_yet", "unpriced"];
const TONES: BandTone[] = ["ink", "violet", "pink", "yellow", "mint", "orange", "cream"];
const EDGES = ["wave", "zigzag", "scallop"] as const;

/** Every component in every state, for visual review. Dev server only (not a build input). */
export function KitchenSink() {
  const [mode, setMode] = useState<WriteCostMode>("billed_only");
  const [on, setOn] = useState(true);
  const [n, setN] = useState(0.0022);
  const [ratio, setRatio] = useState(2.0);
  return (
    <main id="main">
      <div className="container" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", paddingBlock: 24 }}>
        <Logo />
        <div style={{ display: "flex", gap: 12 }}>
          <MotionToggle />
          <ThemeToggle />
        </div>
      </div>
      <Section id="ks" eyebrow="Kitchen sink" title="Every component, every state" lede="Dev only. Toggle the theme to review both palettes.">
        <div style={{ display: "grid", gap: 32 }}>
          <Card>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 12, alignItems: "center" }}>
              <Button variant="primary" size="lg" magnetic iconRight={<ArrowRight size={18} />}>Start onboarding</Button>
              <Button variant="secondary" icon={<Play size={16} />}>Replay</Button>
              <Button variant="ghost">Ghost</Button>
              <Button variant="secondary" loading>Saving</Button>
              <Button variant="secondary" disabled>Disabled</Button>
              <Button variant="secondary" size="sm" href="#ks">Link button</Button>
              <CopyButton text="pip install -e ." label="install command" showText />
            </div>
          </Card>
          <Card>
            <div style={{ display: "grid", gap: 16 }}>
              <Segmented label="write_cost" value={mode} onChange={setMode}
                options={[{ value: "never", label: "never" }, { value: "billed_only", label: "billed_only" }, { value: "market", label: "market" }]} />
              <Toggle checked={on} onChange={setOn} label="Blind-spend issues" description="Open an issue when a failed run spent money." />
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                {VERDICTS.map((v) => <VerdictChip key={v} verdict={v} />)}
              </div>
              <div style={{ display: "flex", gap: 16, flexWrap: "wrap" }}>
                {COMPONENTS.map((c) => <CauseTag key={c} cause={c} />)}
              </div>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                <Chip onRemove={() => undefined} removeLabel="Remove release_lookup">release_lookup</Chip>
                <Chip tone="accent">get_latest_release</Chip>
                <SourceBadge source={DEMO.trace_set.source} />
                <SourceBadge source={{ environment: "challenge", kind: "real", label: "collection · real runs", runs: 120 }} />
              </div>
              <div style={{ display: "flex", gap: 16, alignItems: "center", fontSize: 32, fontFamily: "var(--font-display)" }}>
                <AnimatedNumber value={n} format={money} />
                <AnimatedNumber value={ratio} format={(x) => `${x.toFixed(2)}×`} />
                <Button size="sm" onClick={() => { setN(Math.random() / 100); setRatio(1 + Math.random() * 3); }}>Shuffle</Button>
              </div>
            </div>
          </Card>
          <CodeTabs tabs={[
            { id: "install", label: "Install", code: "cd parline\npip install -e .", language: "bash" },
            { id: "init", label: "Initialise", code: initSnippet(DEFAULT_SETUP), language: "python", title: "app.py" },
          ]} />
          <CodeBlock code={initSnippet({ ...DEFAULT_SETUP, writeCost: mode, blindSpendIssues: on })} language="python" title="live.py" flashChanges />
        </div>
      </Section>
      <Band tone="violet" edge="wave">
        <Marquee label="Attributes Parline writes">
          {["parline.verdict: over_par", "parline.outcome: notfound", "parline.over_par.usd", "parline.efficiency", "parline.dominant: waste"].map((t) => (
            <Sticker key={t} tone="paper" tilt={0}>{t}</Sticker>
          ))}
        </Marquee>
      </Band>
      {TONES.map((tone, i) => (
        <Band key={tone} tone={tone} edge={EDGES[i % EDGES.length]} style={{ paddingBlock: 56 }}>
          {tone === "ink" && <DotField />}
          <div className="container" style={{ position: "relative", display: "grid", gap: 20 }}>
            <h2 style={{ fontSize: "var(--text-3xl)" }}>Band: {tone} <span className="gradient-text">above par</span></h2>
            <p className="muted" style={{ maxWidth: "60ch" }}>Muted text on {tone}. Every pair here is measured in tokens.css.</p>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 16, alignItems: "center" }}>
              <Button variant="primary" iconRight={<ArrowRight size={16} />}>Primary</Button>
              <Button variant="secondary">Secondary</Button>
              <Button variant="ghost">Ghost</Button>
              <button type="button" className="icon-btn" aria-label="Icon button"><Play size={16} aria-hidden="true" /></button>
              <Sticker tone="yellow">over par</Sticker>
              <Sticker tone="pink" tilt={4}>waste</Sticker>
              <Sticker tone="mint" tilt={-6}>on par</Sticker>
              <Sticker tone="violet" tilt={2}>detour</Sticker>
              <Hint>Drag the par line</Hint>
            </div>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(240px, 1fr))", gap: 24 }}>
              <Card><strong>Card</strong><p className="muted">Surface follows the band.</p></Card>
              <Card className="card--alt"><strong>Alt shadow</strong><p className="muted">tactile-alt</p></Card>
              <Card className="screen"><strong>Screen</strong><p className="muted">Always dark: charts live here.</p>
                <div style={{ display: "flex", gap: 12, flexWrap: "wrap", marginTop: 8 }}>{COMPONENTS.map((c) => <CauseTag key={c} cause={c} />)}</div>
              </Card>
            </div>
          </div>
        </Band>
      ))}
    </main>
  );
}
