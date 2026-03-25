import { useMemo, useState } from "react";
import type { AnalyzeResponse, Framework, HistoryEntry, HistoryStatus } from "../types";

interface HistoryPageProps {
  onNewAnalysis: () => void;
  entries: HistoryEntry[];
  onViewAnalysis: (analysis: AnalyzeResponse) => void;
  onDownloadCsv: (analysis: AnalyzeResponse) => Promise<void>;
  onRetryAnalysis: (id: string) => Promise<void>;
  onDeleteAnalysis: (id: string) => void;
}

function formatDate(dateIso: string): string {
  const d = new Date(dateIso);
  if (Number.isNaN(d.getTime())) return dateIso;
  return d.toLocaleDateString("en-US", { month: "short", day: "2-digit", year: "numeric" });
}

function displayFramework(framework: Framework): string {
  if (framework === "FRS102") return "FRS 102";
  if (framework === "FRS105") return "US GAAP";
  if (framework === "FRS102(1A)") return "FRS 102 (1A)";
  return framework;
}

export function HistoryPage({
  onNewAnalysis,
  entries,
  onViewAnalysis,
  onDownloadCsv,
  onRetryAnalysis,
  onDeleteAnalysis,
}: HistoryPageProps) {
  const [query, setQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState<HistoryStatus | "All">("All");
  const [frameworkFilter, setFrameworkFilter] = useState<Framework | "All">("All");
  const [page, setPage] = useState(1);
  const [actionError, setActionError] = useState<string | null>(null);

  const pageSize = 5;

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return entries.filter((e) => {
      if (q && !e.companyName.toLowerCase().includes(q)) return false;
      if (statusFilter !== "All" && e.status !== statusFilter) return false;
      if (frameworkFilter !== "All" && e.framework !== frameworkFilter) return false;
      return true;
    });
  }, [entries, query, statusFilter, frameworkFilter]);

  const totalResults = filtered.length;
  const totalPages = Math.max(1, Math.ceil(totalResults / pageSize));
  const pageSafe = Math.min(Math.max(1, page), totalPages);

  const pageItems = useMemo(() => {
    const start = (pageSafe - 1) * pageSize;
    return filtered.slice(start, start + pageSize);
  }, [filtered, pageSafe]);

  const paginationPages = useMemo(() => {
    if (totalPages <= 9) return Array.from({ length: totalPages }, (_, i) => i + 1);
    // Match the stitch look: 1 2 3 ... 9 (but adjust when on the last pages)
    if (pageSafe <= 3) return [1, 2, 3, null, totalPages];
    if (pageSafe >= totalPages - 2) return [1, null, totalPages - 2, totalPages - 1, totalPages];
    return [1, null, pageSafe - 1, pageSafe, pageSafe + 1, null, totalPages];
  }, [pageSafe, totalPages]);

  const showingCount = totalResults === 0 ? 0 : pageItems.length;

  async function handleRetry(id: string): Promise<void> {
    try {
      setActionError(null);
      await onRetryAnalysis(id);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Retry failed");
    }
  }

  async function handleDownload(analysis: AnalyzeResponse): Promise<void> {
    try {
      setActionError(null);
      await onDownloadCsv(analysis);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Download failed");
    }
  }

  return (
    <main className="flex-1 flex flex-col max-w-[1200px] mx-auto w-full px-4 lg:px-0 py-10">
      <div className="flex flex-wrap justify-between items-end gap-4 mb-8">
        <div className="flex flex-col gap-1">
          <h1 className="text-slate-900 text-3xl font-extrabold tracking-tight">Analysis History</h1>
          <p className="text-slate-500 text-base">Track and manage your automated financial statement extractions.</p>
        </div>
        <button
          className="inline-flex items-center justify-center gap-2 px-5 py-2.5 bg-primary text-white text-sm font-bold rounded-lg shadow-lg shadow-primary/20 hover:bg-primary/90 transition-all"
          onClick={onNewAnalysis}
          type="button"
        >
          <span className="material-symbols-outlined text-[20px]">add</span>
          New Analysis
        </button>
      </div>

      <section className="bg-white dark:bg-slate-900 rounded-xl border border-slate-200 shadow-sm overflow-hidden">
        {/* Search + filters */}
        <div className="p-4 border-b border-slate-200 flex flex-col md:flex-row gap-4 items-center justify-between bg-slate-50/50">
          <div className="relative w-full md:w-96">
            <span className="material-symbols-outlined absolute left-3 top-1/2 -translate-y-1/2 text-slate-400 text-[20px]">
              search
            </span>
            <input
              className="w-full pl-10 pr-4 py-2 bg-white border border-slate-200 rounded-lg text-sm focus:border-primary focus:ring-1 focus:ring-primary outline-none transition-all"
              placeholder="Search by company name..."
              type="text"
              value={query}
              onChange={(e) => {
                setQuery(e.target.value);
                setPage(1);
              }}
            />
          </div>

          <div className="flex items-center gap-3 w-full md:w-auto">
            <div className="flex-1 md:flex-none relative">
              <select
                className="appearance-none w-full bg-white border border-slate-200 rounded-lg py-2 pl-3 pr-10 text-sm focus:border-primary focus:ring-1 focus:ring-primary outline-none cursor-pointer"
                value={statusFilter === "All" ? "All Statuses" : statusFilter}
                onChange={(e) => {
                  const v = e.target.value;
                  setStatusFilter(v === "All Statuses" ? "All" : (v as HistoryStatus));
                  setPage(1);
                }}
              >
                <option value="All Statuses">All Statuses</option>
                <option value="Completed">Completed</option>
                <option value="Processing">Processing</option>
                <option value="Failed">Failed</option>
              </select>
              <span className="material-symbols-outlined absolute right-2 top-1/2 -translate-y-1/2 text-slate-400 pointer-events-none">
                expand_more
              </span>
            </div>
            <div className="flex-1 md:flex-none relative">
              <select
                className="appearance-none w-full bg-white border border-slate-200 rounded-lg py-2 pl-3 pr-10 text-sm focus:border-primary focus:ring-1 focus:ring-primary outline-none cursor-pointer"
                value={frameworkFilter === "All" ? "All Frameworks" : frameworkFilter}
                onChange={(e) => {
                  const v = e.target.value;
                  setFrameworkFilter(v === "All Frameworks" ? "All" : (v as Framework));
                  setPage(1);
                }}
              >
                <option value="All Frameworks">All Frameworks</option>
                <option value="IFRS">IFRS</option>
                <option value="FRS102">FRS 102</option>
                <option value="FRS105">US GAAP</option>
              </select>
              <span className="material-symbols-outlined absolute right-2 top-1/2 -translate-y-1/2 text-slate-400 pointer-events-none">
                expand_more
              </span>
            </div>
          </div>
        </div>

        {actionError && (
          <div className="px-4 pt-4">
            <p className="text-sm text-red-600 font-semibold">{actionError}</p>
          </div>
        )}

        {/* Table */}
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="bg-slate-50">
                <th className="px-6 py-4 text-xs font-semibold text-slate-500 uppercase tracking-wider">Company Name</th>
                <th className="px-6 py-4 text-xs font-semibold text-slate-500 uppercase tracking-wider">Framework</th>
                <th className="px-6 py-4 text-xs font-semibold text-slate-500 uppercase tracking-wider">Date Uploaded</th>
                <th className="px-6 py-4 text-xs font-semibold text-slate-500 uppercase tracking-wider">Status</th>
                <th className="px-6 py-4 text-xs font-semibold text-slate-500 uppercase tracking-wider">Disclosures Missing</th>
                <th className="px-6 py-4 text-xs font-semibold text-slate-500 uppercase tracking-wider text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {pageItems.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-6 py-12">
                    <div className="text-center text-sm text-slate-500">No analyses match your filters.</div>
                  </td>
                </tr>
              ) : (
                pageItems.map((entry) => {
                  const missingCount = entry.missingCount ?? 0;
                  const missingClass =
                    entry.status !== "Completed"
                      ? "text-slate-400"
                      : missingCount === 0
                      ? "text-slate-900 font-semibold"
                      : missingCount >= 10
                      ? "text-amber-600 font-bold"
                      : "text-slate-900 font-semibold";

                  return (
                    <tr key={entry.id} className="hover:bg-slate-50 transition-colors">
                      <td className="px-6 py-4">
                        <div className="flex items-center gap-3">
                          <div className="size-8 rounded bg-slate-100 flex items-center justify-center">
                            <span className="material-symbols-outlined text-slate-500 text-[18px]">domain</span>
                          </div>
                          <span className="font-medium text-slate-900">{entry.companyName}</span>
                        </div>
                      </td>

                      <td className="px-6 py-4 text-sm text-slate-600">{displayFramework(entry.framework)}</td>
                      <td className="px-6 py-4 text-sm text-slate-600">{formatDate(entry.dateUploaded)}</td>

                      <td className="px-6 py-4">
                        {entry.status === "Completed" &&
                          (missingCount >= 10 ? (
                            <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium bg-amber-100 text-amber-700">
                              <span className="size-1.5 rounded-full bg-amber-500 mr-1.5" />
                              Completed
                            </span>
                          ) : (
                            <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium bg-emerald-100 text-emerald-700">
                              <span className="size-1.5 rounded-full bg-emerald-500 mr-1.5" />
                              Completed
                            </span>
                          ))}
                        {entry.status === "Processing" && (
                          <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium bg-blue-100 text-blue-700">
                            <span className="size-1.5 rounded-full bg-blue-500 mr-1.5 animate-pulse" />
                            Processing
                          </span>
                        )}
                        {entry.status === "Failed" && (
                          <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium bg-red-100 text-red-700">
                            <span className="size-1.5 rounded-full bg-red-500 mr-1.5" />
                            Failed
                          </span>
                        )}
                      </td>

                      <td className="px-6 py-4 text-sm text-center">
                        {entry.status === "Completed" ? (
                          <span className={missingClass}>{missingCount}</span>
                        ) : entry.status === "Processing" ? (
                          <span className="text-slate-400">Pending</span>
                        ) : (
                          <span className="text-slate-400">-</span>
                        )}
                      </td>

                      <td className="px-6 py-4 text-right">
                        <div className="flex items-center justify-end gap-2">
                          {entry.status === "Completed" && (
                            <>
                              <button
                                className="p-1.5 text-primary hover:bg-primary/10 rounded transition-colors"
                                type="button"
                                title="View Report"
                                disabled={!entry.analysis}
                                onClick={() => {
                                  if (entry.analysis) onViewAnalysis(entry.analysis);
                                }}
                              >
                                <span className="material-symbols-outlined text-[20px]">visibility</span>
                              </button>
                              <button
                                className="p-1.5 text-slate-400 hover:text-slate-600 rounded transition-colors"
                                type="button"
                                title="Download"
                                disabled={!entry.analysis}
                                onClick={() => {
                                  if (entry.analysis) void handleDownload(entry.analysis);
                                }}
                              >
                                <span className="material-symbols-outlined text-[20px]">download</span>
                              </button>
                              <button
                                className="p-1.5 text-slate-400 hover:text-red-500 rounded transition-colors"
                                type="button"
                                title="Delete"
                                onClick={() => onDeleteAnalysis(entry.id)}
                              >
                                <span className="material-symbols-outlined text-[20px]">delete</span>
                              </button>
                            </>
                          )}

                          {entry.status === "Processing" && (
                            <>
                              <button
                                className="p-1.5 text-slate-300 cursor-not-allowed"
                                disabled
                                type="button"
                                title="View Report"
                              >
                                <span className="material-symbols-outlined text-[20px]">visibility</span>
                              </button>
                              <button
                                className="p-1.5 text-slate-400 hover:text-slate-600 rounded transition-colors"
                                type="button"
                                title="Remove"
                                onClick={() => onDeleteAnalysis(entry.id)}
                              >
                                <span className="material-symbols-outlined text-[20px]">close</span>
                              </button>
                            </>
                          )}

                          {entry.status === "Failed" && (
                            <>
                              <button
                                className="p-1.5 text-primary hover:bg-primary/10 rounded transition-colors"
                                type="button"
                                title="Retry Analysis"
                                onClick={() => void handleRetry(entry.id)}
                              >
                                <span className="material-symbols-outlined text-[20px]">refresh</span>
                              </button>
                              <button
                                className="p-1.5 text-slate-400 hover:text-red-500 rounded transition-colors"
                                type="button"
                                title="Delete"
                                onClick={() => onDeleteAnalysis(entry.id)}
                              >
                                <span className="material-symbols-outlined text-[20px]">delete</span>
                              </button>
                            </>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        {/* Pagination */}
        <div className="px-6 py-4 border-t border-slate-200 flex items-center justify-between text-sm text-slate-500 bg-slate-50/30">
          <p>
            Showing <span className="font-medium text-slate-900">{showingCount}</span> of{" "}
            <span className="font-medium text-slate-900">{totalResults}</span> results
          </p>
          <div className="flex items-center gap-2">
            <button
              className="p-2 border border-slate-200 rounded-lg text-slate-400 hover:bg-slate-100 disabled:opacity-50"
              type="button"
              disabled={pageSafe <= 1}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
            >
              <span className="material-symbols-outlined">chevron_left</span>
            </button>

            {paginationPages.map((p, idx) =>
              p === null ? (
                <span key={`ellipsis-${idx}`} className="px-2 text-slate-400">
                  ...
                </span>
              ) : (
                <button
                  key={p}
                  className={
                    p === pageSafe
                      ? "px-3 py-1 bg-primary text-white text-sm font-semibold rounded-lg"
                      : "px-3 py-1 text-sm font-semibold text-slate-600 hover:bg-slate-100 dark:hover:bg-slate-800 rounded-lg"
                  }
                  type="button"
                  onClick={() => setPage(p)}
                >
                  {p}
                </button>
              )
            )}

            <button
              className="p-2 border border-slate-200 rounded-lg text-slate-500 hover:bg-slate-100 disabled:opacity-50"
              type="button"
              disabled={pageSafe >= totalPages}
              onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
            >
              <span className="material-symbols-outlined">chevron_right</span>
            </button>
          </div>
        </div>
      </section>

      {/* Bottom cards */}
      <div className="mt-12 grid grid-cols-1 md:grid-cols-3 gap-6">
        <div className="bg-primary/5 border border-primary/10 rounded-xl p-6">
          <div className="size-10 rounded-lg bg-primary/20 flex items-center justify-center text-primary mb-4">
            <span className="material-symbols-outlined">analytics</span>
          </div>
          <h3 className="text-slate-900 font-bold mb-2">Accuracy Report</h3>
          <p className="text-sm text-slate-600 leading-relaxed">
            Your extraction accuracy average is <span className="text-primary font-bold">99.4%</span> across all frameworks.
          </p>
        </div>
        <div className="bg-slate-100 border border-slate-200 rounded-xl p-6">
          <div className="size-10 rounded-lg bg-slate-200 flex items-center justify-center text-slate-600 mb-4">
            <span className="material-symbols-outlined">cloud_upload</span>
          </div>
          <h3 className="text-slate-900 font-bold mb-2">Quick Upload</h3>
          <p className="text-sm text-slate-600 leading-relaxed">
            Drag and drop any financial statement to start a new analysis instantly.
          </p>
        </div>
        <div className="bg-slate-100 border border-slate-200 rounded-xl p-6">
          <div className="size-10 rounded-lg bg-slate-200 flex items-center justify-center text-slate-600 mb-4">
            <span className="material-symbols-outlined">description</span>
          </div>
          <h3 className="text-slate-900 font-bold mb-2">Framework Support</h3>
          <p className="text-sm text-slate-600 leading-relaxed">
            Sparkz currently supports IFRS, FRS 102, US GAAP, and 12 other local standards.
          </p>
        </div>
      </div>
    </main>
  );
}
