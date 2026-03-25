export type Framework = "IFRS" | "FRS102" | "FRS102(1A)" | "FRS105";

export type DisclosureStatus = "Missing" | "Partially Met" | "Fully Met";

export interface AnalyzeRequest {
  companyName: string;
  framework: Framework;
  documentText: string;
}

export interface ChecklistResult {
  id: string;
  requirement: string;
  status: DisclosureStatus;
  score: number;
  evidence: string;
}

export interface AnalyzeResponse {
  companyName: string;
  framework: Framework;
  redactedPreview: string;
  pipeline?: {
    retrieval?: string;
    chunkCount?: number;
    documentId?: string;
    pineconeIndex?: string | null;
    pineconeNamespace?: string | null;
  };
  totals: {
    total: number;
    missing: number;
    partial: number;
    fullyMet: number;
  };
  results: ChecklistResult[];
}

export type HistoryStatus = "Completed" | "Processing" | "Failed";

export interface HistoryEntry {
  id: string;
  companyName: string;
  framework: Framework;
  dateUploaded: string; // ISO string
  status: HistoryStatus;
  missingCount: number | null; // null for Processing/Failed
  // Only present for completed analyses.
  analysis?: AnalyzeResponse;
  errorMessage?: string;
}

export type View =
  | "landing"
  | "auth"
  | "dashboard"
  | "history"
  | "upload"
  | "results"
  | "billing";
