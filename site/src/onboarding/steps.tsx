import { ArrowUpRight, Bot, Check, Cloud, Download, HardDrive, Route, Sparkles } from "lucide-react";
import { m, useReducedMotion } from "motion/react";
import type { ReactNode } from "react";
import { Button } from "../components/Button";
import { ChipInput } from "../components/ChipInput";
import { CodeBlock } from "../components/CodeBlock";
import { CopyButton } from "../components/CopyButton";
import { Segmented } from "../components/Segmented";
import { TextField } from "../components/TextField";
import { Toggle } from "../components/Toggle";
import { useToast } from "../components/Toast";
import { REPO_URL } from "../config";
import { spring } from "../lib/motion";
import { recommend, VERIFY_CHECKS, type Hosting, type OnboardState } from "../lib/onboarding";
import { EXPLORE_QUERIES, exploreAgentRuns, parlineIssues, queryText, validOrg } from "../lib/sentryLinks";
import {
  billingSnippet, initSnippet, installCommands, labelSnippet, setupFile, WRITE_COST_CHOICES,
  type SetupErrors, type SetupInput,
} from "../lib/snippet";
import type { WriteCostMode } from "../lib/writeCost";

export interface StepProps {
  state: OnboardState;
  update: (patch: Partial<OnboardState>) => void;
  setSetup: (patch: Partial<SetupInput>) => void;
  errors: SetupErrors;
}

function Note({ tone = "info", children }: { tone?: "info" | "warn"; children: ReactNode }) {
  return <m.div className={`ob-note ob-note--${tone}`} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={spring.snappy}>{children}</m.div>;
}

const HOSTING: { value: Hosting; title: string; body: string; icon: typeof Cloud }[] = [
  { value: "openrouter", title: "OpenRouter", body: "Bills per call and names the host that served it.", icon: Route },
  { value: "hosted", title: "Another hosted API", body: "Any provider Sentry already prices.", icon: Cloud },
  { value: "local", title: "Local or self-hosted", body: "Ollama, vLLM, llama.cpp… Sentry reads $0.", icon: HardDrive },
];

export function StackStep({ state, update, setSetup }: StepProps) {
  const rec = recommend(state.hosting);
  const chooseHosting = (hosting: Hosting) => {
    update({ hosting });
    setSetup({ writeCost: recommend(hosting).writeCost });
  };
  return (
    <div className="ob-grid">
      <div className="ob-q">
        <span className="ob-q__label">Python</span>
        <Segmented label="Python version" value={state.python} onChange={(python) => update({ python })}
          options={[{ value: "ok", label: "3.10 or newer" }, { value: "old", label: "Older" }]} />
        {state.python === "old" && <Note tone="warn">Parline needs Python 3.10 or newer.</Note>}
      </div>
      <div className="ob-q">
        <span className="ob-q__label">Sentry Python SDK</span>
        <Segmented label="Sentry SDK version" value={state.sdk} onChange={(sdk) => update({ sdk })}
          options={[{ value: "3", label: "3.x" }, { value: "2", label: "2.x" }, { value: "none", label: "Not yet" }]} />
        {state.sdk !== "3" && (
          <Note tone="warn">
            Parline is a <code>before_send_span</code> hook: it needs SDK 3.1+, where spans stream as they end, children first. The install step adds the upgrade.
          </Note>
        )}
      </div>
      <div className="ob-q">
        <span className="ob-q__label" id="hosting-label">Where your model runs</span>
        <div className="ob-cards" role="radiogroup" aria-labelledby="hosting-label"
          onKeyDown={(e) => {
            // the radiogroup pattern: arrows move the choice, one tab stop for the group
            const delta = e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : e.key === "ArrowLeft" || e.key === "ArrowUp" ? -1 : 0;
            if (!delta) return;
            e.preventDefault();
            const i = HOSTING.findIndex((h) => h.value === state.hosting);
            const next = HOSTING[(i + delta + HOSTING.length) % HOSTING.length];
            if (!next) return;
            chooseHosting(next.value);
            const group = e.currentTarget;
            requestAnimationFrame(() => group.querySelector<HTMLButtonElement>('[aria-checked="true"]')?.focus());
          }}>
          {HOSTING.map((h) => {
            const on = state.hosting === h.value;
            return (
              <button key={h.value} type="button" role="radio" aria-checked={on} tabIndex={on ? 0 : -1} className={`ob-card${on ? " is-on" : ""}`}
                onClick={() => chooseHosting(h.value)}>
                {on && <m.span layoutId="ob-card-ring" className="ob-card__ring" transition={spring.snappy} />}
                <h.icon size={20} aria-hidden="true" />
                <strong>{h.title}</strong>
                <span className="muted">{h.body}</span>
              </button>
            );
          })}
        </div>
        <m.div key={state.hosting} className="ob-rec" initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={spring.snappy}>
          <span className="ob-rec__k">Recommended write_cost</span>
          <code className="ob-rec__v">{rec.title}</code>
          <p className="muted">{rec.body}</p>
        </m.div>
      </div>
    </div>
  );
}

