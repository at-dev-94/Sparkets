interface ExportModalProps {
  open: boolean;
  exporting: boolean;
  onDownloadCsv: () => Promise<void>;
  onDownloadPdf: () => Promise<void>;
  onClose: () => void;
}

import { useState } from "react";

export function ExportModal({ open, exporting, onDownloadCsv, onDownloadPdf, onClose }: ExportModalProps) {
  if (!open) return null;

  type ExportFormat = "pdf" | "excel";

  return (
    <div
      className="fixed inset-0 z-[2200] flex items-center justify-center p-4 bg-slate-950/30"
      onClick={onClose}
      role="presentation"
    >
      <ExportModalContent
        exporting={exporting}
        onClose={onClose}
        onDownloadCsv={onDownloadCsv}
        onDownloadPdf={onDownloadPdf}
      />
    </div>
  );
}

function ExportModalContent({
  exporting,
  onClose,
  onDownloadCsv,
  onDownloadPdf,
}: {
  exporting: boolean;
  onClose: () => void;
  onDownloadCsv: () => Promise<void>;
  onDownloadPdf: () => Promise<void>;
}) {
  const [format, setFormat] = useState<"pdf" | "excel">("pdf");

  async function onDownload(): Promise<void> {
    if (format === "pdf") {
      await onDownloadPdf();
      return;
    }
    await onDownloadCsv();
  }

  return (
    <div
      className="relative w-full max-w-[560px] bg-white dark:bg-slate-900 rounded-xl shadow-2xl border border-slate-200 dark:border-slate-800 overflow-hidden"
      onClick={(event) => event.stopPropagation()}
      role="dialog"
      aria-modal="true"
      aria-label="Export Report"
    >
      <header className="flex items-center justify-between px-6 py-4 border-b border-slate-100 dark:border-slate-800">
        <div className="flex items-center gap-3">
          <div className="flex items-center justify-center size-10 rounded-lg bg-primary/10 text-primary">
            <span className="material-symbols-outlined text-2xl">ios_share</span>
          </div>
          <div>
            <h2 className="text-slate-900 dark:text-slate-100 text-lg font-bold leading-tight">Export Report</h2>
            <p className="text-slate-500 dark:text-slate-400 text-xs">Sparkz Compliance Engine</p>
          </div>
        </div>
        <button
          type="button"
          className="flex items-center justify-center size-8 rounded-full hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors text-slate-400"
          aria-label="Close"
          onClick={onClose}
          disabled={exporting}
        >
          <span className="material-symbols-outlined text-xl">close</span>
        </button>
      </header>

      <div className="p-6 space-y-6">
        <div className="space-y-1">
          <h3 className="text-xl font-bold text-slate-900 dark:text-slate-100">Prepare your export</h3>
          <p className="text-sm text-slate-500 dark:text-slate-400">
            Select your preferred format and review the modules included in this generation.
          </p>
        </div>

        <div className="space-y-3">
          <p className="text-sm font-semibold uppercase tracking-wider text-slate-400">Report Format</p>
          <div className="grid gap-3">
            <label className="group relative flex cursor-pointer items-center justify-between rounded-xl border-2 border-slate-100 dark:border-slate-800 p-4 hover:border-primary/50 transition-all has-[:checked]:border-primary has-[:checked]:bg-primary/5">
              <input
                className="hidden peer"
                name="format"
                type="radio"
                checked={format === "pdf"}
                onChange={() => setFormat("pdf")}
              />
              <div className="flex items-center gap-4">
                <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-slate-100 dark:bg-slate-800 group-hover:bg-primary/20 text-slate-600 dark:text-slate-400 group-has-[:checked]:text-primary group-has-[:checked]:bg-primary/20">
                  <span className="material-symbols-outlined">picture_as_pdf</span>
                </div>
                <div>
                  <p className="font-bold text-slate-900 dark:text-slate-100">PDF Report</p>
                  <p className="text-xs text-slate-500 dark:text-slate-400">Best for presentations and sharing</p>
                </div>
              </div>
              <div className="flex h-5 w-5 items-center justify-center rounded-full border-2 border-slate-300 dark:border-slate-600 peer-checked:border-primary peer-checked:bg-primary">
                <div className="h-2 w-2 rounded-full bg-white"></div>
              </div>
            </label>

            <label className="group relative flex cursor-pointer items-center justify-between rounded-xl border-2 border-slate-100 dark:border-slate-800 p-4 hover:border-primary/50 transition-all has-[:checked]:border-primary has-[:checked]:bg-primary/5">
              <input
                className="hidden peer"
                name="format"
                type="radio"
                checked={format === "excel"}
                onChange={() => setFormat("excel")}
              />
              <div className="flex items-center gap-4">
                <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-slate-100 dark:bg-slate-800 group-hover:bg-primary/20 text-slate-600 dark:text-slate-400 group-has-[:checked]:text-primary group-has-[:checked]:bg-primary/20">
                  <span className="material-symbols-outlined">table_chart</span>
                </div>
                <div>
                  <p className="font-bold text-slate-900 dark:text-slate-100">Excel Spreadsheet</p>
                  <p className="text-xs text-slate-500 dark:text-slate-400">Best for data analysis and raw logs</p>
                </div>
              </div>
              <div className="flex h-5 w-5 items-center justify-center rounded-full border-2 border-slate-300 dark:border-slate-600 peer-checked:border-primary peer-checked:bg-primary">
                <div className="h-2 w-2 rounded-full bg-white"></div>
              </div>
            </label>
          </div>
        </div>

        <div className="space-y-3 bg-slate-50 dark:bg-slate-800/50 p-4 rounded-xl">
          <p className="text-sm font-semibold uppercase tracking-wider text-slate-400">Included in Report</p>
          <div className="space-y-2">
            <div className="flex items-center gap-3 text-slate-700 dark:text-slate-300">
              <span className="material-symbols-outlined text-primary text-xl">check_circle</span>
              <span className="text-sm font-medium">Executive Summary</span>
            </div>
            <div className="flex items-center gap-3 text-slate-700 dark:text-slate-300">
              <span className="material-symbols-outlined text-primary text-xl">check_circle</span>
              <span className="text-sm font-medium">Full Compliance Table</span>
            </div>
            <div className="flex items-center gap-3 text-slate-700 dark:text-slate-300">
              <span className="material-symbols-outlined text-primary text-xl">check_circle</span>
              <span className="text-sm font-medium">AI Evidence Notes</span>
            </div>
          </div>
        </div>
      </div>

      <footer className="flex items-center justify-end gap-3 px-6 py-4 bg-slate-50 dark:bg-slate-800/50 border-t border-slate-100 dark:border-slate-800">
        <button
          type="button"
          className="px-4 py-2 text-sm font-bold text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white transition-colors"
          onClick={onClose}
          disabled={exporting}
        >
          Cancel
        </button>
        <button
          type="button"
          className="flex items-center gap-2 px-6 py-2.5 bg-primary text-white rounded-lg font-bold text-sm shadow-lg shadow-primary/20 hover:opacity-90 transition-all active:scale-95 disabled:opacity-60"
          onClick={onDownload}
          disabled={exporting}
        >
          <span className="material-symbols-outlined text-lg">download</span>
          {exporting ? "Preparing..." : "Download Report"}
        </button>
      </footer>
    </div>
  );
}
