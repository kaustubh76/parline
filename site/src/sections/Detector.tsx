import { Play } from "lucide-react";
import { m, useInView } from "motion/react";
import { useRef, useState } from "react";
import { Button } from "../components/Button";
import { Card } from "../components/Card";
import { Hint } from "../components/Hint";
import { Section } from "../components/Section";
import { Segmented } from "../components/Segmented";
import { Toggle } from "../components/Toggle";
import { DETECTOR } from "../lib/data";
import { spring } from "../lib/motion";
import "./Detector.css";

const pct = (x: number) => `${(x * 100).toFixed(1)}%`;

const TRIALS = 200;

/** A fixed shuffle of the 200 trial slots (seeded LCG), so a replay is the same each time. */
function shuffled(n: number, seed: number): number[] {
  const out = Array.from({ length: n }, (_, i) => i);
  let x = seed;
  for (let i = n - 1; i > 0; i--) {
    x = (x * 1664525 + 1013904223) % 4294967296;
    const j = x % (i + 1);
    [out[i], out[j]] = [out[j] ?? j, out[i] ?? i];
  }
  return out;
}
const ORDER = shuffled(TRIALS, 20261222);

/**
 * "Run 200 releases": the measured fire rate (make sim, 200 trials per scenario) replayed as
 * 200 dots. The count that fires is the measurement; which of the dots fire is drawn only for
 * the picture, and the panel says so.
 */
function Replay({ onPlay }: { onPlay: () => void }) {
  const rows = DETECTOR.rows;
  const [scenario, setScenario] = useState(rows[0]?.scenario ?? "");
  const [run, setRun] = useState(0);
  const ref = useRef<HTMLDivElement>(null);
  const seen = useInView(ref, { once: true, amount: 0.4 });
  const row = rows.find((r) => r.scenario === scenario) ?? rows[0];
  if (!row) return null;
  const fired = Math.round(row.fired_final * TRIALS);
  const firedSet = new Set(ORDER.slice(0, fired));
  const replay = () => {
    setRun((r) => r + 1);
    onPlay();
  };
  return (
    <div className="rep" ref={ref}>
      <div className="rep__bar">
        <Segmented size="sm" scroll label="Scenario" value={scenario} onChange={(v) => { setScenario(v); replay(); }}
          options={rows.map((r) => ({ value: r.scenario, label: r.scenario }))} />
        <Button variant="primary" size="sm" icon={<Play size={14} />} onClick={replay}>Replay 200 trials</Button>
      </div>
      <div key={`${scenario}-${run}`} className={`rep__grid${seen ? " is-playing" : ""}`} aria-hidden="true">
        {Array.from({ length: TRIALS }, (_, i) => (
          <span key={i} className={`rep__dot${firedSet.has(i) ? " is-fired" : ""}`} style={{ animationDelay: `${i * 7}ms` }} />
        ))}
      </div>
      <p className="rep__count" aria-live="polite">
        <b className="tabular">{fired}</b> of {TRIALS} trials fired ({pct(row.fired_final)}) · true change {row.true_change}
        {row.scenario === "none" && <span className="det__tag">false alarms</span>}
      </p>
      <p className="rep__note">A replay of the measured count (make sim, final config). Which dots fire is drawn for the picture; how many is the measurement.</p>
    </div>
  );
}

export function Detector() {
  const [compare, setCompare] = useState(false);
  const [played, setPlayed] = useState(false);
  return (
    <Section
      id="detector"
      eyebrow="Spend Regression"
      title="A detector that rarely cries wolf."
      lede="It fires when the 90% interval of the change in spend per success sits entirely above +15%, Sentry's own endpoint-regression threshold: first at 30 runs of a new release, then every 10. Fewer looks, fewer false alarms. Measured, not tuned on the demo data."
      tone="cream"
      edge="scallop"
      hint={<Hint done={played}>Replay a scenario</Hint>}
    >
      <Card className="det screen" spotlight={false}>
        <Replay onPlay={() => setPlayed(true)} />
        <div className="det__head">
          <ul className="det__legend" aria-label="Legend">
            <li><span className="det__sw det__sw--final" aria-hidden="true" /> final: {DETECTOR.final_config}</li>
            {compare && <li><span className="det__sw det__sw--proto" aria-hidden="true" /> prototype: {DETECTOR.prototype_config}</li>}
          </ul>
          <Toggle checked={compare} onChange={setCompare} label="Compare with the prototype" />
        </div>
        <table className="det__table">
          <caption className="sr-only">How often the detector fired, by true change in spend per success</caption>
          <thead><tr><th scope="col">scenario</th><th scope="col">true change</th><th scope="col">fired</th></tr></thead>
          <tbody>
            {DETECTOR.rows.map((r) => (
              <tr key={r.scenario} className={r.scenario === "none" ? "is-null" : ""}>
                <th scope="row">{r.scenario}{r.scenario === "none" && <span className="det__tag">false alarms</span>}</th>
                <td className="muted">{r.true_change}</td>
                <td>
                  <div className="det__bars">
                    <div className="det__row">
                      <m.span className="det__bar det__bar--final" initial={{ scaleX: 0 }} whileInView={{ scaleX: 1 }} viewport={{ once: true }}
                        style={{ width: `${r.fired_final * 100}%` }} transition={spring.soft} />
                      <span className="det__val tabular">{pct(r.fired_final)}</span>
                    </div>
                    {compare && (
                      <m.div className="det__row" initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: "auto" }} transition={spring.snappy}>
                        <m.span className="det__bar det__bar--proto" initial={{ scaleX: 0 }} animate={{ scaleX: 1 }}
                          style={{ width: `${r.fired_prototype * 100}%` }} transition={spring.soft} />
                        <span className="det__val tabular muted">{pct(r.fired_prototype)}</span>
                      </m.div>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="det__note muted">
          {DETECTOR.setup} Read: false alarms are rare; at 40 runs per release, detection is reliable only for large changes. More runs per release is the remedy.
        </p>
      </Card>
    </Section>
  );
}