export function InstallStep({ state }: StepProps) {
  const lines = [
    state.sdk !== "3" ? 'pip install --upgrade "sentry-sdk>=3.1,<4"' : null,
    installCommands(REPO_URL),
  ].filter(Boolean).join("\n");
  return (
    <div className="ob-stack">
      <p className="muted">Parline is a small Python package with two dependencies (<code>sentry-sdk</code> and <code>httpx</code>). It isn't on PyPI yet, so install it from the repository.</p>
      <CodeBlock code={lines} language="bash" title="terminal" copyLabel="install commands" />
      <Note>Nothing else to run: no server, no database, no extra service. State (par, regression watch, price cache) lives in <code>out/</code> next to your app and is written atomically.</Note>
    </div>
  );
}

export function InitStep({ state, setSetup, errors }: StepProps) {
  const s = state.setup;
  return (
    <div className="ob-split">
      <div className="ob-form">
        <TextField label="Agent name" value={s.agent} error={errors.agent}
          onChange={(agent) => setSetup(
            // a release still named after the agent follows the rename (my-agent@1.0.0 -> support-bot@1.0.0)
            s.release.startsWith(`${s.agent}@`) ? { agent, release: `${agent}${s.release.slice(s.agent.length)}` } : { agent },
          )}
          hint={<>Sent as <code>gen_ai.agent.name</code>; par is learned per agent and task.</>} />
        <TextField label="Release" value={s.release} onChange={(release) => setSetup({ release })} error={errors.release}
          hint="Spend Regression compares releases: name@version." />
        <TextField label="Environment" value={s.environment} onChange={(environment) => setSetup({ environment })} error={errors.environment} />
        <div className="ob-q">
          <span className="ob-q__label">write_cost</span>
          <Segmented size="sm" label="write_cost" value={s.writeCost} onChange={(writeCost: WriteCostMode) => setSetup({ writeCost })}
            options={WRITE_COST_CHOICES.map((c) => ({ value: c, label: c }))} />
        </div>
        <div className="ob-q">
          <label className="ob-q__label" htmlFor="ratio">Open an Over par issue at <strong className="tabular">{s.overParIssueRatio.toFixed(2)}×</strong> par</label>
          <input id="ratio" className="ob-range" type="range" min={1.25} max={5} step={0.25} value={s.overParIssueRatio}
            onChange={(e) => setSetup({ overParIssueRatio: Number(e.target.value) })}
            style={{ "--fill": `${((s.overParIssueRatio - 1.25) / 3.75) * 100}%` } as React.CSSProperties} />
          {errors.overParIssueRatio && <span className="field__error">{errors.overParIssueRatio}</span>}
        </div>
        <Toggle checked={s.blindSpendIssues} onChange={(blindSpendIssues) => setSetup({ blindSpendIssues })}
          label="Blind-spend issues" description="An error issue when a failed run spent money." />
        <ChipInput label="Evidence tools (optional)" values={s.evidenceTools} onChange={(evidenceTools) => setSetup({ evidenceTools })}
          placeholder="tool name, Enter" suggestions={["get_latest_release", "search_issues"]} error={errors.evidenceTools}
          hint="Tools whose success must back an answer: an answer without one is a broken path." />
      </div>
      <div className="ob-code">
        <CodeBlock code={initSnippet(s)} language="python" title="app.py" copyLabel="init code" flashChanges />
        <p className="field__hint">Only settings that differ from the defaults are written. The test suite runs this generator's output against the real package.</p>
      </div>
    </div>
  );
}

