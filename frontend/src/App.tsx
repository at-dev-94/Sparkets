import { useEffect, useMemo, useRef, useState, type ChangeEvent, type FormEvent } from "react";
import { analyzeDocument, analyzeUploadedFile, exportCsvReport, exportPdfReport, extractPreviewText } from "./api";
import { MAX_DOCUMENT_CHARS, SAMPLE_TEXT } from "./constants";
import { AppHeader } from "./components/AppHeader";
import { AuthPage } from "./components/AuthPage";
import { BillingPage } from "./components/BillingPage";
import { DashboardPage } from "./components/DashboardPage";
import { ExportModal } from "./components/ExportModal";
import { HistoryPage } from "./components/HistoryPage";
import { LandingPage } from "./components/LandingPage";
import { ProcessingModal } from "./components/ProcessingModal";
import { ResultsPage } from "./components/ResultsPage";
import { UploadPage } from "./components/UploadPage";
import type { AnalyzeResponse, ChecklistResult, DisclosureStatus, Framework, HistoryEntry, HistoryStatus, View } from "./types";
import "./styles.css";

const HISTORY_STORAGE_KEY = "sparkz_history_entries_v1";

type HistoryRetryInput =
  | { kind: "text"; documentText: string }
  | { kind: "file"; file: File };

function makeDummyChecklistResult(
  id: string,
  requirement: string,
  status: DisclosureStatus,
  score: number,
  evidence: string
): ChecklistResult {
  return { id, requirement, status, score, evidence };
}

function makeDummyAnalysis(
  companyName: string,
  framework: Framework,
  totals: { total: number; missing: number; partial: number; fullyMet: number }
): AnalyzeResponse {
  const results: ChecklistResult[] = [];
  let i = 1;

  for (let m = 0; m < totals.missing; m++) {
    const id = `${framework}-${i++}`;
    results.push(
      makeDummyChecklistResult(
        id,
        `Disclosure requirement ${id}`,
        "Missing",
        0,
        "No evidence found in uploaded documents."
      )
    );
  }
  for (let p = 0; p < totals.partial; p++) {
    const id = `${framework}-${i++}`;
    results.push(
      makeDummyChecklistResult(
        id,
        `Disclosure requirement ${id}`,
        "Partially Met",
        50,
        "Partial evidence snippet found in the uploaded document."
      )
    );
  }
  for (let f = 0; f < totals.fullyMet; f++) {
    const id = `${framework}-${i++}`;
    results.push(
      makeDummyChecklistResult(
        id,
        `Disclosure requirement ${id}`,
        "Fully Met",
        100,
        "Evidence snippet found in the uploaded document."
      )
    );
  }

  return {
    companyName,
    framework,
    redactedPreview: "Redacted preview placeholder (seed data).",
    pipeline: { retrieval: "pinecone", chunkCount: 6, pineconeIndex: "sparkz-index", pineconeNamespace: "sparkz" },
    totals,
    results,
  };
}

