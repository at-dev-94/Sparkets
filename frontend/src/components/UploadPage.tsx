import type { ChangeEvent, FormEvent } from "react";
import type { Framework } from "../types";

interface UploadPageProps {
  companyName: string;
  framework: Framework;
  documentText: string;
  loading: boolean;
  previewLoading?: boolean;
  previewHint?: string | null;
  canSubmit: boolean;
  error: string | null;
  maxChars: number;
  selectedFileName: string | null;
  onCompanyChange: (value: string) => void;
  onFrameworkChange: (value: Framework) => void;
  onDocumentChange: (value: string) => void;
  onLoadSample: () => void;
  onFileChange: (event: ChangeEvent<HTMLInputElement>) => Promise<void>;
  onCancel: () => void;
  onSubmit: (event: FormEvent) => Promise<void>;
}

export function UploadPage(props: UploadPageProps) {
  const {
    companyName,
    framework,
    documentText,
    loading,
    previewLoading = false,
    previewHint = null,
    canSubmit,
    error,
    maxChars,
    selectedFileName,
    onCompanyChange,
    onFrameworkChange,
    onDocumentChange,
    onLoadSample,
    onFileChange,
    onCancel,
    onSubmit
  } = props;

  return (
    <main className="flex-1 flex flex-col items-center py-8 px-4 md:py-12">
      <div className="w-full max-w-3xl">
        <div className="mb-10">
          <div className="flex items-center justify-between mb-3">
            <span className="text-sm font-semibold text-primary uppercase tracking-wider">Step 1 of 4: Upload</span>
            <span className="text-sm font-medium text-slate-500">25% Complete</span>
          </div>
          <div className="w-full bg-slate-200 dark:bg-slate-800 h-2 rounded-full overflow-hidden">
            <div className="bg-primary h-full w-1/4 rounded-full transition-all duration-500"></div>
          </div>
          <p className="mt-3 text-sm text-slate-500 flex items-center gap-1">
            <span className="material-symbols-outlined text-sm">arrow_forward</span>
            Next: Data Extraction &amp; Verification
          </p>
        </div>

        <div className="bg-white dark:bg-slate-900/50 rounded-xl shadow-sm border border-slate-200 dark:border-slate-800 overflow-hidden">
          <div className="p-8 border-b border-slate-100 dark:border-slate-800">
            <h1 className="text-3xl font-extrabold text-slate-900 dark:text-white mb-2">
              Upload Financial Statements
            </h1>
            <p className="text-slate-500 dark:text-slate-400">
              Securely upload your company's latest financial documents for automated AI analysis.
            </p>
          </div>

          <form onSubmit={onSubmit}>
            <div className="p-8 space-y-8">
              <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                <div className="flex flex-col gap-2">
                  <label className="text-sm font-semibold text-slate-700 dark:text-slate-300" htmlFor="company-name">
                    Company Name
                  </label>
                  <input
                    id="company-name"
                    className="w-full h-11 px-4 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800/50 text-slate-900 dark:text-white focus:ring-2 focus:ring-primary focus:border-transparent outline-none transition-all"
                    placeholder="e.g. Sparkz Global Ltd"
                    type="text"
                    value={companyName}
                    onChange={(e) => onCompanyChange(e.target.value)}
                  />
                </div>

                <div className="flex flex-col gap-2">
                  <label className="text-sm font-semibold text-slate-700 dark:text-slate-300" htmlFor="accounting-framework">
                    Accounting Framework
                  </label>
                  <select
                    id="accounting-framework"
                    className="w-full h-11 px-4 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800/50 text-slate-900 dark:text-white focus:ring-2 focus:ring-primary focus:border-transparent outline-none transition-all"
                    value={framework}
                    onChange={(e) => onFrameworkChange(e.target.value as Framework)}
                  >
                    <option value="IFRS">IFRS</option>
                    <option value="FRS102">FRS102</option>
                    <option value="FRS102(1A)">FRS102(1A)</option>
                    <option value="FRS105">FRS105</option>
                  </select>
                </div>
              </div>

              <div className="flex flex-col">
                <label className="text-sm font-semibold text-slate-700 dark:text-slate-300 mb-2">Upload Documents</label>

                <div className="group relative flex flex-col items-center justify-center border-2 border-dashed border-slate-300 dark:border-slate-700 hover:border-primary dark:hover:border-primary bg-slate-50 dark:bg-slate-800/30 rounded-xl px-10 py-16 transition-all cursor-pointer">
                  <div className="bg-primary/10 text-primary p-4 rounded-full mb-4 group-hover:scale-110 transition-transform">
                    <span className="material-symbols-outlined text-4xl">cloud_upload</span>
                  </div>
                  <div className="text-center">
                    <p className="text-lg font-bold text-slate-900 dark:text-white mb-1">Drag and drop files here</p>
                    <p className="text-sm text-slate-500 dark:text-slate-400 mb-6">
                      PDF, DOCX (Max 20MB per file)
                    </p>
                  </div>
                  <button
                    type="button"
                    className="bg-primary hover:bg-primary/90 text-white font-bold py-2.5 px-6 rounded-lg text-sm transition-colors shadow-lg shadow-primary/20 flex items-center gap-2"
                    onClick={() => {
                      const input = document.getElementById("upload-file-input") as HTMLInputElement | null;
                      input?.click();
                    }}
                    disabled={loading || previewLoading}
                  >
                    <span className="material-symbols-outlined text-sm">attach_file</span>
                    Browse Files
                  </button>
                  <input
                    id="upload-file-input"
                    className="absolute inset-0 opacity-0 cursor-pointer"
                    type="file"
                    accept=".pdf,.doc,.docx,.csv,.txt,.md,.json,application/pdf,application/msword,application/vnd.openxmlformats-officedocument.wordprocessingml.document,text/csv,text/plain"
                    onChange={onFileChange}
                  />
                </div>

                {previewLoading && <p className="mt-3 text-sm text-slate-500">Extracting text from your document…</p>}
                {selectedFileName && (
                  <p className="mt-3 text-sm text-slate-500">
                    Selected file: <span className="font-semibold text-slate-700 dark:text-slate-200">{selectedFileName}</span>
                  </p>
                )}
                {previewHint && <p className="mt-2 text-sm text-amber-700">{previewHint}</p>}
                {error && <p className="mt-2 text-sm text-red-600 font-semibold">{error}</p>}

                {/* Keep extracted text box for transparency/editing, but style it softly below the upload card */}
                <div className="mt-6">
                  <label className="text-sm font-semibold text-slate-700 dark:text-slate-300 mb-2 block" htmlFor="doc">
                    Extracted text preview (editable)
                  </label>
                  <textarea
                    id="doc"
                    key={selectedFileName ?? "typed"}
                    className="w-full min-h-[220px] rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-4 py-3 text-sm text-slate-900 dark:text-slate-100 outline-none focus:ring-2 focus:ring-primary/20 focus:border-primary"
                    value={documentText}
                    onChange={(e) => onDocumentChange(e.target.value)}
                    disabled={previewLoading}
                    aria-busy={previewLoading}
                    placeholder="Extracted sentences from your PDF appear here, or paste/type financial statement text."
                  />
                  <div className="mt-2 flex items-center justify-between gap-3 flex-wrap">
                    <p className="text-xs text-slate-500">
                      Text limit shown: {maxChars.toLocaleString()} chars (longer files may be truncated for display).
                    </p>
                    <button
                      type="button"
                      className="text-xs font-bold text-primary hover:opacity-80"
                      onClick={onLoadSample}
                      disabled={loading || previewLoading}
                    >
                      Load Sample
                    </button>
                  </div>
                </div>
              </div>

              <div className="flex items-center gap-3 p-4 bg-primary/5 dark:bg-primary/10 border border-primary/10 rounded-lg">
                <span className="material-symbols-outlined text-primary">security</span>
                <div className="text-xs text-slate-600 dark:text-slate-400">
                  Your data is encrypted with enterprise-grade SSL. We comply with GDPR and SOC2 standards to ensure your
                  financial data remains private and secure.
                </div>
              </div>
            </div>

            <div className="p-8 bg-slate-50 dark:bg-slate-800/50 flex justify-between items-center">
              <button
                type="button"
                className="text-slate-500 hover:text-slate-700 dark:text-slate-400 dark:hover:text-slate-200 font-bold text-sm transition-colors"
                onClick={onCancel}
                disabled={loading || previewLoading}
              >
                Cancel
              </button>
              <div className="flex gap-4">
                <button
                  type="button"
                  className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-300 px-6 py-2.5 rounded-lg text-sm font-bold hover:bg-slate-50 transition-colors"
                  disabled
                >
                  Save Draft
                </button>
                <button
                  type="submit"
                  className="bg-primary hover:bg-primary/90 text-white px-8 py-2.5 rounded-lg text-sm font-bold transition-all shadow-md disabled:opacity-60"
                  disabled={!canSubmit || loading || previewLoading}
                >
                  {loading ? "Analyzing..." : previewLoading ? "Loading preview…" : "Continue to Extraction"}
                </button>
              </div>
            </div>
          </form>
        </div>

        <div className="mt-8 flex justify-center gap-12 text-slate-400">
          <div className="flex items-center gap-2 grayscale hover:grayscale-0 transition-all opacity-60">
            <span className="material-symbols-outlined">verified_user</span>
            <span className="text-xs font-semibold uppercase tracking-widest">Secure Cloud</span>
          </div>
          <div className="flex items-center gap-2 grayscale hover:grayscale-0 transition-all opacity-60">
            <span className="material-symbols-outlined">encrypted</span>
            <span className="text-xs font-semibold uppercase tracking-widest">256-Bit SSL</span>
          </div>
          <div className="flex items-center gap-2 grayscale hover:grayscale-0 transition-all opacity-60">
            <span className="material-symbols-outlined">gpp_good</span>
            <span className="text-xs font-semibold uppercase tracking-widest">Privacy First</span>
          </div>
        </div>
      </div>
    </main>
  );
}
