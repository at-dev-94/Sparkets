import type { AnalyzeResponse, ChecklistResult, DisclosureStatus } from "../types";

function sectionKeyFromId(id: string): string {
  const dot = id.indexOf(".");
  if (dot === -1) return id.trim() || id;
  return id.slice(0, dot).trim() || id;
}

function compareIds(a: string, b: string): number {
  const pa = a.split(".").map((s) => parseInt(s, 10) || 0);
  const pb = b.split(".").map((s) => parseInt(s, 10) || 0);
  const n = Math.max(pa.length, pb.length);
  for (let i = 0; i < n; i++) {
    const da = pa[i] ?? 0;
    const db = pb[i] ?? 0;
    if (da !== db) return da - db;
  }
  return a.localeCompare(b);
}

function groupResultsBySection(results: ChecklistResult[]): Map<string, ChecklistResult[]> {
  const map = new Map<string, ChecklistResult[]>();
  for (const item of results) {
    const key = sectionKeyFromId(item.id);
    if (!map.has(key)) map.set(key, []);
    map.get(key)!.push(item);
  }
  for (const [, rows] of map) {
    rows.sort((x, y) => compareIds(x.id, y.id));
  }
  return new Map([...map.entries()].sort((a, b) => compareIds(a[0], b[0])));
}

function sectionHeading(section: string, rows: ChecklistResult[]): string {
  const headerRow = rows.find((r) => r.id === section);
  if (headerRow) return headerRow.requirement;
  return `Section ${section}`;
}

function statusNounClass(status: DisclosureStatus): string {
  if (status === "Missing") return "notion-status notion-status--missing";
  if (status === "Partially Met") return "notion-status notion-status--partial";
  return "notion-status notion-status--full";
}

interface NotionStyleReportProps {
  result: AnalyzeResponse;
}

export function NotionStyleReport({ result }: NotionStyleReportProps) {
  const grouped = groupResultsBySection(result.results);
  const generated = new Date().toLocaleDateString(undefined, {
    year: "numeric",
    month: "long",
    day: "numeric",
  });

  return (
    <article className="notion-doc">
      <header className="notion-doc__header">
        <p className="notion-doc__meta">Disclosure review · {generated}</p>
        <h1 className="notion-doc__title">{result.companyName}</h1>
        <p className="notion-doc__subtitle">
          {result.framework} checklist — structured summary (Notion-style view)
        </p>
      </header>

      <div className="notion-doc__callout notion-doc__callout--neutral">
        <strong>Summary</strong>
        <table className="notion-mini-table">
          <tbody>
            <tr>
              <td>Total disclosures</td>
              <td>{result.totals.total}</td>
            </tr>
            <tr>
              <td>Missing</td>
              <td>{result.totals.missing}</td>
            </tr>
            <tr>
              <td>Partially met</td>
              <td>{result.totals.partial}</td>
            </tr>
            <tr>
              <td>Fully met</td>
              <td>{result.totals.fullyMet}</td>
            </tr>
          </tbody>
        </table>
      </div>

      {Array.from(grouped.entries()).map(([section, rows]) => {
        const title = sectionHeading(section, rows);
        const headerRow = rows.find((r) => r.id === section);
        const bodyRows = rows.filter((r) => r.id !== section);
        const onlyHeader = rows.length === 1 && headerRow;

        return (
          <section key={section} className="notion-section">
            <h2 className="notion-h2">{title}</h2>

            {onlyHeader ? (
              <div className="notion-block">
                <div className="notion-block__row">
                  <span className={statusNounClass(headerRow.status)}>{headerRow.status}</span>
                  <span className="notion-block__score">Score {headerRow.score.toFixed(2)}</span>
                </div>
                <p className="notion-block__evidence">{headerRow.evidence}</p>
              </div>
            ) : (
              <div className="notion-subblocks">
                {headerRow && bodyRows.length > 0 ? (
                  <div className="notion-block notion-block--sectionlead">
                    <div className="notion-block__row">
                      <span className={statusNounClass(headerRow.status)}>{headerRow.status}</span>
                      <span className="notion-block__score">ID {headerRow.id} · Score {headerRow.score.toFixed(2)}</span>
                    </div>
                    <p className="notion-block__evidence">{headerRow.evidence}</p>
                  </div>
                ) : null}
                {bodyRows.map((item) => (
                  <div key={item.id} className="notion-block">
                    <div className="notion-block__id">{item.id}</div>
                    <p className="notion-block__req">{item.requirement}</p>
                    <div className="notion-block__row">
                      <span className={statusNounClass(item.status)}>{item.status}</span>
                      <span className="notion-block__score">Score {item.score.toFixed(2)}</span>
                    </div>
                    <p className="notion-block__evidence">{item.evidence}</p>
                  </div>
                ))}
              </div>
            )}
          </section>
        );
      })}

      <section className="notion-section">
        <h2 className="notion-h2">Source excerpt (redacted preview)</h2>
        <pre className="notion-pre">{result.redactedPreview}</pre>
      </section>
    </article>
  );
}
