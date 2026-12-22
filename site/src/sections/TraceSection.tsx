import { Card } from "../components/Card";
import { Section } from "../components/Section";
import { DEMO, heroTrace } from "../lib/data";
import { TraceStream } from "./TraceStream";

/** The demo trace, Sentry alone vs with Parline. (Step 3 turns this into the X-ray scanner.) */
export function TraceSection() {
  return (
    <Section
      id="trace"
      eyebrow="Sentry alone vs + Parline"
      title={<>Sentry sees <span className="gradient-text">ok</span>. Parline sees a 404.</>}
      lede="The same trace, as Sentry stores it and as Parline judges it."
      tone="pink"
      edge="wave"
    >
      <Card className="screen" padded={false}>
        <TraceStream trace={heroTrace()} source={DEMO.trace_set.source} />
      </Card>
    </Section>
  );
}
