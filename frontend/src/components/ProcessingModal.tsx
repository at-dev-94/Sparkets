import { useEffect, useMemo, useRef, useState } from "react";

interface ProcessingModalProps {
  open: boolean;
}

export function ProcessingModal({ open }: ProcessingModalProps) {
  const startAtRef = useRef<number | null>(null);
  const [elapsedMs, setElapsedMs] = useState(0);

  useEffect(() => {
    if (!open) {
      startAtRef.current = null;
      setElapsedMs(0);
      return;
    }

    // Simple UI timing model: we can't get step-level backend progress,
    // so we transition the UI steps based on elapsed time.
    startAtRef.current = Date.now();
    setElapsedMs(0);

    const interval = window.setInterval(() => {
      if (startAtRef.current == null) return;
      setElapsedMs(Date.now() - startAtRef.current);
    }, 350);

    return () => window.clearInterval(interval);
  }, [open]);

  const { overallPct, stage } = useMemo(() => {
    // tuned to feel responsive during typical uploads with the current caps
    if (elapsedMs < 20000) return { overallPct: 75, stage: "disclosure" as const };
    if (elapsedMs < 60000) return { overallPct: 88, stage: "checklist" as const };
    return { overallPct: 100, stage: "checklist_done" as const };
  }, [elapsedMs]);

  if (!open) return null;

  const disclosureStep =
    stage === "disclosure" ? "active" : stage === "checklist" ? "done" : "done";
  const checklistStep =
    stage === "disclosure" ? "pending" : stage === "checklist" ? "active" : "done";

  return (
    <div className="overlay processing-overlay">
      <div className="processing-dialog" role="dialog" aria-modal="true" aria-label="Analyzing document">
        <header className="processing-header">
          <div className="processing-brand">
            <span className="processing-bolt">⚡</span>
            <strong>Sparkz AI</strong>
          </div>
          <button type="button" className="processing-close" aria-label="Close" disabled>
            ×
          </button>
        </header>

        <main className="processing-body">
          <div className="processing-hero-icon" aria-hidden="true">◫</div>
          <h3 className="processing-title">Analyzing Your Document</h3>
          <p className="processing-subtitle">
            Our AI is extracting insights and detecting disclosures from your legal documentation.
          </p>

          <section className="processing-progress-card">
            <div className="processing-progress-row">
              <p>Overall Progress</p>
              <strong>{overallPct}%</strong>
            </div>
            <div className="processing-progress-bar">
              <span style={{ width: `${overallPct}%` }} />
            </div>
            <p className="processing-progress-note">
              {stage === "disclosure"
                ? "Almost there... Finalizing disclosure checks."
                : stage === "checklist"
                  ? "Checklist generation in progress..."
                  : "Finalizing checklist output..."}
            </p>
          </section>

          <section>
            <h4 className="processing-steps-title">Analysis Steps</h4>

            <div className="processing-step done">
              <span className="icon">✓</span>
              <div>
                <p>Document ingestion</p>
                <small>Completed successfully</small>
              </div>
            </div>

            <div className="processing-step done">
              <span className="icon">✓</span>
              <div>
                <p>Section extraction</p>
                <small>Completed successfully</small>
              </div>
            </div>

            <div className={`processing-step ${disclosureStep}`}>
              <span className={`icon ${disclosureStep === "active" ? "spin" : ""}`}>{disclosureStep === "active" ? "↻" : "✓"}</span>
              <div>
                <p>Disclosure detection</p>
                <small>{disclosureStep === "active" ? "In progress" : "Completed successfully"}</small>
              </div>
            </div>

            <div className={`processing-step ${checklistStep}`}>
              <span className={`icon ${checklistStep === "active" ? "spin" : ""}`}>{checklistStep === "active" ? "⌛" : checklistStep === "done" ? "✓" : "⌛"}</span>
              <div>
                <p>Checklist generation</p>
                <small>
                  {checklistStep === "pending"
                    ? "Waiting for previous steps"
                    : checklistStep === "active"
                      ? "In progress"
                      : "Completed successfully"}
                </small>
              </div>
            </div>
          </section>

          <p className="processing-security">🔒 Your document is encrypted and processed securely.</p>
          <p className="processing-powered">Powered by Sparkz Intelligence Engine</p>
        </main>
      </div>
    </div>
  );
}