function seedHistoryEntries(): HistoryEntry[] {
  const seed: HistoryEntry[] = [
    {
      id: "seed-acme",
      companyName: "Acme Global Ltd",
      framework: "IFRS" as const,
      dateUploaded: "2023-10-24T12:00:00.000Z",
      status: "Completed" as const,
      missingCount: 0,
      analysis: makeDummyAnalysis("Acme Global Ltd", "IFRS", { total: 5, missing: 0, partial: 1, fullyMet: 4 }),
    },
    {
      id: "seed-northwind",
      companyName: "Northwind Trading",
      framework: "FRS102" as const,
      dateUploaded: "2023-10-23T12:00:00.000Z",
      status: "Processing" as const,
      missingCount: null,
    },
    {
      id: "seed-stellar",
      companyName: "Stellar Innovations",
      framework: "IFRS" as const,
      dateUploaded: "2023-10-21T12:00:00.000Z",
      status: "Completed" as const,
      missingCount: 14,
      analysis: makeDummyAnalysis("Stellar Innovations", "IFRS", { total: 20, missing: 14, partial: 3, fullyMet: 3 }),
    },
    {
      id: "seed-nexus",
      companyName: "Nexus Logistics",
      framework: "FRS105" as const,
      dateUploaded: "2023-10-20T12:00:00.000Z",
      status: "Failed" as const,
      missingCount: null,
      errorMessage: "Seeded failed analysis (no input stored).",
    },
    {
      id: "seed-peak",
      companyName: "Peak Software",
      framework: "IFRS" as const,
      dateUploaded: "2023-10-18T12:00:00.000Z",
      status: "Completed" as const,
      missingCount: 2,
      analysis: makeDummyAnalysis("Peak Software", "IFRS", { total: 7, missing: 2, partial: 2, fullyMet: 3 }),
    },
  ];

  // Add a few more completed rows so pagination feels real.
  for (let idx = 0; idx < 12; idx++) {
    const n = idx + 1;
    const companyName = `Company ${n} Pvt Ltd`;
    const framework: Framework = idx % 3 === 0 ? "IFRS" : idx % 3 === 1 ? "FRS102" : "FRS105";
    const missing = idx % 5;
    const partial = (idx + 1) % 4;
    const fullyMet = Math.max(1, 4 - missing - partial);
    const total = missing + partial + fullyMet;
    seed.push({
      id: `seed-extra-${idx}`,
      companyName,
      framework,
      dateUploaded: new Date(Date.parse("2023-10-10T12:00:00.000Z") + idx * 86400000).toISOString(),
      status: "Completed",
      missingCount: missing,
      analysis: makeDummyAnalysis(companyName, framework, { total, missing, partial, fullyMet }),
    });
  }

  return seed;
}

function loadHistoryEntries(): HistoryEntry[] {
  try {
    if (typeof window === "undefined") return seedHistoryEntries();
    const raw = window.localStorage.getItem(HISTORY_STORAGE_KEY);
    if (!raw) return seedHistoryEntries();
    const parsed = JSON.parse(raw) as HistoryEntry[];
    if (!Array.isArray(parsed)) return seedHistoryEntries();
    return parsed;
  } catch {
    return seedHistoryEntries();
  }
}

