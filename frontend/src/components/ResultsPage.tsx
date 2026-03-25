import { useMemo, useState } from "react";
import type { AnalyzeResponse, DisclosureStatus } from "../types";
import { NotionStyleReport } from "./NotionStyleReport";

interface ResultsPageProps {
  result: AnalyzeResponse;
  onExport: () => void;
  onNewAnalysis: () => void;
}

function statusClass(status: DisclosureStatus): string {
  if (status === "Missing") return "badge missing";
  if (status === "Partially Met") return "badge partial";
  return "badge full";
}

export function ResultsPage({ result, onExport, onNewAnalysis }: ResultsPageProps) {
  const [layout, setLayout] = useState<"table" | "notion">("table");
  const savedToPinecone = result.pipeline?.retrieval === "pinecone";

  // Table pagination tuned to match the stitch mock: "Showing 1 to 4 of N".
  const pageSize = 4;
  const [page, setPage] = useState(1);

  const [statusFilter, setStatusFilter] = useState<"all" | "missing" | "partial" | "met">("all");

  const filteredResults = useMemo(() => {
    if (statusFilter === "all") return result.results;
    if (statusFilter === "missing") return result.results.filter((r) => r.status === "Missing");
    if (statusFilter === "partial") return result.results.filter((r) => r.status === "Partially Met");
    return result.results.filter((r) => r.status === "Fully Met");
  }, [statusFilter, result.results]);

  const totalResults = filteredResults.length;
  const totalPages = Math.max(1, Math.ceil(totalResults / pageSize));
  const pageSafe = Math.min(Math.max(1, page), totalPages);

  const pageResults = useMemo(() => {
    const start = (pageSafe - 1) * pageSize;
    return filteredResults.slice(start, start + pageSize);
  }, [pageSafe, filteredResults]);

  const showingStart = totalResults === 0 ? 0 : (pageSafe - 1) * pageSize + 1;
  const showingEnd = Math.min(pageSafe * pageSize, totalResults);

  function statusPill(status: DisclosureStatus) {
    if (status === "Missing") {
      return (
        <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-bold bg-red-100 text-red-700 dark:bg-red-900/40 dark:text-red-400">
          <span className="size-1.5 rounded-full bg-red-600 dark:bg-red-400" />
          Missing
        </span>
      );
    }
    if (status === "Partially Met") {
      return (
        <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-bold bg-amber-100 text-amber-700 dark:bg-amber-900/40 dark:text-amber-400">
          <span className="size-1.5 rounded-full bg-amber-500 dark:bg-amber-400" />
          Partially Met
        </span>
      );
    }
    return (
      <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-bold bg-emerald-100 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-400">
        <span className="size-1.5 rounded-full bg-emerald-500 dark:bg-emerald-400" />
        Fully Met
      </span>
    );
  }

  function isNoEvidence(evidence: string) {
    return String(evidence || "").toLowerCase().includes("no evidence found");
  }

  return (
    <main className={layout === "notion" ? "notion-page" : undefined}>
      <section className={layout === "notion" ? "notion-page__toolbar card" : "card"}>
        <div className="split">
          <div>
            {layout === "table" ? (
              <h2>{result.companyName}</h2>
            ) : (
              <p className="small" style={{ margin: 0, fontWeight: 700, color: "#37352f" }}>
                {result.companyName}
              </p>
            )}
            <p className="small">{result.framework} Framework Checklist</p>
            <div className={`pinecone-badge ${savedToPinecone ? "yes" : "no"}`}>
              Saved to Pinecone: {savedToPinecone ? "Yes" : "No"}
            </div>
          </div>
          <div className="row">
            <div className="segmented" role="tablist" aria-label="Report layout">
              <button
                type="button"
                className={layout === "notion" ? "active" : ""}
                onClick={() => setLayout("notion")}
                role="tab"
                aria-selected={layout === "notion"}
              >
                Notion-style
              </button>
              <button
                type="button"
                className={layout === "table" ? "active" : ""}
                onClick={() => setLayout("table")}
                role="tab"
                aria-selected={layout === "table"}
              >
                Table
              </button>
            </div>
            <button className="secondary" onClick={onExport}>Export Report</button>
            <button onClick={onNewAnalysis}>+ New Analysis</button>
          </div>
        </div>

        {layout === "table" && (
          <>
            {/* Summary cards + table styled with the stitch Tailwind design */}
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
              <div className="bg-white dark:bg-slate-900 p-5 rounded-xl border border-slate-200 shadow-sm flex flex-col gap-3">
                <div className="flex items-center justify-between">
                  <span className="text-slate-500 text-sm font-medium">Total Disclosures</span>
                  <span className="size-8 flex items-center justify-center bg-slate-100 rounded-lg text-slate-600">
                    <span className="material-symbols-outlined">list_alt</span>
                  </span>
                </div>
                <div className="flex items-end gap-2">
                  <span className="text-3xl font-bold text-slate-900 leading-none">{result.totals.total}</span>
                  <span className="text-slate-400 text-sm mb-1">items</span>
                </div>
                <div className="w-full bg-slate-100 h-1.5 rounded-full overflow-hidden mt-1">
                  <div className="bg-primary h-full rounded-full" style={{ width: "100%" }} />
                </div>
              </div>

              <div className="bg-white dark:bg-slate-900 p-5 rounded-xl border border-slate-200 shadow-sm flex flex-col gap-3">
                <div className="flex items-center justify-between">
                  <span className="text-slate-500 text-sm font-medium">Missing</span>
                  <span className="size-8 flex items-center justify-center bg-red-100 rounded-lg text-red-600">
                    <span className="material-symbols-outlined">error</span>
                  </span>
                </div>
                <div className="flex items-end gap-2">
                  <span className="text-3xl font-bold text-slate-900 leading-none">{result.totals.missing}</span>
                  <span className="text-red-600 text-xs font-semibold mb-1 px-1.5 py-0.5 bg-red-50 rounded">
                    -2% improvement
                  </span>
                </div>
                <div className="w-full bg-slate-100 h-1.5 rounded-full overflow-hidden mt-1">
                  <div
                    className="bg-red-500 h-full rounded-full"
                    style={{ width: `${Math.min(100, (result.totals.missing / Math.max(1, result.totals.total)) * 100)}%` }}
                  />
                </div>
              </div>

              <div className="bg-white dark:bg-slate-900 p-5 rounded-xl border border-slate-200 shadow-sm flex flex-col gap-3">
                <div className="flex items-center justify-between">
                  <span className="text-slate-500 text-sm font-medium">Partially Met</span>
                  <span className="size-8 flex items-center justify-center bg-amber-100 rounded-lg text-amber-600">
                    <span className="material-symbols-outlined">warning</span>
                  </span>
                </div>
                <div className="flex items-end gap-2">
                  <span className="text-3xl font-bold text-slate-900 leading-none">{result.totals.partial}</span>
                  <span className="text-amber-600 text-xs font-semibold mb-1 px-1.5 py-0.5 bg-amber-50 rounded">
                    +5% this month
                  </span>
                </div>
                <div className="w-full bg-slate-100 h-1.5 rounded-full overflow-hidden mt-1">
                  <div
                    className="bg-amber-500 h-full rounded-full"
                    style={{ width: `${Math.min(100, (result.totals.partial / Math.max(1, result.totals.total)) * 100)}%` }}
                  />
                </div>
              </div>

              <div className="bg-white dark:bg-slate-900 p-5 rounded-xl border border-slate-200 shadow-sm flex flex-col gap-3">
                <div className="flex items-center justify-between">
                  <span className="text-slate-500 text-sm font-medium">Fully Met</span>
                  <span className="size-8 flex items-center justify-center bg-emerald-100 rounded-lg text-emerald-600">
                    <span className="material-symbols-outlined">check_circle</span>
                  </span>
                </div>
                <div className="flex items-end gap-2">
                  <span className="text-3xl font-bold text-slate-900 leading-none">{result.totals.fullyMet}</span>
                  <span className="text-emerald-600 text-xs font-semibold mb-1 px-1.5 py-0.5 bg-emerald-50 rounded">
                    +10% audit ready
                  </span>
                </div>
                <div className="w-full bg-slate-100 h-1.5 rounded-full overflow-hidden mt-1">
                  <div
                    className="bg-emerald-500 h-full rounded-full"
                    style={{ width: `${Math.min(100, (result.totals.fullyMet / Math.max(1, result.totals.total)) * 100)}%` }}
                  />
                </div>
              </div>
            </div>

            <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden flex flex-col" style={{ marginTop: 14 }}>
              <div className="p-4 border-b border-slate-200 flex flex-wrap gap-4 items-center justify-between bg-slate-50/50">
                <div className="flex items-center gap-2 p-1 bg-white rounded-lg border border-slate-200">
                  <button
                    className={`px-4 py-1.5 rounded-md text-sm font-semibold shadow-sm transition-colors ${
                      statusFilter === "all" ? "bg-primary text-white" : "text-slate-600 hover:bg-slate-100"
                    }`}
                    type="button"
                    onClick={() => {
                      setStatusFilter("all");
                      setPage(1);
                    }}
                  >
                    All
                  </button>
                  <button
                    className={`px-4 py-1.5 rounded-md text-sm font-semibold shadow-sm transition-colors ${
                      statusFilter === "missing" ? "bg-primary text-white" : "text-slate-600 hover:bg-slate-100"
                    }`}
                    type="button"
                    onClick={() => {
                      setStatusFilter("missing");
                      setPage(1);
                    }}
                  >
                    Missing
                  </button>
                  <button
                    className={`px-4 py-1.5 rounded-md text-sm font-semibold shadow-sm transition-colors ${
                      statusFilter === "partial" ? "bg-primary text-white" : "text-slate-600 hover:bg-slate-100"
                    }`}
                    type="button"
                    onClick={() => {
                      setStatusFilter("partial");
                      setPage(1);
                    }}
                  >
                    Partial
                  </button>
                  <button
                    className={`px-4 py-1.5 rounded-md text-sm font-semibold shadow-sm transition-colors ${
                      statusFilter === "met" ? "bg-primary text-white" : "text-slate-600 hover:bg-slate-100"
                    }`}
                    type="button"
                    onClick={() => {
                      setStatusFilter("met");
                      setPage(1);
                    }}
                  >
                    Met
                  </button>
                </div>

                <div className="flex-1 max-w-sm">
                  <div className="relative">
                    <span className="absolute left-3 top-1/2 -translate-y-1/2 material-symbols-outlined text-slate-400">
                      search
                    </span>
                    <input
                      className="w-full pl-10 pr-4 py-2 text-sm rounded-lg border border-slate-200 bg-white focus:ring-2 focus:ring-primary/20 focus:border-primary outline-none"
                      placeholder="Search requirements or IDs..."
                      type="text"
                      readOnly
                      value=""
                    />
                  </div>
                </div>

                <div className="flex items-center gap-2">
                  <button className="flex items-center gap-2 px-3 py-2 text-sm font-medium text-slate-600 hover:bg-slate-100 rounded-lg transition-colors" type="button">
                    <span className="material-symbols-outlined">filter_list</span>
                    Filter
                  </button>
                  <button className="flex items-center gap-2 px-3 py-2 text-sm font-medium text-slate-600 hover:bg-slate-100 rounded-lg transition-colors" type="button">
                    <span className="material-symbols-outlined">sort</span>
                    Sort
                  </button>
                </div>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="bg-slate-50 text-slate-500 text-xs font-bold uppercase tracking-wider">
                      <th className="px-6 py-4 w-28">ID</th>
                      <th className="px-6 py-4 min-w-[300px]">Requirement</th>
                      <th className="px-6 py-4 w-40 text-center">Status</th>
                      <th className="px-6 py-4 min-w-[350px]">Evidence / Snippet</th>
                      <th className="px-6 py-4 w-16"></th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {pageResults.map((item) => (
                      <tr key={item.id} className="hover:bg-slate-50 transition-colors group">
                        <td className="px-6 py-4 align-top">
                          <span className="font-mono text-xs font-bold px-2 py-1 bg-slate-100 text-slate-600 rounded">
                            {item.id}
                          </span>
                        </td>
                        <td className="px-6 py-4 align-top">
                          <p className="text-sm font-medium text-slate-900 leading-relaxed line-clamp-3">
                            {item.requirement}
                          </p>
                        </td>
                        <td className="px-6 py-4 align-top text-center">{statusPill(item.status)}</td>
                        <td className="px-6 py-4 align-top">
                          {isNoEvidence(item.evidence) ? (
                            <div className="p-4 rounded-lg bg-red-50 border border-dashed border-red-200 flex items-center justify-center gap-2 text-xs text-red-600 font-medium">
                              <span className="material-symbols-outlined text-sm">search_off</span>
                              No evidence found in uploaded documents.
                            </div>
                          ) : (
                            <div className="p-3 rounded-lg bg-slate-50 border border-slate-100 text-xs italic text-slate-500 line-clamp-3">
                              {item.evidence}
                            </div>
                          )}
                        </td>
                        <td className="px-6 py-4 align-top text-right">
                          <button className="text-slate-400 hover:text-primary transition-colors" type="button">
                            <span className="material-symbols-outlined">more_horiz</span>
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div className="px-6 py-4 border-t border-slate-200 flex items-center justify-between text-sm text-slate-500">
                <p>
                  Showing <span className="font-semibold text-slate-900">{showingStart}</span> to{" "}
                  <span className="font-semibold text-slate-900">{showingEnd}</span> of{" "}
                  <span className="font-semibold text-slate-900">{totalResults}</span> results
                </p>
                <div className="flex items-center gap-1">
                  <button
                    className="px-3 py-1.5 rounded-lg border border-slate-200 hover:bg-slate-50 disabled:opacity-50"
                    disabled={pageSafe <= 1}
                    onClick={() => setPage((p) => Math.max(1, p - 1))}
                    type="button"
                  >
                    Previous
                  </button>
                  <button
                    className="px-3 py-1.5 rounded-lg border border-slate-200 hover:bg-slate-50 disabled:opacity-50"
                    disabled={pageSafe >= totalPages}
                    onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                    type="button"
                  >
                    Next
                  </button>
                </div>
              </div>
            </div>

            <div className="bg-primary/5 border border-primary/20 p-4 rounded-xl flex gap-3" style={{ marginTop: 14 }}>
              <span className="material-symbols-outlined text-primary">info</span>
              <div className="flex flex-col gap-1">
                <p className="text-sm font-semibold text-slate-900">Audit Progress Update</p>
                <p className="text-sm text-slate-600 leading-normal">
                  AI analysis completed. {result.totals.total} requirements were evaluated. Review evidence snippets in the table above.
                </p>
              </div>
            </div>
          </>
        )}
      </section>

      {layout === "notion" && (
        <section className="notion-page__doc card notion-card--flush">
          <NotionStyleReport result={result} />
        </section>
      )}
    </main>
  );
}
