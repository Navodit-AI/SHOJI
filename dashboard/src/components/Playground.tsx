import { useState } from "react";
import { runPlayground, type PlaygroundResult, type Segment } from "../api";
import { ms } from "../format";
import { SAMPLES } from "../samples";

const PLACEHOLDER = /(<[A-Z][A-Z_]*_\d+>)/g;

export default function Playground({ demo = false }: { demo?: boolean }) {
  const [text, setText] = useState(SAMPLES[0].text);
  const [callLlm, setCallLlm] = useState(false);
  const [model, setModel] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<PlaygroundResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  // In the public demo only the synthetic samples may go to the LLM (see shoji/demo.py).
  const llmAllowed = !demo || SAMPLES.some((s) => s.text === text.trim());
  const sendToLlm = callLlm && llmAllowed;

  async function run() {
    setBusy(true);
    setError(null);
    try {
      setResult(await runPlayground(text, sendToLlm, (!demo && model.trim()) || undefined));
    } catch (e) {
      setResult(null);
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid">
      <section className="card">
        <h2>Try it</h2>
        <p className="sub">
          Use made-up data only. Nothing is stored except counts; with &ldquo;Send to the
          LLM&rdquo; the redacted text goes to the configured provider.
        </p>
        <div className="row" style={{ marginBottom: 10 }}>
          <span className="small muted">Samples:</span>
          {SAMPLES.map((s) => (
            <button key={s.label} className="ghost small" onClick={() => setText(s.text)}>
              {s.label}
            </button>
          ))}
        </div>
        <label className="sr-only" htmlFor="pg-text">
          Text to redact
        </label>
        <textarea id="pg-text" value={text} onChange={(e) => setText(e.target.value)} />
        <div className="row" style={{ marginTop: 10 }}>
          <label className="row small" style={{ gap: 6 }}>
            <input
              type="checkbox"
              checked={sendToLlm}
              disabled={!llmAllowed}
              onChange={(e) => setCallLlm(e.target.checked)}
            />
            Send to the LLM
          </label>
          {demo && !llmAllowed && (
            <span className="small muted">In the demo, only the samples go to the LLM.</span>
          )}
          {callLlm && !demo && (
            <input
              type="text"
              aria-label="Model"
              placeholder="model (default: SHOJI_DEFAULT_MODEL)"
              value={model}
              onChange={(e) => setModel(e.target.value)}
              style={{ minWidth: 280 }}
            />
          )}
          <span className="spacer" />
          <button className="primary" disabled={busy || !text.trim()} onClick={() => void run()}>
            {busy ? "Working…" : "Redact"}
          </button>
        </div>
        {error && <p className="error small">{error}</p>}
      </section>

      {result && <Result result={result} />}
    </div>
  );
}

function Result({ result }: { result: PlaygroundResult }) {
  const found = result.segments.filter((s) => s.type);
  return (
    <>
      <div className="grid two">
        <section className="card">
          <h2>Your text</h2>
          <p className="sub">
            {found.length
              ? `${found.length} found in ${ms(result.redaction_ms)}`
              : "No personal data found"}
          </p>
          <div className="textview" data-testid="original">
            {result.segments.map((s, i) => (s.type ? <Entity key={i} s={s} /> : s.text))}
          </div>
        </section>
        <section className="card">
          <h2>What the LLM sees</h2>
          <p className="sub">Each value replaced by a placeholder</p>
          <div className="textview" data-testid="redacted">
            <WithPlaceholders text={result.redacted} />
          </div>
        </section>
      </div>

      {found.length > 0 && (
        <section className="card">
          <h2>Detections</h2>
          <table>
            <thead>
              <tr>
                <th>Placeholder</th>
                <th>Type</th>
                <th>Value</th>
                <th>Found by</th>
                <th className="num">Score</th>
              </tr>
            </thead>
            <tbody>
              {found.map((s, i) => (
                <tr key={i}>
                  <td>
                    <span className="placeholder">{s.placeholder}</span>
                  </td>
                  <td>{s.type}</td>
                  <td>{s.text}</td>
                  <td>{s.recognizer === "ner" ? "NER model" : `rule (${s.recognizer})`}</td>
                  <td className="num">{s.score?.toFixed(2)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}

      {result.llm &&
        ("error" in result.llm ? (
          <section className="card">
            <h2>LLM reply</h2>
            <p className="error">{result.llm.error}</p>
          </section>
        ) : (
          <div className="grid two">
            <section className="card">
              <h2>LLM reply, as sent back</h2>
              <p className="sub">{result.llm.model}</p>
              <div className="textview" data-testid="raw">
                <WithPlaceholders text={result.llm.raw} />
              </div>
            </section>
            <section className="card">
              <h2>What your app receives</h2>
              <p className="sub">Placeholders restored to the real values</p>
              <div className="textview" data-testid="restored">
                {result.llm.restored}
              </div>
            </section>
          </div>
        ))}
    </>
  );
}

function Entity({ s }: { s: Segment }) {
  return (
    <mark className="entity" title={`${s.type} → ${s.placeholder}`}>
      {s.text}
      <span className="etype">{s.type}</span>
    </mark>
  );
}

function WithPlaceholders({ text }: { text: string }) {
  return (
    <>
      {text.split(PLACEHOLDER).map((part, i) =>
        i % 2 ? (
          <span key={i} className="placeholder">
            {part}
          </span>
        ) : (
          part
        ),
      )}
    </>
  );
}