export default function App() {
  const [view, setView] = useState<View>("landing");
  const [companyName, setCompanyName] = useState("ExampleTech Solutions Ltd");
  const [framework, setFramework] = useState<Framework>("IFRS");
  const [documentText, setDocumentText] = useState(SAMPLE_TEXT);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [result, setResult] = useState<AnalyzeResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [showExport, setShowExport] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewHint, setPreviewHint] = useState<string | null>(null);

  const retryInputsRef = useRef<Record<string, HistoryRetryInput>>({});
  const [historyEntries, setHistoryEntries] = useState<HistoryEntry[]>(() => loadHistoryEntries());

  useEffect(() => {
    try {
      window.localStorage.setItem(HISTORY_STORAGE_KEY, JSON.stringify(historyEntries));
    } catch {
      // If storage is full, keep the UI working in-memory.
    }
  }, [historyEntries]);

  const canSubmit = useMemo(
    () =>
      !previewLoading &&
      companyName.trim().length > 1 &&
      (Boolean(selectedFile) || (documentText.trim().length > 50 && documentText.length <= MAX_DOCUMENT_CHARS)),
    [companyName, documentText, selectedFile, previewLoading]
  );

  async function onFileChange(event: ChangeEvent<HTMLInputElement>): Promise<void> {
    const file = event.target.files?.[0];
    if (!file) return;

    const lowerName = file.name.toLowerCase();
    const isSupported =
      lowerName.endsWith(".pdf") ||
      lowerName.endsWith(".doc") ||
      lowerName.endsWith(".docx") ||
      lowerName.endsWith(".csv") ||
      lowerName.endsWith(".txt") ||
      lowerName.endsWith(".md") ||
      lowerName.endsWith(".json");

    if (!isSupported) {
      setError("Unsupported file type. Use PDF, DOC, DOCX, CSV, TXT, MD, or JSON.");
      event.target.value = "";
      return;
    }

    setPreviewHint(null);
    setError(null);

    const needsServerExtract =
      lowerName.endsWith(".pdf") ||
      lowerName.endsWith(".doc") ||
      lowerName.endsWith(".docx");

    if (
      lowerName.endsWith(".txt") ||
      lowerName.endsWith(".csv") ||
      lowerName.endsWith(".md") ||
      lowerName.endsWith(".json")
    ) {
      const text = await file.text();
      if (text.length > MAX_DOCUMENT_CHARS) {
        setError(`Uploaded text is too large (${text.length.toLocaleString()} chars).`);
        event.target.value = "";
        return;
      }
      setDocumentText(text);
      setSelectedFile(file);
      return;
    }

    if (needsServerExtract) {
      setDocumentText("");
      setSelectedFile(file);
      setPreviewLoading(true);
      try {
        const preview = await extractPreviewText(file);
        setDocumentText(preview.text);
        if (preview.emptyExtraction) {
          setPreviewHint(
            "No extractable text in this file (e.g. scanned PDF). Analysis may still run on the file if you submit."
          );
        } else if (preview.truncated) {
          setPreviewHint(
            `Showing the first ${MAX_DOCUMENT_CHARS.toLocaleString()} characters in the box. The full file is still used when you submit with this file selected.`
          );
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : "Could not extract text from file");
        event.target.value = "";
        setSelectedFile(null);
        return;
      } finally {
        setPreviewLoading(false);
      }
      return;
    }
  }

  async function onSubmit(event: FormEvent): Promise<void> {
    event.preventDefault();
    setLoading(true);
    setError(null);

    const historyId = crypto.randomUUID();
    const nowIso = new Date().toISOString();
    const retryInput: HistoryRetryInput = selectedFile
      ? { kind: "file", file: selectedFile }
      : { kind: "text", documentText };

    retryInputsRef.current[historyId] = retryInput;
    setHistoryEntries((prev) => [
      {
        id: historyId,
        companyName,
        framework,
        dateUploaded: nowIso,
        status: "Processing",
        missingCount: null,
      },
      ...prev,
    ]);

    let data: AnalyzeResponse | null = null;
    try {
      data = selectedFile
        ? await analyzeUploadedFile(companyName, framework, selectedFile)
        : await analyzeDocument({ companyName, framework, documentText });
      setResult(data);

      setHistoryEntries((prev) =>
        prev.map((e) =>
          e.id === historyId
            ? {
                ...e,
                status: "Completed",
                missingCount: data!.totals.missing,
                analysis: data!,
                errorMessage: undefined,
              }
            : e
        )
      );
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Unexpected error";
      setError(msg);
      setHistoryEntries((prev) =>
        prev.map((e) =>
          e.id === historyId
            ? {
                ...e,
                status: "Failed",
                missingCount: null,
                analysis: undefined,
                errorMessage: msg,
              }
            : e
        )
      );
    } finally {
      setLoading(false);

      // Immediately switch to results when the analysis completes,
      // in the same state update cycle as closing the processing modal.
      if (data) setView("results");
    }
  }

  async function downloadCsvForAnalysis(analysis: AnalyzeResponse): Promise<void> {
    setExporting(true);
    setError(null);
    try {
      const blob = await exportCsvReport(analysis);
      const url = URL.createObjectURL(blob);
      const safeCompany = analysis.companyName.replace(/[^a-zA-Z0-9_-]/g, "_");
      const link = document.createElement("a");
      link.href = url;
      link.download = `sparkz_report_${safeCompany}.csv`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
      setShowExport(false);
    } finally {
      setExporting(false);
    }
  }

  async function downloadPdfForAnalysis(analysis: AnalyzeResponse): Promise<void> {
    setExporting(true);
    setError(null);
    try {
      const blob = await exportPdfReport(analysis);
      const url = URL.createObjectURL(blob);
      const safeCompany = analysis.companyName.replace(/[^a-zA-Z0-9_-]/g, "_");
      const link = document.createElement("a");
      link.href = url;
      link.download = `sparkz_report_${safeCompany}.pdf`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
      setShowExport(false);
    } finally {
      setExporting(false);
    }
  }

  async function onDownloadCsv(): Promise<void> {
    if (!result) return;
    try {
      await downloadCsvForAnalysis(result);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to export report");
    }
  }

  async function onDownloadPdf(): Promise<void> {
    if (!result) return;
    try {
      await downloadPdfForAnalysis(result);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to export report");
    }
  }

  function viewHistoryAnalysis(analysis: AnalyzeResponse): void {
    setResult(analysis);
    setView("results");
  }

  function deleteHistoryEntry(id: string): void {
    delete retryInputsRef.current[id];
    setHistoryEntries((prev) => prev.filter((e) => e.id !== id));
  }

  async function retryHistoryEntry(id: string): Promise<void> {
    const entry = historyEntries.find((e) => e.id === id);
    const input = retryInputsRef.current[id];
    if (!entry || !input) {
      throw new Error("Retry input is not available for this analysis.");
    }

    setHistoryEntries((prev) =>
      prev.map((e) =>
        e.id === id ? { ...e, status: "Processing", missingCount: null, analysis: undefined, errorMessage: undefined } : e
      )
    );

    setLoading(true);
    setError(null);

    try {
      const data =
        input.kind === "file"
          ? await analyzeUploadedFile(entry.companyName, entry.framework, input.file)
          : await analyzeDocument({ companyName: entry.companyName, framework: entry.framework, documentText: input.documentText });

      setHistoryEntries((prev) =>
        prev.map((e) =>
          e.id === id
            ? { ...e, status: "Completed", missingCount: data.totals.missing, analysis: data, errorMessage: undefined }
            : e
        )
      );
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Retry failed";
      setHistoryEntries((prev) =>
        prev.map((e) => (e.id === id ? { ...e, status: "Failed", missingCount: null, analysis: undefined, errorMessage: msg } : e))
      );
      throw err instanceof Error ? err : new Error(msg);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="page">
      {view !== "landing" && view !== "auth" && (
        <AppHeader view={view} hasResult={Boolean(result)} onNavigate={setView} />
      )}

      {view === "landing" && (
        <LandingPage onStart={() => setView("auth")} onTryMvp={() => setView("upload")} />
      )}

      {view === "auth" && (
        <AuthPage onBack={() => setView("landing")} onSuccess={() => setView("dashboard")} />
      )}

      {view === "dashboard" && (
        <DashboardPage
          onNewAnalysis={() => setView("upload")}
          onViewHistory={() => setView("history")}
        />
      )}

      {view === "history" && (
        <HistoryPage
          onNewAnalysis={() => setView("upload")}
          entries={historyEntries}
          onViewAnalysis={viewHistoryAnalysis}
          onDownloadCsv={downloadCsvForAnalysis}
          onRetryAnalysis={retryHistoryEntry}
          onDeleteAnalysis={deleteHistoryEntry}
        />
      )}

      {view === "upload" && (
        <UploadPage
          companyName={companyName}
          framework={framework}
          documentText={documentText}
          loading={loading}
          previewLoading={previewLoading}
          previewHint={previewHint}
          canSubmit={canSubmit}
          error={error}
          maxChars={MAX_DOCUMENT_CHARS}
          selectedFileName={selectedFile?.name ?? null}
          onCompanyChange={setCompanyName}
          onFrameworkChange={setFramework}
          onDocumentChange={(value) => {
            setDocumentText(value);
            setSelectedFile(null);
            setPreviewHint(null);
          }}
          onLoadSample={() => {
            setDocumentText(SAMPLE_TEXT);
            setSelectedFile(null);
            setPreviewHint(null);
          }}
          onFileChange={onFileChange}
          onCancel={() => setView("dashboard")}
          onSubmit={onSubmit}
        />
      )}

      {view === "results" && result && (
        <ResultsPage
          result={result}
          onExport={() => setShowExport(true)}
          onNewAnalysis={() => setView("upload")}
        />
      )}

      {view === "billing" && <BillingPage />}

      <ProcessingModal open={loading} />
      <ExportModal
        open={showExport}
        exporting={exporting}
        onDownloadCsv={onDownloadCsv}
        onDownloadPdf={onDownloadPdf}
        onClose={() => setShowExport(false)}
      />
    </div>
  );
}
