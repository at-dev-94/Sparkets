import type { AnalyzeRequest, AnalyzeResponse } from "./types";

/** Empty = same-origin in dev (Vite proxies `/api` → FastAPI). Set `VITE_API_BASE` for production builds. */
const API_BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? "";

const NETWORK_ERROR_HINT = import.meta.env.DEV
  ? " Start the API on port 8001 (e.g. cd frontend && npm run api) in one terminal, then npm run dev in another — ports must match frontend/.env.development VITE_PROXY_TARGET (default http://127.0.0.1:8001)."
  : " Check VITE_API_BASE and that the API server is running and reachable.";

/**
 * Wraps fetch so connection errors (backend down, wrong port) are not shown only as "Failed to fetch".
 */
async function apiFetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  try {
    return await fetch(input, init);
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    const looksNetwork =
      err instanceof TypeError || /failed to fetch|networkerror|load failed|network request failed/i.test(msg);
    if (looksNetwork) {
      throw new Error(
        `Cannot reach the API server.${NETWORK_ERROR_HINT} (Underlying error: ${msg})`
      );
    }
    throw err;
  }
}

export interface ExtractPreviewResponse {
  text: string;
  truncated: boolean;
  extractedLength: number;
  previewLength: number;
  emptyExtraction?: boolean;
}

/** Server-side text extraction for dashboard preview (PDF, DOC, DOCX, CSV, TXT, …). */
export async function extractPreviewText(file: File): Promise<ExtractPreviewResponse> {
  const formData = new FormData();
  formData.append("file", file);

  const response = await apiFetch(`${API_BASE}/api/extract-preview`, {
    method: "POST",
    body: formData
  });

  if (!response.ok) {
    if (response.status === 404) {
      throw new Error(
        "POST /api/extract-preview not found — the API is an old process. Stop uvicorn and restart (e.g. cd frontend && npm run api) so it loads the latest backend-python/app.py."
      );
    }
    const text = await response.text();
    throw new Error(text || "Failed to extract text from file");
  }

  return response.json() as Promise<ExtractPreviewResponse>;
}

export async function analyzeDocument(payload: AnalyzeRequest): Promise<AnalyzeResponse> {
  const response = await apiFetch(`${API_BASE}/api/analyze`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload)
  });

  if (!response.ok) {
    const text = await response.text();
    throw new Error(text || "Failed to analyze disclosure checklist");
  }

  return response.json() as Promise<AnalyzeResponse>;
}

export async function analyzeUploadedFile(
  companyName: string,
  framework: AnalyzeRequest["framework"],
  file: File
): Promise<AnalyzeResponse> {
  const formData = new FormData();
  formData.append("companyName", companyName);
  formData.append("framework", framework);
  formData.append("file", file);

  const response = await apiFetch(`${API_BASE}/api/analyze-upload`, {
    method: "POST",
    body: formData
  });

  if (!response.ok) {
    const text = await response.text();
    throw new Error(text || "Failed to analyze uploaded file");
  }

  return response.json() as Promise<AnalyzeResponse>;
}

export async function exportCsvReport(analysis: AnalyzeResponse): Promise<Blob> {
  const response = await apiFetch(`${API_BASE}/api/export/csv`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(analysis)
  });

  if (!response.ok) {
    const text = await response.text();
    throw new Error(text || "Failed to export CSV report");
  }

  return response.blob();
}

export async function exportPdfReport(analysis: AnalyzeResponse): Promise<Blob> {
  const response = await apiFetch(`${API_BASE}/api/export/pdf`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(analysis)
  });

  if (!response.ok) {
    const text = await response.text();
    throw new Error(text || "Failed to export PDF report");
  }

  return response.blob();
}