export function LabelStep({ state, setSetup, errors }: StepProps) {
  const s = state.setup;
  const task = s.tasks[0] ?? "default";
  return (
    <div className="ob-split">
      <div className="ob-form">
        <p className="muted">Par compares like with like: runs of one task should cost about the same. Name each kind of work your agent does.</p>
        <ChipInput label="Tasks" values={s.tasks} onChange={(tasks) => setSetup({ tasks })} placeholder="e.g. release_lookup"
          suggestions={["release_lookup", "issue_search", "summarise"]} error={errors.tasks} hint="Missing task → default." />
        {state.hosting === "openrouter" && (
          <>
            <p className="muted">OpenRouter returns each call's bill and host. Put them on the model-call span, and Parline records what you actually paid:</p>
            <CodeBlock code={billingSnippet()} language="python" title="model call" copyLabel="billing code" />
          </>
        )}
      </div>
      <div className="ob-code">
        <CodeBlock code={labelSnippet(s, task)} language="python" title={`run · ${task}`} copyLabel="run label code" flashChanges />
        <p className="field__hint">Inside it, your agent's model calls (<code>gen_ai.chat</code>) and tool calls (<code>gen_ai.execute_tool</code>) become child spans: Sentry's AI integrations or your own spans both work.</p>
      </div>
    </div>
  );
}

