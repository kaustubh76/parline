import { m } from "motion/react";
import { useState } from "react";
import { Card } from "../components/Card";
import { Section } from "../components/Section";
import { Toggle } from "../components/Toggle";
import { DETECTOR } from "../lib/data";
import { spring } from "../lib/motion";
import "./Detector.css";

const pct = (x: number) => `${(x * 100).toFixed(1)}%`;

export function Detector() {
  const [compare, setCompare] = useState(false);
  return (
    <Section
      id="detector"
      eyebrow="Spend Regression"
      title={<>A detector that <span className="gradient-text">rarely cries wolf.</span></>}
      lede="It fires when the 90% interval of the change in spend per success sits entirely above +15%, Sentry's own endpoint-regression threshold: first at 30 runs of a new release, then every 10. Fewer looks, fewer false alarms. Measured, not tuned on the demo data."
    >
      <Card className="det" spotlight={false}>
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
