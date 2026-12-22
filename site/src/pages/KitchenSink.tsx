import { ArrowRight, Play } from "lucide-react";
import { useState } from "react";
import { AnimatedNumber } from "../components/AnimatedNumber";
import { Button } from "../components/Button";
import { Card } from "../components/Card";
import { CauseTag, Chip, VerdictChip } from "../components/Chip";
import { CodeBlock, CodeTabs } from "../components/CodeBlock";
import { CopyButton } from "../components/CopyButton";
import { Logo } from "../components/Logo";
import { Section } from "../components/Section";
import { Segmented } from "../components/Segmented";
import { SourceBadge } from "../components/SourceBadge";
import { ThemeToggle } from "../components/ThemeToggle";
import { Toggle } from "../components/Toggle";
import { DEMO } from "../lib/data";
import { COMPONENTS, type Verdict } from "../lib/ledger";
import { money } from "../lib/money";
import { DEFAULT_SETUP, initSnippet } from "../lib/snippet";
import type { WriteCostMode } from "../lib/writeCost";

const VERDICTS: Verdict[] = ["on_par", "over_par", "far_over_par", "blind", "no_par_yet", "unpriced"];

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
        <ThemeToggle />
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
    </main>
  );
}