export function VerifyStep({ state, update }: StepProps) {
  const target = { ...state.sentry, environment: state.setup.environment };
  const explore = exploreAgentRuns(target);
  const issues = parlineIssues(target);
  const orgError = state.sentry.org && !validOrg(state.sentry.org) ? "Lowercase letters, digits, - and _ (your org's slug)." : undefined;
  const hostError = validOrg(state.sentry.org) && state.sentry.host.trim() && !explore ? "Not a URL Sentry could be at, e.g. https://sentry.example.com" : undefined;
  const done = VERIFY_CHECKS.filter((c) => state.checks[c.id]).length;
  const setSentry = (patch: Partial<OnboardState["sentry"]>) => update({ sentry: { ...state.sentry, ...patch } });
  const releases = `--from ${state.setup.release.split("@")[0] ?? "my-agent"}@<previous> --to ${state.setup.release}`;
  return (
    <div className="ob-split">
      <div className="ob-form">
        <p className="muted">Run your agent a few times, then look where Parline writes: on spans and issues in your own Sentry.</p>
        <TextField label="Sentry organization slug" value={state.sentry.org} onChange={(org) => setSentry({ org: org.trim().toLowerCase() })}
          placeholder="your-org" error={orgError} hint={<>From your Sentry URL: <code>https://&lt;org&gt;.sentry.io</code></>} />
        <TextField label="Self-hosted Sentry URL (optional)" value={state.sentry.host} onChange={(host) => setSentry({ host })}
          placeholder="https://sentry.example.com" error={hostError} />
        <Segmented size="sm" label="Time range" value={state.sentry.period} onChange={(period) => setSentry({ period })}
          options={["1h", "24h", "7d", "14d"].map((p) => ({ value: p, label: p }))} />
        <div className="ob-links">
          {explore ? (
            <Button href={explore} external variant="primary" iconRight={<ArrowUpRight size={16} />}>Open Explore: agent runs</Button>
          ) : (
            <Button variant="primary" disabled iconRight={<ArrowUpRight size={16} />}>Open Explore: agent runs</Button>
          )}
          {issues ? (
            <Button href={issues} external variant="secondary" iconRight={<ArrowUpRight size={16} />}>Open Issues: logger:parline</Button>
          ) : (
            <Button variant="secondary" disabled iconRight={<ArrowUpRight size={16} />}>Open Issues: logger:parline</Button>
          )}
        </div>
        {!explore && !hostError && <p className="field__hint">Enter your organization slug to enable the links.</p>}
      </div>
      <div className="ob-form">
        <span className="ob-q__label">Queries to paste into Explore</span>
        <ul className="ob-queries">
          {EXPLORE_QUERIES.map((q) => (
            <li key={q.id}>
              <div>
                <strong>{q.title}</strong>
                <code className="ob-query">{q.visualize} · group by {q.groupBy}</code>
              </div>
              <CopyButton text={queryText(q)} label={`query: ${q.title}`} />
            </li>
          ))}
        </ul>
        <span className="ob-q__label">The release statement, in CI or a terminal</span>
        <CodeBlock code={`parline statement --jsonl out/runs.jsonl ${releases} --fail-above 0.15`} language="bash" title="CI gate · exit 3 on a regression" copyLabel="statement command" />
        <div className="ob-q">
          <span className="ob-q__label">Checklist <span className="muted tabular">({done}/{VERIFY_CHECKS.length})</span></span>
          <ul className="ob-checks">
            {VERIFY_CHECKS.map((c) => {
              const on = Boolean(state.checks[c.id]);
              return (
                <li key={c.id}>
                  <button type="button" role="checkbox" aria-checked={on} className={`ob-check${on ? " is-on" : ""}`}
                    onClick={() => update({ checks: { ...state.checks, [c.id]: !on } })}>
                    <span className="ob-check__box" aria-hidden="true">
                      {on && <m.span initial={{ scale: 0 }} animate={{ scale: 1 }} transition={spring.bouncy} style={{ display: "inline-flex" }}><Check size={13} strokeWidth={3} /></m.span>}
                    </span>
                    {c.label}
                  </button>
                </li>
              );
            })}
          </ul>
        </div>
      </div>
    </div>
  );
}

function Burst() {
  const reduced = useReducedMotion();
  if (reduced) return null;
  const colors = ["var(--c-failure)", "var(--c-waste)", "var(--c-detour)", "var(--c-bloat)", "var(--c-provider)", "var(--brand-yellow)"];
  return (
    <span className="ob-burst" aria-hidden="true">
      {Array.from({ length: 18 }, (_, i) => {
        const a = (i / 18) * Math.PI * 2;
        const r = 90 + (i % 3) * 26;
        return (
          <m.i key={i} style={{ background: colors[i % colors.length] }}
            initial={{ x: 0, y: 0, opacity: 1, scale: 0.6 }}
            animate={{ x: Math.cos(a) * r, y: Math.sin(a) * r, opacity: 0, scale: 1 }}
            transition={{ duration: 1.1, ease: [0.16, 1, 0.3, 1], delay: 0.25 }} />
        );
      })}
    </span>
  );
}

export function DoneStep({ state }: StepProps) {
  const toast = useToast();
  const s = state.setup;
  const file = setupFile(s);
  const download = () => {
    const url = URL.createObjectURL(new Blob([file], { type: "text/x-python" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = "parline_setup.py";
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    toast.show("parline_setup.py downloaded", "success");
  };
  return (
    <div className="ob-done">
      <div className="ob-done__hero">
        <Burst />
        <svg className="ob-done__line" viewBox="0 0 400 40" aria-hidden="true">
          <defs>
            <linearGradient id="ob-done-g" gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="400" y2="0">
              <stop offset="0" stopColor="#7C5CFF" /><stop offset="0.55" stopColor="#E9479B" /><stop offset="1" stopColor="#FF8A3D" />
            </linearGradient>
          </defs>
          <m.path d="M10 20 H390" stroke="url(#ob-done-g)" strokeWidth="6" strokeLinecap="round" fill="none"
            initial={{ pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ duration: 1.2, ease: [0.16, 1, 0.3, 1] }} />
        </svg>
        <p className="ob-done__lede">Your agent is on the par line.</p>
      </div>
      <dl className="ob-summary">
        <div><dt>agent</dt><dd className="mono">{s.agent}</dd></div>
        <div><dt>release</dt><dd className="mono">{s.release}</dd></div>
        <div><dt>write_cost</dt><dd className="mono">{s.writeCost}</dd></div>
        <div><dt>Over par issue at</dt><dd className="mono">{s.overParIssueRatio.toFixed(2)}× par</dd></div>
        <div><dt>tasks</dt><dd className="mono">{s.tasks.join(", ")}</dd></div>
        <div><dt>blind-spend issues</dt><dd className="mono">{s.blindSpendIssues ? "on" : "off"}</dd></div>
      </dl>
      <div className="ob-links">
        <Button variant="primary" icon={<Download size={16} />} onClick={download}>Download parline_setup.py</Button>
        <CopyButton text={file} label="parline_setup.py" showText />
        <Button href="/#playground" variant="secondary" icon={<Sparkles size={16} />}>Try the ledger playground</Button>
        <Button href="/" variant="ghost" icon={<Bot size={16} />}>Back to the overview</Button>
      </div>
      <CodeBlock code={file} language="python" title="parline_setup.py" copyLabel="parline_setup.py" />
    </div>
  );
}
