from __future__ import annotations

import asyncio
import csv
import hashlib
import io
import json
import math
import os
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from dotenv import load_dotenv
from docx import Document
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel, Field
from pypdf import PdfReader

try:
    import pypdfium2 as pdfium
except Exception:  # noqa: BLE001
    pdfium = None

try:
    import easyocr
except Exception:  # noqa: BLE001
    easyocr = None

try:
    from pinecone import Pinecone
except Exception:  # noqa: BLE001
    Pinecone = None

load_dotenv()


app = FastAPI(title="Sparkz Python AI Engine", version="1.2.0")

# CORS (dev-friendly; default Vite origin)
_cors_default = "http://localhost:5173,http://127.0.0.1:5173"
_cors_raw = os.getenv("CORS_ORIGINS", _cors_default).strip()
if _cors_raw == "*":
    _cors_origins: list[str] = ["*"]
else:
    _cors_origins = [o.strip() for o in _cors_raw.split(",") if o.strip()] or _cors_default.split(",")
_cors_wildcard = _cors_origins == ["*"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=not _cors_wildcard,
    allow_methods=["*"],
    allow_headers=["*"],
)


# -------------------- ENV --------------------
PINECONE_API_KEY = os.getenv("PINECONE_API_KEY", "").strip()
PINECONE_INDEX_NAME = os.getenv("PINECONE_INDEX_NAME", "sparkz-disclosures").strip()
PINECONE_NAMESPACE = os.getenv("PINECONE_NAMESPACE", "default").strip()
PINECONE_HOST = os.getenv("PINECONE_HOST", "").strip()

EMBEDDING_DIM = int(os.getenv("EMBEDDING_DIM", "256"))
RETRIEVAL_TOP_K = int(os.getenv("RETRIEVAL_TOP_K", "3"))
CHECKLIST_MAX_ITEMS = int(os.getenv("CHECKLIST_MAX_ITEMS", "300"))

MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", str(20 * 1024 * 1024)))
DOCUMENT_TEXT_MAX_CHARS = int(os.getenv("DOCUMENT_TEXT_MAX_CHARS", "300000"))

ENABLE_OCR_FALLBACK = os.getenv("ENABLE_OCR_FALLBACK", "true").strip().lower() in {"1", "true", "yes", "on"}
OCR_LANG = os.getenv("OCR_LANG", "eng")
OCR_DPI = int(os.getenv("OCR_DPI", "200"))
OCR_MAX_PAGES = int(os.getenv("OCR_MAX_PAGES", "40"))
OCR_USE_GPU = os.getenv("OCR_USE_GPU", "false").strip().lower() in {"1", "true", "yes", "on"}
PREVIEW_MAX_PAGES = int(os.getenv("PREVIEW_MAX_PAGES", "6"))
PREVIEW_OCR_MAX_PAGES = int(os.getenv("PREVIEW_OCR_MAX_PAGES", "3"))
EXTRACTION_CACHE_TTL_SECONDS = int(os.getenv("EXTRACTION_CACHE_TTL_SECONDS", "900"))

# Optional LLM evaluator (kept off by default; heuristic always works)
ENABLE_LLM_EVALUATION = os.getenv("ENABLE_LLM_EVALUATION", "false").strip().lower() in {"1", "true", "yes", "on"}
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip()
OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").strip().rstrip("/")

if not PINECONE_API_KEY:
    raise RuntimeError("PINECONE_API_KEY is required. Vector data is stored only in Pinecone.")
if Pinecone is None:
    raise RuntimeError("pinecone package is required. Install with: pip install pinecone")


@dataclass
class _ExtractionCacheEntry:
    extracted_text: str
    created_at_ts: float


_extraction_cache: dict[str, _ExtractionCacheEntry] = {}


# -------------------- MODELS --------------------
class ChecklistItem(BaseModel):
    id: str
    framework: str
    requirement: str
    keywords: list[str] = Field(default_factory=list)


class AnalyzeFrontendBody(BaseModel):
    companyName: str
    framework: str
    documentText: str


class DisclosureResult(BaseModel):
    id: str
    requirement: str
    status: Literal["Missing", "Partially Met", "Fully Met"]
    score: float
    evidence: str


class AnalyzeResponse(BaseModel):
    companyName: str
    framework: str
    redactedPreview: str
    pipeline: dict[str, Any] = Field(default_factory=dict)
    totals: dict[str, int]
    results: list[DisclosureResult]


class ExportApiBody(BaseModel):
    companyName: str
    framework: str
    totals: dict[str, Any]
    results: list[dict[str, Any]]


# -------------------- CHECKLIST JSON LOADING --------------------
DATABASE_DIR = Path(__file__).resolve().parent / "database"
FRAMEWORK_JSON_FILES: dict[str, str] = {
    "IFRS": "ifrs.json",
    "FRS102": "frs102.json",
    "FRS102(1A)": "frs102_1a.json",
    "FRS105": "frs105.json",
}

_framework_checklist_cache: dict[str, list[ChecklistItem]] = {}


def normalize_framework(framework: str) -> str:
    raw = str(framework or "").strip().upper()
    normalized = re.sub(r"[\s_]+", "", raw)
    if normalized in {"FRS1021A", "FRS102(1A)"}:
        return "FRS102(1A)"
    if normalized in {"FRS102", "FRS105", "IFRS"}:
        return normalized
    return raw


def extract_keywords(requirement: str, max_keywords: int = 6) -> list[str]:
    words = re.findall(r"[a-zA-Z][a-zA-Z0-9_]+", requirement.lower())
    deduped: list[str] = []
    seen: set[str] = set()
    for word in words:
        if len(word) < 4:
            continue
        if word in seen:
            continue
        seen.add(word)
        deduped.append(word)
        if len(deduped) >= max_keywords:
            break
    return deduped


def load_checklist_items_for_framework(framework: str) -> list[ChecklistItem]:
    normalized = normalize_framework(framework)
    if normalized in _framework_checklist_cache:
        return _framework_checklist_cache[normalized]

    file_name = FRAMEWORK_JSON_FILES.get(normalized)
    if not file_name:
        raise HTTPException(status_code=400, detail=f"Unsupported framework: {framework}")

    json_path = DATABASE_DIR / file_name
    if not json_path.exists():
        raise HTTPException(status_code=500, detail=f"Checklist database file not found: {json_path.name}")

    payload = json.loads(json_path.read_text(encoding="utf-8"))
    workbooks = payload.get("workbooks", [])

    parsed: list[ChecklistItem] = []
    seen_ids: set[str] = set()

    for workbook in workbooks:
        for sheet in workbook.get("sheets", []):
            for row in sheet.get("rows", []):
                if not isinstance(row, list) or len(row) < 2:
                    continue
                raw_id = "" if row[0] is None else str(row[0]).strip()
                requirement = "" if row[1] is None else str(row[1]).strip()
                if not raw_id or not requirement:
                    continue

                # Skip headers/non-items
                rlow = requirement.lower()
                if rlow == "ifrs" or "disclosure checklist" in rlow:
                    continue
                if len(requirement) < 8:
                    continue

                item_key = f"{normalized}:{raw_id}:{requirement[:80]}"
                if item_key in seen_ids:
                    continue
                seen_ids.add(item_key)

                parsed.append(
                    ChecklistItem(
                        id=raw_id,
                        framework=normalized,
                        requirement=requirement,
                        keywords=extract_keywords(requirement),
                    )
                )

    if CHECKLIST_MAX_ITEMS > 0:
        parsed = parsed[:CHECKLIST_MAX_ITEMS]

    if not parsed:
        raise HTTPException(status_code=500, detail=f"No checklist items parsed for framework {normalized}")

    _framework_checklist_cache[normalized] = parsed
    return parsed


# -------------------- GDPR-LITE REDACTION (keep semantics) --------------------
@dataclass
class RedactionResult:
    text: str
    stats: dict[str, int]


def _replace_with_unique_tags(text: str, pattern: str, tag_prefix: str, *, flags: int = 0) -> tuple[str, int]:
    counter = 0

    def _replacement(_: re.Match[str]) -> str:
        nonlocal counter
        counter += 1
        return f"[{tag_prefix}_{counter}]"

    updated = re.sub(pattern, _replacement, text, flags=flags)
    return updated, counter


def redact_pii(text: str) -> RedactionResult:
    redacted = text or ""
    stats: dict[str, int] = {"emails": 0, "phones": 0, "identifiers": 0, "names": 0}

    redacted, stats["emails"] = _replace_with_unique_tags(
        redacted,
        r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b",
        "REDACTED_EMAIL",
        flags=re.IGNORECASE,
    )
    redacted, stats["phones"] = _replace_with_unique_tags(
        redacted,
        r"\b(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{2,4}\)?[\s.-]?)\d{3,4}[\s.-]?\d{3,4}\b",
        "REDACTED_PHONE",
    )
    redacted, stats["identifiers"] = _replace_with_unique_tags(
        redacted,
        r"\b(?:passport|national\s+id|ssn|tax\s+id|ni\s+number|employee\s+id)[:\s-]*[A-Za-z0-9-]{5,}\b",
        "REDACTED_IDENTIFIER",
        flags=re.IGNORECASE,
    )
    redacted, stats["names"] = _replace_with_unique_tags(
        redacted,
        r"\b(?:Mr|Mrs|Ms|Dr|Prof)\.?\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?\b",
        "REDACTED_NAME",
    )

    return RedactionResult(text=redacted, stats=stats)


# -------------------- CHUNKING --------------------
def chunk_text(text: str, chunk_size: int = 650, overlap: int = 140) -> list[str]:
    cleaned = " ".join((text or "").split())
    if not cleaned:
        return []
    if len(cleaned) <= chunk_size:
        return [cleaned]
    chunks: list[str] = []
    start = 0
    while start < len(cleaned):
        end = start + chunk_size
        chunk = cleaned[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= len(cleaned):
            break
        start = max(0, end - overlap)
    return chunks


# -------------------- EMBEDDINGS (deterministic local hash) --------------------
STOPWORDS_FOR_EMBED = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "for",
    "from",
    "in",
    "is",
    "it",
    "of",
    "on",
    "or",
    "that",
    "the",
    "to",
    "with",
    "this",
    "those",
    "these",
    "must",
    "should",
    "under",
    "per",
}


def _tokenize_for_embed(text: str) -> list[str]:
    tokens = re.findall(r"[a-zA-Z][a-zA-Z0-9_]+", (text or "").lower())
    return [t for t in tokens if t not in STOPWORDS_FOR_EMBED and len(t) > 1]


def embed_text(text: str) -> list[float]:
    vec = [0.0] * EMBEDDING_DIM
    tokens = _tokenize_for_embed(text)
    if not tokens:
        return vec
    for token in tokens:
        digest = hashlib.md5(token.encode("utf-8")).digest()
        idx = int.from_bytes(digest[:4], "big") % EMBEDDING_DIM
        sign = 1.0 if digest[4] % 2 == 0 else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


# -------------------- PINECONE VECTOR DB (chunks only) --------------------
@dataclass
class RetrievalChunk:
    text: str


class PineconeRetriever:
    def __init__(self) -> None:
        self.namespace = PINECONE_NAMESPACE
        self.client = Pinecone(api_key=PINECONE_API_KEY)
        if PINECONE_HOST:
            self.index = self.client.Index(host=PINECONE_HOST)
        else:
            self.index = self.client.Index(PINECONE_INDEX_NAME)

    def upsert_chunks(self, document_id: str, chunks: list[str]) -> None:
        vectors: list[dict[str, Any]] = []
        for idx, chunk in enumerate(chunks):
            vectors.append(
                {
                    "id": f"{document_id}:{idx}",
                    "values": embed_text(chunk),
                    "metadata": {
                        "document_id": document_id,
                        "chunk_index": idx,
                        "chunk_text": chunk,
                    },
                }
            )
        batch_size = 100
        for start in range(0, len(vectors), batch_size):
            self.index.upsert(vectors=vectors[start : start + batch_size], namespace=self.namespace)

    def retrieve(self, document_id: str, query: str, top_k: int) -> list[tuple[RetrievalChunk, float]]:
        query_vec = embed_text(query)
        res = self.index.query(
            vector=query_vec,
            top_k=top_k,
            include_metadata=True,
            namespace=self.namespace,
            filter={"document_id": {"$eq": document_id}},
        )
        matches = getattr(res, "matches", None) or []
        rows: list[tuple[RetrievalChunk, float]] = []
        for m in matches:
            md = getattr(m, "metadata", None) or {}
            chunk_text = str(md.get("chunk_text", "")) if md else ""
            score = float(getattr(m, "score", 0.0) or 0.0)
            if chunk_text:
                rows.append((RetrievalChunk(text=chunk_text), score))
        return rows


def _get_retriever() -> PineconeRetriever:
    return PineconeRetriever()


# -------------------- OCR (EasyOCR) --------------------
_easyocr_reader: Any | None = None


def _easyocr_lang_list(raw_lang: str) -> list[str]:
    raw = str(raw_lang or "").strip().lower()
    if not raw:
        return ["en"]
    parts = [p for p in re.split(r"[,\s]+", raw) if p]
    mapped: list[str] = []
    for p in parts:
        mapped.append(p[:2] if len(p) == 3 else p)  # eng->en best-effort
    return mapped or ["en"]


def _get_easyocr_reader() -> Any | None:
    global _easyocr_reader
    if easyocr is None:
        return None
    if _easyocr_reader is not None:
        return _easyocr_reader

    langs = _easyocr_lang_list(OCR_LANG)
    use_gpu = OCR_USE_GPU
    if use_gpu:
        try:
            import torch

            use_gpu = bool(torch.cuda.is_available())
        except Exception:  # noqa: BLE001
            use_gpu = False

    try:
        _easyocr_reader = easyocr.Reader(langs, gpu=use_gpu)
    except Exception:  # noqa: BLE001
        _easyocr_reader = None
    return _easyocr_reader


def ocr_pdf_with_easyocr(file_bytes: bytes, *, max_pages: int | None = None) -> str:
    if not ENABLE_OCR_FALLBACK:
        return ""
    if pdfium is None or easyocr is None:
        return ""

    reader = _get_easyocr_reader()
    if reader is None:
        return ""

    try:
        import numpy as np
    except Exception:  # noqa: BLE001
        return ""

    try:
        pdf = pdfium.PdfDocument(io.BytesIO(file_bytes))
    except Exception:  # noqa: BLE001
        return ""

    extracted_pages: list[str] = []
    try:
        max_allowed = OCR_MAX_PAGES if max_pages is None else max(1, int(max_pages))
        page_count = min(len(pdf), max_allowed)
        scale = max(1.0, OCR_DPI / 72.0)
        for page_index in range(page_count):
            page = pdf[page_index]
            bitmap = page.render(scale=scale)
            image = bitmap.to_pil()
            if image.mode != "RGB":
                image = image.convert("RGB")
            try:
                lines = reader.readtext(np.array(image), detail=0) or []
                page_text = "\n".join(str(l).strip() for l in lines if str(l).strip()).strip()
                if page_text:
                    extracted_pages.append(page_text)
            except Exception:  # noqa: BLE001
                continue
    finally:
        try:
            pdf.close()
        except Exception:  # noqa: BLE001
            pass

    return "\n".join(extracted_pages).strip()


# -------------------- FILE TEXT EXTRACTION --------------------
def extract_text_from_file(filename: str, file_bytes: bytes, *, max_pages: int | None = None) -> str:
    lower = (filename or "").lower()

    if lower.endswith(".pdf"):
        reader = PdfReader(io.BytesIO(file_bytes))
        page_texts: list[str] = []
        pages = list(reader.pages)
        if max_pages is not None:
            pages = pages[: max(1, int(max_pages))]
        for page in pages:
            text = (page.extract_text() or "").strip()
            if not text:
                try:
                    text = (page.extract_text(extraction_mode="layout") or "").strip()
                except Exception:  # noqa: BLE001
                    text = ""
            page_texts.append(text)
        extracted = "\n\n".join(page_texts).strip()
        if extracted:
            return extracted
        return ocr_pdf_with_easyocr(file_bytes, max_pages=max_pages)

    if lower.endswith(".docx"):
        document = Document(io.BytesIO(file_bytes))
        return "\n\n".join(p.text for p in document.paragraphs).strip()

    if lower.endswith(".doc"):
        # best effort
        utf8_text = file_bytes.decode("utf-8", errors="ignore").strip()
        if utf8_text:
            return utf8_text
        return file_bytes.decode("utf-16", errors="ignore").strip()

    if lower.endswith(".csv"):
        decoded = file_bytes.decode("utf-8", errors="ignore")
        rows = list(csv.reader(io.StringIO(decoded)))
        return "\n".join(", ".join(cell for cell in row if cell) for row in rows).strip()

    if lower.endswith(".txt") or lower.endswith(".md") or lower.endswith(".json"):
        return file_bytes.decode("utf-8", errors="ignore").strip()

    raise HTTPException(status_code=400, detail="Unsupported file type. Use PDF, DOC/DOCX, CSV, or TXT.")


# -------------------- EVALUATION (query from JSON -> retrieve chunks -> score) --------------------
def keyword_coverage(text: str, keywords: list[str]) -> float:
    if not keywords:
        return 0.0
    lowered = (text or "").lower()
    hits = sum(1 for k in keywords if k.lower() in lowered)
    return hits / len(keywords)


def evaluate_item_heuristic(item: ChecklistItem, retrieval_rows: list[tuple[RetrievalChunk, float]]) -> DisclosureResult:
    if not retrieval_rows:
        return DisclosureResult(
            id=item.id,
            requirement=item.requirement,
            status="Missing",
            score=0.0,
            evidence="No document content available.",
        )

    best_chunk, raw_similarity = retrieval_rows[0]
    best_similarity = max(0.0, min(1.0, float(raw_similarity)))
    combined_text = " ".join(chunk.text for chunk, _ in retrieval_rows)
    coverage = keyword_coverage(combined_text, item.keywords)
    score = round((0.65 * best_similarity) + (0.35 * coverage), 3)

    if score >= 0.62:
        status: Literal["Missing", "Partially Met", "Fully Met"] = "Fully Met"
    elif score >= 0.28:
        status = "Partially Met"
    else:
        status = "Missing"

    evidence = "No evidence found in uploaded documents." if score < 0.12 else best_chunk.text[:300]
    return DisclosureResult(
        id=item.id,
        requirement=item.requirement,
        status=status,
        score=round(score, 2),
        evidence=evidence,
    )


def _parse_llm_eval_json(raw: str) -> dict[str, Any] | None:
    txt = (raw or "").strip()
    if txt.startswith("```"):
        txt = "\n".join([l for l in txt.splitlines() if not l.strip().startswith("```")]).strip()
    try:
        return json.loads(txt)
    except Exception:  # noqa: BLE001
        return None


def llm_evaluate_item(item: ChecklistItem, evidence_chunks: list[str]) -> DisclosureResult | None:
    if not ENABLE_LLM_EVALUATION or not OPENAI_API_KEY or not evidence_chunks:
        return None
    try:
        import requests  # type: ignore
    except Exception:  # noqa: BLE001
        return None

    prompt_payload = {
        "requirement_id": item.id,
        "requirement": item.requirement,
        "keywords": item.keywords,
        "evidence_candidates": evidence_chunks,
    }
    prompt = (
        "You are a financial disclosure reviewer.\n"
        "Given one disclosure requirement and evidence snippets from a financial statement,\n"
        "return JSON only with keys:\n"
        "status (exactly one of: Missing, Partially Met, Fully Met),\n"
        "score (number 0-1),\n"
        "evidence (short string).\n\n"
        f"Input:\n{json.dumps(prompt_payload, ensure_ascii=False)}"
    )

    url = f"{OPENAI_BASE_URL}/chat/completions"
    headers = {"Authorization": f"Bearer {OPENAI_API_KEY}", "Content-Type": "application/json"}
    body = {
        "model": OPENAI_MODEL,
        "messages": [
            {"role": "system", "content": "Return strict JSON. No other text."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.1,
    }

    try:
        r = requests.post(url, headers=headers, json=body, timeout=60)
        if not r.ok:
            return None
        data = r.json()
        content = data.get("choices", [{}])[0].get("message", {}).get("content", "")
        parsed = _parse_llm_eval_json(content) if content else None
        if not parsed:
            return None
        status = parsed.get("status")
        if status not in {"Missing", "Partially Met", "Fully Met"}:
            status = "Missing"
        try:
            score_f = float(parsed.get("score", 0.0))
        except Exception:  # noqa: BLE001
            score_f = 0.0
        evidence = (parsed.get("evidence") or "").strip()[:300] or evidence_chunks[0][:300]
        return DisclosureResult(
            id=item.id,
            requirement=item.requirement,
            status=status,
            score=round(max(0.0, min(score_f, 1.0)), 2),
            evidence=evidence,
        )
    except Exception:  # noqa: BLE001
        return None


def build_document_id(company_name: str, framework: str, redacted_text: str) -> str:
    seed = f"{company_name}|{framework}|{redacted_text[:4000]}"
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()
    return f"{framework.lower()}_{digest[:24]}"


def run_analysis(company_name: str, framework: str, document_text: str, checklist_items: list[ChecklistItem]) -> AnalyzeResponse:
    # 1) redact -> 2) chunk -> 3) embed chunks -> 4) upsert into Pinecone
    redaction = redact_pii(document_text)
    chunks = chunk_text(redaction.text)
    if not chunks:
        raise HTTPException(status_code=400, detail="Unable to generate chunks from provided content.")

    document_id = build_document_id(company_name, framework, redaction.text)
    retriever = _get_retriever()
    retriever.upsert_chunks(document_id=document_id, chunks=chunks)

    # 5) For each JSON checklist item: build query -> embed query -> retrieve topK chunks -> evaluate status
    results: list[DisclosureResult] = []
    for item in checklist_items:
        query = f"{item.requirement} {' '.join(item.keywords)}"
        rows = retriever.retrieve(document_id=document_id, query=query, top_k=RETRIEVAL_TOP_K)

        evidence_candidates = [chunk.text[:600] for chunk, _ in rows[:RETRIEVAL_TOP_K]]
        llm_result = llm_evaluate_item(item, evidence_candidates) if (ENABLE_LLM_EVALUATION and OPENAI_API_KEY) else None
        results.append(llm_result or evaluate_item_heuristic(item, rows))

    status_count = Counter(r.status for r in results)
    return AnalyzeResponse(
        companyName=company_name,
        framework=framework,
        redactedPreview=redaction.text[:1200],
        pipeline={
            "chunkCount": len(chunks),
            "retrieval": "pinecone",
            "documentId": document_id,
            "topK": RETRIEVAL_TOP_K,
            "pineconeIndex": PINECONE_INDEX_NAME,
            "pineconeNamespace": PINECONE_NAMESPACE,
            "embeddings": "local_hash",
            "llmEvaluation": ENABLE_LLM_EVALUATION and bool(OPENAI_API_KEY),
            "gdprRedactionApplied": True,
        },
        totals={
            "total": len(results),
            "missing": status_count.get("Missing", 0),
            "partial": status_count.get("Partially Met", 0),
            "fullyMet": status_count.get("Fully Met", 0),
        },
        results=results,
    )


# -------------------- EXPORTS --------------------
def _escape_csv_cell(value: Any) -> str:
    text = str(value if value is not None else "")
    if "," in text or '"' in text or "\n" in text:
        return '"' + text.replace('"', '""') + '"'
    return text


def _pdf_ascii_safe(text: str) -> str:
    return "".join(c if ord(c) < 256 else "?" for c in (text or ""))


def _build_export_pdf_bytes(body: ExportApiBody) -> bytes:
    try:
        from fpdf import FPDF
    except ModuleNotFoundError as exc:
        raise HTTPException(status_code=503, detail="PDF export requires fpdf2. Install with: pip install fpdf2") from exc

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, "Sparkz Disclosure Checklist Report", ln=True)
    pdf.set_font("Helvetica", "", 11)
    ts = datetime.now(timezone.utc).isoformat()
    pdf.cell(0, 8, f"Generated: {ts}", ln=True)
    pdf.cell(0, 8, f"Company: {_pdf_ascii_safe(body.companyName)}", ln=True)
    pdf.cell(0, 8, f"Framework: {_pdf_ascii_safe(body.framework)}", ln=True)
    pdf.ln(4)
    totals = body.totals
    pdf.multi_cell(
        0,
        8,
        (
            f"Total: {totals.get('total', '')} | Missing: {totals.get('missing', '')} | "
            f"Partially Met: {totals.get('partial', '')} | Fully Met: {totals.get('fullyMet', '')}"
        ),
    )
    pdf.ln(4)

    for index, row in enumerate(body.results[:300], start=1):
        rid = _pdf_ascii_safe(str(row.get("id", "")))
        status = _pdf_ascii_safe(str(row.get("status", "")))
        score = row.get("score", "")
        req = _pdf_ascii_safe(str(row.get("requirement", ""))[:500])
        ev = _pdf_ascii_safe(str(row.get("evidence", ""))[:240])
        pdf.set_font("Helvetica", "B", 11)
        pdf.multi_cell(0, 8, f"{index}. {rid} - {status} (score: {score})")
        pdf.set_font("Helvetica", "", 10)
        pdf.multi_cell(0, 6, f"Requirement: {req}")
        pdf.multi_cell(0, 6, f"Evidence: {ev}")
        pdf.ln(3)
        if pdf.get_y() > 270:
            pdf.add_page()

    out = pdf.output(dest="S")
    if isinstance(out, str):
        return out.encode("latin-1")
    return bytes(out)


# -------------------- ROUTES --------------------
def _hash_file_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _cache_get(file_hash: str) -> str | None:
    entry = _extraction_cache.get(file_hash)
    if entry is None:
        return None
    now = datetime.now(timezone.utc).timestamp()
    if (now - entry.created_at_ts) > max(1, EXTRACTION_CACHE_TTL_SECONDS):
        _extraction_cache.pop(file_hash, None)
        return None
    return entry.extracted_text


def _cache_set(file_hash: str, extracted_text: str) -> None:
    # Keep cache small-ish; simple eviction of oldest when too large.
    if len(_extraction_cache) > 40:
        oldest_key = min(_extraction_cache.items(), key=lambda kv: kv[1].created_at_ts)[0]
        _extraction_cache.pop(oldest_key, None)
    _extraction_cache[file_hash] = _ExtractionCacheEntry(
        extracted_text=extracted_text,
        created_at_ts=datetime.now(timezone.utc).timestamp(),
    )


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "backend-python",
        "pineconeIndex": PINECONE_INDEX_NAME,
        "pineconeNamespace": PINECONE_NAMESPACE,
    }


@app.get("/api/frameworks")
def api_frameworks() -> list[dict[str, str]]:
    return sorted([{"id": k, "name": k} for k in FRAMEWORK_JSON_FILES.keys()], key=lambda x: x["name"])


@app.post("/api/extract-preview")
async def api_extract_preview(file: UploadFile = File(...)) -> dict[str, Any]:
    raw = await file.read()
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"Uploaded file is too large. Maximum supported size is {MAX_UPLOAD_BYTES // (1024 * 1024)}MB.",
        )
    if not raw:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    file_hash = _hash_file_bytes(raw)
    cached = _cache_get(file_hash)
    if cached is not None:
        text = cached
    else:
        # Preview should be fast: limit to first pages (especially for OCR-heavy scans).
        max_pages = max(1, PREVIEW_MAX_PAGES)
        # For scanned PDFs, OCR is the slow part, so cap it more aggressively.
        # We reuse the same max_pages parameter for extract_text_from_file; OCR is called only if text is empty.
        text = await asyncio.to_thread(
            extract_text_from_file,
            file.filename or "uploaded_file",
            raw,
            max_pages=max_pages,
        )
        # If extraction was empty and we fell into OCR, further cap OCR pages for preview.
        if (text or "").strip() == "" and (file.filename or "").lower().endswith(".pdf"):
            text = await asyncio.to_thread(ocr_pdf_with_easyocr, raw, max_pages=max(1, PREVIEW_OCR_MAX_PAGES))
        _cache_set(file_hash, text)

    stripped = (text or "").strip()
    if not stripped:
        placeholder = (
            "No extractable text was found in this document. "
            "If this is a scanned PDF or legacy DOC, convert it to searchable PDF/DOCX."
        )
        return {
            "text": placeholder,
            "truncated": False,
            "extractedLength": 0,
            "previewLength": len(placeholder),
            "emptyExtraction": True,
        }

    redacted = redact_pii(stripped).text
    truncated = len(redacted) > DOCUMENT_TEXT_MAX_CHARS
    preview = redacted[:DOCUMENT_TEXT_MAX_CHARS] if truncated else redacted
    return {
        "text": preview,
        "truncated": truncated,
        "extractedLength": len(redacted),
        "previewLength": len(preview),
        "emptyExtraction": len(preview.strip()) == 0,
    }


@app.post("/api/analyze")
def api_analyze(body: AnalyzeFrontendBody) -> AnalyzeResponse:
    if not body.companyName.strip():
        raise HTTPException(status_code=400, detail="companyName is required.")
    if not body.documentText.strip():
        raise HTTPException(status_code=400, detail="documentText is required.")

    checklist = load_checklist_items_for_framework(body.framework)
    return run_analysis(
        company_name=body.companyName.strip(),
        framework=body.framework,
        document_text=body.documentText,
        checklist_items=checklist,
    )


@app.post("/api/analyze-upload")
async def api_analyze_upload(
    companyName: str = Form(...),
    framework: str = Form(...),
    file: UploadFile = File(...),
) -> AnalyzeResponse:
    if not companyName.strip():
        raise HTTPException(status_code=400, detail="companyName is required.")
    raw = await file.read()
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"Uploaded file is too large. Maximum supported size is {MAX_UPLOAD_BYTES // (1024 * 1024)}MB.",
        )
    if not raw:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    checklist = load_checklist_items_for_framework(framework)
    file_hash = _hash_file_bytes(raw)
    cached = _cache_get(file_hash)
    if cached is not None:
        extracted_text = cached
    else:
        extracted_text = await asyncio.to_thread(extract_text_from_file, file.filename or "uploaded_file", raw)
        _cache_set(file_hash, extracted_text)
    if len((extracted_text or "").strip()) == 0:
        extracted_text = (
            "No extractable text was found in this document. "
            "If this is a scanned PDF or legacy DOC, convert it to searchable PDF/DOCX."
        )

    return await asyncio.to_thread(
        run_analysis,
        company_name=companyName.strip(),
        framework=framework,
        document_text=extracted_text,
        checklist_items=checklist,
    )


@app.post("/api/export/csv")
def api_export_csv(body: ExportApiBody) -> Response:
    if not body.companyName or not body.framework or not body.totals or not body.results:
        raise HTTPException(status_code=400, detail="Invalid analysis payload for CSV export.")

    timestamp = datetime.now(timezone.utc).isoformat()
    lines: list[str] = [
        "Sparkz Disclosure Checklist Report",
        f"Generated At,{_escape_csv_cell(timestamp)}",
        f"Company,{_escape_csv_cell(body.companyName)}",
        f"Framework,{_escape_csv_cell(body.framework)}",
        f"Total Disclosures,{_escape_csv_cell(body.totals.get('total'))}",
        f"Missing,{_escape_csv_cell(body.totals.get('missing'))}",
        f"Partially Met,{_escape_csv_cell(body.totals.get('partial'))}",
        f"Fully Met,{_escape_csv_cell(body.totals.get('fullyMet'))}",
        "",
        "ID,Requirement,Status,Score,Evidence",
    ]
    for row in body.results:
        lines.append(
            ",".join(
                [
                    _escape_csv_cell(row.get("id")),
                    _escape_csv_cell(row.get("requirement")),
                    _escape_csv_cell(row.get("status")),
                    _escape_csv_cell(row.get("score")),
                    _escape_csv_cell(row.get("evidence")),
                ]
            )
        )
    csv_text = "\n".join(lines)
    safe_company = re.sub(r"[^a-zA-Z0-9_-]", "_", str(body.companyName))
    filename = f"sparkz_report_{safe_company}_{int(datetime.now(timezone.utc).timestamp() * 1000)}.csv"
    return Response(
        content=csv_text.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/api/export/pdf")
def api_export_pdf(body: ExportApiBody) -> Response:
    if not body.companyName or not body.framework or not body.totals or not body.results:
        raise HTTPException(status_code=400, detail="Invalid analysis payload for PDF export.")
    pdf_bytes = _build_export_pdf_bytes(body)
    safe_company = re.sub(r"[^a-zA-Z0-9_-]", "_", str(body.companyName))
    filename = f"sparkz_report_{safe_company}_{int(datetime.now(timezone.utc).timestamp() * 1000)}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

from fastapi import FastAPI

app = FastAPI(title="Sparkz Python AI Engine", version="0.0.1")

@app.get("/health")
def health():
    return {"status": "ok"}

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="Sparkz Python AI Engine", version="0.0.1")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health():
    return {"status": "ok"}

# NOTE: duplicate __future__ imports were present mid-file due to accidental
# concatenation; they are removed so Python syntax rules are satisfied.

import csv
import hashlib
import io
import json
import math
import os
import re
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Literal

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel, Field
from pypdf import PdfReader

try:
    from docx import Document
except Exception:  # noqa: BLE001
    Document = None  # type: ignore[assignment]

try:
    import pytesseract
except Exception:  # noqa: BLE001
    pytesseract = None

try:
    from pdf2image import convert_from_bytes
except Exception:  # noqa: BLE001
    convert_from_bytes = None

try:
    from pinecone import Pinecone
except Exception:  # noqa: BLE001
    Pinecone = None  # type: ignore[assignment]

try:
    from fpdf import FPDF
except Exception:  # noqa: BLE001
    FPDF = None  # type: ignore[assignment]

load_dotenv()

app = FastAPI(title="Sparkz Python AI Engine", version="1.0.0")

_cors_default = "http://localhost:5173,http://127.0.0.1:5173"
_cors_raw = os.getenv("CORS_ORIGINS", _cors_default).strip()
_cors_origins = ["*"] if _cors_raw == "*" else [o.strip() for o in _cors_raw.split(",") if o.strip()] or _cors_default.split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------- Configuration ----------------
PINECONE_API_KEY = os.getenv("PINECONE_API_KEY", "").strip()
PINECONE_HOST = os.getenv("PINECONE_HOST", "").strip()
PINECONE_NAMESPACE = os.getenv("PINECONE_NAMESPACE", "default").strip()
PINECONE_INDEX_NAME = os.getenv("PINECONE_INDEX_NAME", "sparkz-disclosures").strip()

EMBEDDING_DIM = int(os.getenv("EMBEDDING_DIM", "1024"))
RETRIEVAL_TOP_K = int(os.getenv("RETRIEVAL_TOP_K", "3"))

ENABLE_LLM_EVALUATION = os.getenv("ENABLE_LLM_EVALUATION", "false").strip().lower() in {"1", "true", "yes", "on"}
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip()

ENABLE_OCR_FALLBACK = os.getenv("ENABLE_OCR_FALLBACK", "true").strip().lower() in {"1", "true", "yes", "on"}
OCR_LANG = os.getenv("OCR_LANG", "eng")
OCR_DPI = int(os.getenv("OCR_DPI", "200"))
OCR_MAX_PAGES = int(os.getenv("OCR_MAX_PAGES", "40"))

TESSERACT_CMD = os.getenv("TESSERACT_CMD", "").strip()
CHECKLIST_MAX_ITEMS = int(os.getenv("CHECKLIST_MAX_ITEMS", "300"))
DOCUMENT_TEXT_MAX_CHARS = int(os.getenv("DOCUMENT_TEXT_MAX_CHARS", "300000"))
MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", str(20 * 1024 * 1024)))

DATABASE_DIR = os.path.join(os.path.dirname(__file__), "database")
FRAMEWORK_JSON_FILES = {
    "IFRS": "ifrs.json",
    "FRS102": "frs102.json",
    "FRS102(1A)": "frs102_1a.json",
    "FRS105": "frs105.json",
}

if not PINECONE_API_KEY:
    raise RuntimeError("PINECONE_API_KEY is required.")
if Pinecone is None:
    raise RuntimeError("pinecone package is required (pip install pinecone).")
if TESSERACT_CMD and pytesseract is not None:
    try:
        pytesseract.pytesseract.tesseract_cmd = TESSERACT_CMD
    except Exception:
        pass


# ---------------- Models ----------------
class ChecklistItem(BaseModel):
    id: str
    framework: str
    requirement: str
    keywords: list[str] = Field(default_factory=list)


class AnalyzeRequest(BaseModel):
    companyName: str
    framework: str
    documentText: str


class DisclosureResult(BaseModel):
    id: str
    requirement: str
    status: Literal["Missing", "Partially Met", "Fully Met"]
    score: float
    evidence: str


class AnalyzeResponse(BaseModel):
    companyName: str
    framework: str
    redactedPreview: str
    pipeline: dict[str, Any]
    totals: dict[str, int]
    results: list[DisclosureResult]


class ExportApiBody(BaseModel):
    companyName: str
    framework: str
    totals: dict[str, Any]
    results: list[DisclosureResult]


# ---------------- GDPR PII Redaction ----------------
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
PHONE_RE = re.compile(r"\b(?:\+?\d[\d\s().-]{7,}\d)\b")
ID_RE = re.compile(r"\b(?:passport|national\s+id|ssn|tax\s+id)[:\s-]*[A-Za-z0-9-]{4,}\b", re.IGNORECASE)


def redact_pii(text: str) -> str:
    # Keep minimal, high-confidence patterns. Expand later if needed.
    text = EMAIL_RE.sub("[REDACTED_EMAIL]", text)
    text = PHONE_RE.sub("[REDACTED_PHONE]", text)
    text = ID_RE.sub("[REDACTED_IDENTIFIER]", text)
    return text


def _escape_csv_cell(value: Any) -> str:
    s = "" if value is None else str(value)
    if any(ch in s for ch in [",", "\n", "\r", '"']):
        s = '"' + s.replace('"', '""') + '"'
    return s


# ---------------- Checklist loading ----------------
def normalize_framework(framework: str) -> str:
    f = framework.strip()
    if f == "FRS1021A" or f == "FRS102(1a)":
        return "FRS102(1A)"
    return f


def extract_keywords(requirement: str, max_keywords: int = 6) -> list[str]:
    words = re.findall(r"[a-zA-Z][a-zA-Z0-9_]+", requirement.lower())
    out: list[str] = []
    seen: set[str] = set()
    for w in words:
        if len(w) < 4 or w in seen:
            continue
        seen.add(w)
        out.append(w)
        if len(out) >= max_keywords:
            break
    return out


def load_checklist_items_for_framework(framework: str) -> list[ChecklistItem]:
    normalized = normalize_framework(framework)
    json_file = FRAMEWORK_JSON_FILES.get(normalized)
    if not json_file:
        raise HTTPException(status_code=400, detail=f"Unsupported framework: {framework}")

    path = os.path.join(DATABASE_DIR, json_file)
    if not os.path.exists(path):
        raise HTTPException(status_code=500, detail=f"Checklist file not found: {json_file}")

    payload = json.loads(open(path, "r", encoding="utf-8").read())
    workbooks = payload.get("workbooks", [])

    parsed: list[ChecklistItem] = []
    seen: set[str] = set()

    for workbook in workbooks:
        for sheet in workbook.get("sheets", []):
            for row in sheet.get("rows", []):
                if not isinstance(row, list) or len(row) < 2:
                    continue
                raw_id = "" if row[0] is None else str(row[0]).strip()
                requirement = "" if row[1] is None else str(row[1]).strip()
                if not raw_id or not requirement:
                    continue
                if len(requirement) < 8:
                    continue
                item_key = f"{normalized}:{raw_id}:{requirement[:80]}"
                if item_key in seen:
                    continue
                seen.add(item_key)
                parsed.append(
                    ChecklistItem(
                        id=raw_id,
                        framework=normalized,
                        requirement=requirement,
                        keywords=extract_keywords(requirement),
                    )
                )

    if CHECKLIST_MAX_ITEMS > 0:
        parsed = parsed[:CHECKLIST_MAX_ITEMS]
    if not parsed:
        raise HTTPException(status_code=500, detail=f"No checklist items loaded for {normalized}")
    return parsed


# ---------------- Document Extraction ----------------
def ocr_pdf_with_pdf2image_tesseract(file_bytes: bytes) -> str:
    if not ENABLE_OCR_FALLBACK:
        return ""
    if convert_from_bytes is None or pytesseract is None:
        return ""
    try:
        images = convert_from_bytes(file_bytes, dpi=OCR_DPI, first_page=1, last_page=OCR_MAX_PAGES)
    except Exception:
        return ""

    extracted_pages: list[str] = []
    for img in images:
        try:
            text = pytesseract.image_to_string(img, lang=OCR_LANG).strip()
        except Exception:
            text = ""
        if text:
            extracted_pages.append(text)
    return "\n\n".join(extracted_pages).strip()


def extract_text_from_file(filename: str, file_bytes: bytes) -> str:
    lower = filename.lower()
    if lower.endswith(".pdf"):
        reader = PdfReader(io.BytesIO(file_bytes))
        page_texts: list[str] = []
        for page in reader.pages:
            try:
                page_texts.append((page.extract_text() or "").strip())
            except Exception:
                page_texts.append("")
        extracted = "\n\n".join(page_texts).strip()
        if extracted and len(extracted) >= 200:
            return extracted
        return ocr_pdf_with_pdf2image_tesseract(file_bytes) if ENABLE_OCR_FALLBACK else extracted

    if lower.endswith(".docx"):
        if Document is None:
            return ""
        doc = Document(io.BytesIO(file_bytes))
        return "\n\n".join(p.text for p in doc.paragraphs).strip()

    if lower.endswith(".doc"):
        utf8_text = file_bytes.decode("utf-8", errors="ignore").strip()
        return utf8_text

    if lower.endswith(".csv"):
        decoded = file_bytes.decode("utf-8", errors="ignore")
        rows = list(csv.reader(io.StringIO(decoded)))
        return "\n".join(", ".join(cell for cell in row if cell) for row in rows).strip()

    if lower.endswith((".txt", ".md", ".json")):
        return file_bytes.decode("utf-8", errors="ignore").strip()

    raise HTTPException(status_code=400, detail="Unsupported file type.")


# ---------------- Chunking ----------------
def chunk_text(text: str, chunk_size: int = 650, overlap: int = 140) -> list[str]:
    cleaned = " ".join(text.split())
    if not cleaned:
        return []
    chunks: list[str] = []
    start = 0
    n = len(cleaned)
    while start < n:
        end = min(start + chunk_size, n)
        chunks.append(cleaned[start:end])
        if end >= n:
            break
        start = max(0, end - overlap)
    return chunks


# ---------------- Embeddings (local deterministic) ----------------
def _tokenize_for_embed(text: str) -> list[str]:
    return re.findall(r"[a-zA-Z][a-zA-Z0-9_]{2,}", text.lower())


def embed_text(text: str) -> list[float]:
    vec = [0.0] * EMBEDDING_DIM
    tokens = _tokenize_for_embed(text)
    if not tokens:
        return vec
    for token in tokens:
        digest = hashlib.md5(token.encode("utf-8")).digest()
        idx = int.from_bytes(digest[:4], "big") % EMBEDDING_DIM
        sign = 1.0 if (digest[4] % 2 == 0) else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def cosine_similarity(a: list[float], b: list[float]) -> float:
    n = min(len(a), len(b))
    a, b = a[:n], b[:n]
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 0.0
    nb = math.sqrt(sum(y * y for y in b)) or 0.0
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


_IN_MEMORY_VECTOR_STORE: dict[str, list[tuple[str, list[float]]]] = {}


class InMemoryRetriever:
    def upsert_chunks(self, document_id: str, chunks: list[str]) -> None:
        _IN_MEMORY_VECTOR_STORE[document_id] = [(c, embed_text(c)) for c in chunks]

    def retrieve(self, document_id: str, query: str, top_k: int) -> list[tuple[str, float]]:
        rows = _IN_MEMORY_VECTOR_STORE.get(document_id, [])
        if not rows:
            return []
        qv = embed_text(query)
        scored: list[tuple[str, float]] = []
        for chunk_text, vec in rows:
            scored.append((chunk_text, cosine_similarity(qv, vec)))
        scored.sort(key=lambda x: -x[1])
        return scored[:top_k]


class PineconeRetriever:
    def __init__(self) -> None:
        self.client = Pinecone(api_key=PINECONE_API_KEY)
        if PINECONE_HOST:
            self.index = self.client.Index(host=PINECONE_HOST)
        else:
            self.index = self.client.Index(PINECONE_INDEX_NAME)

    def upsert_chunks(self, document_id: str, chunks: list[str]) -> None:
        vectors: list[dict[str, Any]] = []
        for idx, chunk in enumerate(chunks):
            vectors.append(
                {
                    "id": f"{document_id}:{idx}",
                    "values": embed_text(chunk),
                    "metadata": {"document_id": document_id, "chunk_text": chunk},
                }
            )
        batch_size = 100
        for start in range(0, len(vectors), batch_size):
            batch = vectors[start : start + batch_size]
            self.index.upsert(vectors=batch, namespace=PINECONE_NAMESPACE)

    def retrieve(self, document_id: str, query: str, top_k: int) -> list[tuple[str, float]]:
        qv = embed_text(query)
        res = self.index.query(
            vector=qv,
            top_k=top_k,
            namespace=PINECONE_NAMESPACE,
            include_metadata=True,
            filter={"document_id": {"$eq": document_id}},
        )
        matches = getattr(res, "matches", None) or []
        out: list[tuple[str, float]] = []
        for m in matches:
            md = getattr(m, "metadata", None) or {}
            chunk_text = str(md.get("chunk_text", ""))
            score = float(getattr(m, "score", 0.0) or 0.0)
            if chunk_text:
                out.append((chunk_text, score))
        return out


def get_retriever():
    try:
        return PineconeRetriever()
    except Exception:
        return InMemoryRetriever()


# ---------------- Disclosure evaluation ----------------
def keyword_coverage(text: str, keywords: list[str]) -> float:
    if not keywords:
        return 0.0
    lowered = text.lower()
    hits = sum(1 for k in keywords if k.lower() in lowered)
    return hits / len(keywords)


def evaluate_item(item: ChecklistItem, retrieval_rows: list[tuple[str, float]]) -> DisclosureResult:
    if not retrieval_rows:
        return DisclosureResult(
            id=item.id,
            requirement=item.requirement,
            status="Missing",
            score=0.0,
            evidence="No document content available.",
        )

    best_chunk, best_sim = retrieval_rows[0]
    combined = " ".join(c for c, _ in retrieval_rows)
    cov = keyword_coverage(combined, item.keywords)
    score = round((0.65 * max(0.0, min(1.0, float(best_sim)))) + (0.35 * cov), 3)

    if score >= 0.62:
        status = "Fully Met"
    elif score >= 0.28:
        status = "Partially Met"
    else:
        status = "Missing"

    evidence = "No evidence found in uploaded documents." if score < 0.12 else best_chunk[:300]
    return DisclosureResult(
        id=item.id,
        requirement=item.requirement,
        status=status,
        score=round(score, 2),
        evidence=evidence,
    )


def build_document_id(company_name: str, framework: str, redacted_text: str) -> str:
    seed = f"{company_name}|{framework}|{redacted_text[:4000]}"
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()
    return f"{framework.lower()}_{digest[:24]}"


def run_analysis(company_name: str, framework: str, document_text: str) -> AnalyzeResponse:
    redacted = redact_pii(document_text)
    chunks = chunk_text(redacted)
    if not chunks:
        raise HTTPException(status_code=400, detail="Unable to generate chunks from provided content.")

    document_id = build_document_id(company_name, framework, redacted)
    retriever = get_retriever()
    retriever.upsert_chunks(document_id=document_id, chunks=chunks)

    checklist = load_checklist_items_for_framework(framework)
    results: list[DisclosureResult] = []
    for item in checklist:
        query = f"{item.requirement} {' '.join(item.keywords)}"
        rows = retriever.retrieve(document_id=document_id, query=query, top_k=RETRIEVAL_TOP_K)
        results.append(evaluate_item(item, rows))

    status_count = Counter(r.status for r in results)
    return AnalyzeResponse(
        companyName=company_name,
        framework=framework,
        redactedPreview=redacted[:1200],
        pipeline={
            "chunkCount": len(chunks),
            "retrieval": "pinecone",
            "documentId": document_id,
            "topK": RETRIEVAL_TOP_K,
            "pineconeIndex": PINECONE_INDEX_NAME,
            "pineconeNamespace": PINECONE_NAMESPACE,
            "embeddings": "local_hash",
            "llmEvaluation": ENABLE_LLM_EVALUATION and bool(OPENAI_API_KEY),
            "gdprRedactionApplied": True,
        },
        totals={
            "total": len(results),
            "missing": status_count.get("Missing", 0),
            "partial": status_count.get("Partially Met", 0),
            "fullyMet": status_count.get("Fully Met", 0),
        },
        results=results,
    )


def build_export_pdf_bytes(analysis: AnalyzeResponse) -> bytes:
    if FPDF is None:
        raise HTTPException(status_code=500, detail="PDF export unavailable.")
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Arial", size=12)
    pdf.cell(0, 10, "Sparkz Disclosure Checklist Report", ln=1)
    pdf.ln(2)
    pdf.set_font("Arial", size=10)
    pdf.cell(0, 8, f"Company: {analysis.companyName}", ln=1)
    pdf.cell(0, 8, f"Framework: {analysis.framework}", ln=1)
    pdf.cell(0, 8, f"Generated: {datetime.now(timezone.utc).isoformat()}", ln=1)
    pdf.ln(4)

    pdf.set_font("Arial", size=9)
    for r in analysis.results:
        pdf.multi_cell(0, 5, f"{r.id} | {r.status} | score={r.score}")
        pdf.multi_cell(0, 5, f"Requirement: {r.requirement}")
        pdf.multi_cell(0, 5, f"Evidence: {r.evidence}")
        pdf.ln(2)

    return pdf.output(dest="S").encode("latin1")


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "backend-python",
        "vectorBackend": VECTOR_BACKEND if "VECTOR_BACKEND" in globals() else "pinecone",
        "pineconeIndex": PINECONE_INDEX_NAME,
        "pineconeNamespace": PINECONE_NAMESPACE,
    }


@app.post("/api/extract-preview")
async def extract_preview(file: UploadFile = File(...)) -> dict[str, Any]:
    raw = await file.read()
    if not raw:
        return {"text": "", "truncated": False, "extractedLength": 0, "previewLength": 0, "emptyExtraction": True}

    extracted = extract_text_from_file(file.filename or "uploaded_file", raw)
    if len(extracted.strip()) == 0:
        extracted = ""

    redacted = redact_pii(extracted)
    extracted_len = len(redacted)
    truncated = extracted_len > DOCUMENT_TEXT_MAX_CHARS
    preview = redacted[:DOCUMENT_TEXT_MAX_CHARS] if truncated else redacted

    return {
        "text": preview,
        "truncated": truncated,
        "extractedLength": extracted_len,
        "previewLength": len(preview),
        "emptyExtraction": len(preview.strip()) == 0,
    }


@app.post("/api/analyze")
def api_analyze(body: AnalyzeRequest) -> AnalyzeResponse:
    if not body.companyName.strip():
        raise HTTPException(status_code=400, detail="companyName is required.")
    if not body.documentText.strip():
        raise HTTPException(status_code=400, detail="documentText is required.")
    return run_analysis(body.companyName.strip(), body.framework, body.documentText)


@app.post("/api/analyze-upload")
async def api_analyze_upload(
    companyName: str = Form(...),
    framework: str = Form(...),
    file: UploadFile = File(...),
) -> AnalyzeResponse:
    if not companyName.strip():
        raise HTTPException(status_code=400, detail="companyName is required.")
    raw = await file.read()
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Uploaded file is too large.")
    extracted = extract_text_from_file(file.filename or "uploaded_file", raw)
    # Still run analysis even if extraction is empty; it will fail earlier when chunking is empty.
    return run_analysis(companyName.strip(), framework, extracted)


@app.post("/api/export/csv")
def export_csv(body: ExportApiBody) -> Response:
    lines: list[str] = [
        "Sparkz Disclosure Checklist Report",
        f"Generated At,{_escape_csv_cell(datetime.now(timezone.utc).isoformat())}",
        f"Company,{_escape_csv_cell(body.companyName)}",
        f"Framework,{_escape_csv_cell(body.framework)}",
        f"Total Disclosures,{_escape_csv_cell(body.totals.get('total'))}",
        f"Missing,{_escape_csv_cell(body.totals.get('missing'))}",
        f"Partially Met,{_escape_csv_cell(body.totals.get('partial'))}",
        f"Fully Met,{_escape_csv_cell(body.totals.get('fullyMet'))}",
        "",
        "ID,Requirement,Status,Score,Evidence",
    ]
    for r in body.results:
        lines.append(
            ",".join(
                [
                    _escape_csv_cell(r.id),
                    _escape_csv_cell(r.requirement),
                    _escape_csv_cell(r.status),
                    _escape_csv_cell(r.score),
                    _escape_csv_cell(r.evidence),
                ]
            )
        )

    csv_text = "\n".join(lines)
    safe_company = re.sub(r"[^a-zA-Z0-9_-]", "_", str(body.companyName))
    filename = f"sparkz_report_{safe_company}.csv"
    return Response(
        content=csv_text.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/api/export/pdf")
def export_pdf(body: ExportApiBody) -> Response:
    analysis = AnalyzeResponse(
        companyName=body.companyName,
        framework=body.framework,
        redactedPreview="",
        pipeline={},
        totals=body.totals,
        results=body.results,
    )
    pdf_bytes = build_export_pdf_bytes(analysis)
    safe_company = re.sub(r"[^a-zA-Z0-9_-]", "_", str(body.companyName))
    filename = f"sparkz_report_{safe_company}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

# (duplicate __future__ import removed)

import csv
import hashlib
import io
import json
import math
import os
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel, Field

from pypdf import PdfReader

try:
    import pytesseract
except Exception:  # noqa: BLE001
    pytesseract = None

try:
    from pdf2image import convert_from_bytes
except Exception:  # noqa: BLE001
    convert_from_bytes = None

try:
    from PIL import Image  # noqa: F401
except Exception:  # noqa: BLE001
    pass

try:
    from docx import Document
except Exception:  # noqa: BLE001
    Document = None  # type: ignore[assignment]

try:
    from pinecone import Pinecone
except Exception:  # noqa: BLE001
    Pinecone = None  # type: ignore[assignment]

try:
    from fpdf import FPDF  # fpdf2 legacy import name
except Exception:  # noqa: BLE001
    try:
        from fpdf2 import FPDF  # type: ignore[import-not-found,assignment]
    except Exception:  # noqa: BLE001
        FPDF = None  # type: ignore[assignment]

from dotenv import load_dotenv

load_dotenv()

app = FastAPI(title="Sparkz Python AI Engine", version="1.0.0")

# Browsers reject Access-Control-Allow-Origin: * together with credentials.
_cors_default = "http://localhost:5173,http://127.0.0.1:5173"
_cors_raw = os.getenv("CORS_ORIGINS", _cors_default).strip()
if _cors_raw == "*":
    _cors_origins: list[str] = ["*"]
else:
    _cors_origins = [o.strip() for o in _cors_raw.split(",") if o.strip()] or _cors_default.split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


# --- Vector DB (Pinecone) ---
VECTOR_BACKEND = "pinecone"  # product requirement
PINECONE_API_KEY = os.getenv("PINECONE_API_KEY", "").strip()
PINECONE_HOST = os.getenv("PINECONE_HOST", "").strip()  # optional (serverless host)
PINECONE_NAMESPACE = os.getenv("PINECONE_NAMESPACE", "default").strip()
PINECONE_INDEX_NAME = os.getenv("PINECONE_INDEX_NAME", "sparkz-disclosures").strip()


# --- Embeddings (local deterministic by default to match Pinecone dimension) ---
EMBEDDING_DIM = int(os.getenv("EMBEDDING_DIM", "1024"))
RETRIEVAL_TOP_K = int(os.getenv("RETRIEVAL_TOP_K", "3"))


# --- LLM evaluation (optional; status still falls back to heuristic if it fails) ---
ENABLE_LLM_EVALUATION = os.getenv("ENABLE_LLM_EVALUATION", "false").strip().lower() in {"1", "true", "yes", "on"}
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip()
OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")


# --- OCR (scanned PDF support) ---
ENABLE_OCR_FALLBACK = os.getenv("ENABLE_OCR_FALLBACK", "true").strip().lower() in {"1", "true", "yes", "on"}
OCR_ENGINE = os.getenv("OCR_ENGINE", "tesseract_pdf2image").strip().lower()
OCR_LANG = os.getenv("OCR_LANG", "eng")
OCR_DPI = int(os.getenv("OCR_DPI", "200"))
OCR_MAX_PAGES = int(os.getenv("OCR_MAX_PAGES", "40"))
TESSERACT_CMD = os.getenv("TESSERACT_CMD", "").strip()

CHECKLIST_MAX_ITEMS = int(os.getenv("CHECKLIST_MAX_ITEMS", "300"))
MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", str(20 * 1024 * 1024)))

# Frontend limit (see constants.ts). Used only for preview truncation.
DOCUMENT_TEXT_MAX_CHARS = int(os.getenv("DOCUMENT_TEXT_MAX_CHARS", "300000"))

if TESSERACT_CMD and pytesseract is not None:
    try:
        pytesseract.pytesseract.tesseract_cmd = TESSERACT_CMD
    except Exception:
        pass

if not PINECONE_API_KEY:
    raise RuntimeError("PINECONE_API_KEY is required (vector storage is Pinecone-only).")
if Pinecone is None:
    raise RuntimeError("pinecone package is required. Install with: pip install pinecone")


class ChecklistItem(BaseModel):
    id: str
    framework: str
    requirement: str
    keywords: list[str] = Field(default_factory=list)


class AnalyzeRequest(BaseModel):
    companyName: str
    framework: str
    documentText: str


class AnalyzeUploadRequest(BaseModel):
    companyName: str
    framework: str


class DisclosureResult(BaseModel):
    id: str
    requirement: str
    status: Literal["Missing", "Partially Met", "Fully Met"]
    score: float
    evidence: str


class AnalyzeResponse(BaseModel):
    companyName: str
    framework: str
    redactedPreview: str
    pipeline: dict[str, Any] = Field(default_factory=dict)
    totals: dict[str, int]
    results: list[DisclosureResult]


def _escape_csv_cell(value: Any) -> str:
    s = "" if value is None else str(value)
    if any(ch in s for ch in [",", "\n", "\r", '"']):
        s = '"' + s.replace('"', '""') + '"'
    return s


# ----------------- GDPR PII REDACTION -----------------
# Keep it conservative: redact patterns that are high confidence.
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"\b(?:\+?\d[\d\s().-]{7,}\d)\b")
_ID_RE = re.compile(
    r"\b(?:passport|national\s+id|ssn|tax\s+id|ni\s+number|employee\s+id)[:\s-]*[A-Za-z0-9-]{4,}\b",
    re.IGNORECASE,
)
_NAME_RE = re.compile(r"\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,})\b")
_IP_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_BANK_RE = re.compile(r"\b(?:iban|account\s+number|sort\s+code|routing\s+number)[:\s-]*[A-Za-z0-9\s-]{6,}\b", re.IGNORECASE)


@dataclass
class RedactionResult:
    text: str
    stats: dict[str, int]


def redact_pii(text: str) -> RedactionResult:
    stats = {"emails": 0, "phones": 0, "identifiers": 0, "names": 0, "ip_addresses": 0, "bank_accounts": 0}
    redacted = text

    stats["emails"] = len(_EMAIL_RE.findall(redacted))
    redacted = _EMAIL_RE.sub("[REDACTED_EMAIL]", redacted)

    stats["phones"] = len(_PHONE_RE.findall(redacted))
    redacted = _PHONE_RE.sub("[REDACTED_PHONE]", redacted)

    stats["identifiers"] = len(_ID_RE.findall(redacted))
    redacted = _ID_RE.sub("[REDACTED_IDENTIFIER]", redacted)

    stats["ip_addresses"] = len(_IP_RE.findall(redacted))
    redacted = _IP_RE.sub("[REDACTED_IP]", redacted)

    stats["bank_accounts"] = len(_BANK_RE.findall(redacted))
    redacted = _BANK_RE.sub("[REDACTED_BANK]", redacted)

    # Names are tricky; keep redaction limited by using a simple match and replacing.
    stats["names"] = len(_NAME_RE.findall(redacted))
    redacted = _NAME_RE.sub("[REDACTED_NAME]", redacted)

    return RedactionResult(text=redacted, stats=stats)


# ----------------- CHECKLIST LOADING -----------------
DATABASE_DIR = os.path.join(os.path.dirname(__file__), "database")
FRAMEWORK_JSON_FILES = {
    "IFRS": "ifrs.json",
    "FRS102": "frs102.json",
    "FRS102(1A)": "frs102_1a.json",
    "FRS105": "frs105.json",
}


def normalize_framework(framework: str) -> str:
    f = framework.strip()
    if f == "FRS102(1A)" or f == "FRS102(1A)":  # keep exact
        return "FRS102(1A)"
    if f == "FRS102(1A)" or f == "FRS1021A":
        return "FRS102(1A)"
    return f


def extract_keywords(requirement: str, max_keywords: int = 6) -> list[str]:
    words = re.findall(r"[a-zA-Z][a-zA-Z0-9_]+", requirement.lower())
    seen: set[str] = set()
    out: list[str] = []
    for w in words:
        if len(w) < 4:
            continue
        if w in seen:
            continue
        seen.add(w)
        out.append(w)
        if len(out) >= max_keywords:
            break
    return out


def load_checklist_items_for_framework(framework: str) -> list[ChecklistItem]:
    normalized = normalize_framework(framework)
    json_file = FRAMEWORK_JSON_FILES.get(normalized)
    if not json_file:
        raise HTTPException(status_code=400, detail=f"Unsupported framework: {framework}")

    json_path = os.path.join(DATABASE_DIR, json_file)
    if not os.path.exists(json_path):
        raise HTTPException(status_code=500, detail=f"Checklist database file not found: {json_file}")

    payload = json.loads(open(json_path, "r", encoding="utf-8").read())
    workbooks = payload.get("workbooks", [])

    parsed: list[ChecklistItem] = []
    seen_ids: set[str] = set()

    for workbook in workbooks:
        for sheet in workbook.get("sheets", []):
            for row in sheet.get("rows", []):
                if not isinstance(row, list) or len(row) < 2:
                    continue
                raw_id = "" if row[0] is None else str(row[0]).strip()
                requirement = "" if row[1] is None else str(row[1]).strip()
                if not raw_id or not requirement:
                    continue

                # Skip obvious non-requirement header rows.
                if len(requirement) < 8:
                    continue
                requirement_lower = requirement.lower()
                id_lower = raw_id.lower()
                if "client name" in id_lower or "file number" in id_lower:
                    continue
                if "ifrs" == requirement_lower or "disclosure checklist" in requirement_lower:
                    continue

                item_key = f"{normalized}:{raw_id}:{requirement[:80]}"
                if item_key in seen_ids:
                    continue
                seen_ids.add(item_key)

                parsed.append(
                    ChecklistItem(
                        id=raw_id,
                        framework=normalized,
                        requirement=requirement,
                        keywords=extract_keywords(requirement),
                    )
                )

    if not parsed:
        raise HTTPException(status_code=500, detail=f"No checklist items parsed for framework {normalized}")

    parsed = parsed[: CHECKLIST_MAX_ITEMS] if CHECKLIST_MAX_ITEMS > 0 else parsed
    return parsed


# ----------------- DOCUMENT EXTRACTION (PDF/DOC/DOCX/TXT) -----------------
def ocr_pdf_with_tesseract_pdf2image(file_bytes: bytes) -> str:
    if convert_from_bytes is None or pytesseract is None:
        return ""
    if not ENABLE_OCR_FALLBACK:
        return ""

    try:
        # Convert to images. pdf2image requires Poppler on Windows (pdftoppm).
        images = convert_from_bytes(file_bytes, dpi=OCR_DPI, first_page=1, last_page=OCR_MAX_PAGES)
    except Exception:  # noqa: BLE001
        return ""

    extracted_pages: list[str] = []
    for img in images:
        try:
            text = pytesseract.image_to_string(img, lang=OCR_LANG).strip()
        except Exception:  # noqa: BLE001
            text = ""
        if text:
            extracted_pages.append(text)
    return "\n\n".join(extracted_pages).strip()


def extract_text_from_file(filename: str, file_bytes: bytes) -> str:
    lower_name = filename.lower()

    if lower_name.endswith(".pdf"):
        reader = PdfReader(io.BytesIO(file_bytes))
        page_texts: list[str] = []
        for page in reader.pages:
            try:
                t = (page.extract_text() or "").strip()
            except Exception:  # noqa: BLE001
                t = ""
            page_texts.append(t)

        extracted = "\n\n".join(page_texts).strip()
        # Treat very short outputs as "scanned" and trigger OCR.
        if extracted and len(extracted) >= 200:
            return extracted
        return ocr_pdf_with_tesseract_pdf2image(file_bytes) if ENABLE_OCR_FALLBACK else extracted

    if lower_name.endswith(".docx"):
        if Document is None:
            return ""
        document = Document(io.BytesIO(file_bytes))
        return "\n\n".join(p.text for p in document.paragraphs).strip()

    if lower_name.endswith(".doc"):
        # Best effort: legacy .doc parsing is not reliable without converters.
        # Try text decoding fallback.
        utf8_text = file_bytes.decode("utf-8", errors="ignore").strip()
        if utf8_text:
            return utf8_text
        utf16_text = file_bytes.decode("utf-16", errors="ignore").strip()
        return utf16_text

    if lower_name.endswith((".txt", ".md", ".json")):
        return file_bytes.decode("utf-8", errors="ignore").strip()

    if lower_name.endswith(".csv"):
        decoded = file_bytes.decode("utf-8", errors="ignore")
        rows = list(csv.reader(io.StringIO(decoded)))
        return "\n".join(", ".join(cell for cell in row if cell) for row in rows).strip()

    raise HTTPException(status_code=400, detail="Unsupported file type. Use PDF, DOC/DOCX, CSV, TXT.")


# ----------------- CHUNKING -----------------
def chunk_text(text: str, chunk_size: int = 650, overlap: int = 140) -> list[str]:
    cleaned = " ".join(text.split())
    if not cleaned:
        return []
    chunks: list[str] = []
    start = 0
    n = len(cleaned)
    while start < n:
        end = min(start + chunk_size, n)
        chunks.append(cleaned[start:end])
        if end >= n:
            break
        start = max(0, end - overlap)
    return chunks


# ----------------- EMBEDDINGS -----------------
def _tokenize_for_embed(text: str) -> list[str]:
    return re.findall(r"[a-zA-Z][a-zA-Z0-9_]{2,}", text.lower())


def _embed_text_local_hash(text: str) -> list[float]:
    # Deterministic "hash embedding" so we can run without external embedding APIs.
    vec = [0.0] * EMBEDDING_DIM
    tokens = _tokenize_for_embed(text)
    if not tokens:
        return vec
    for token in tokens:
        digest = hashlib.md5(token.encode("utf-8")).digest()
        idx = int.from_bytes(digest[:4], "big") % EMBEDDING_DIM
        sign = 1.0 if (digest[4] % 2 == 0) else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def embed_text(text: str) -> list[float]:
    return _embed_text_local_hash(text)


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    if len(a) != len(b):
        n = min(len(a), len(b))
        a, b = a[:n], b[:n]
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 0.0
    nb = math.sqrt(sum(y * y for y in b)) or 0.0
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


# ----------------- RETRIEVER (Pinecone + in-memory fallback) -----------------
_IN_MEMORY_VECTOR_STORE: dict[str, list[tuple[str, list[float]]]] = {}


@dataclass
class RetrievalChunk:
    text: str


class InMemoryRetriever:
    def upsert_chunks(self, document_id: str, chunks: list[str]) -> None:
        _IN_MEMORY_VECTOR_STORE[document_id] = [(c, embed_text(c)) for c in chunks]

    def retrieve(self, document_id: str, query: str, top_k: int) -> list[tuple[RetrievalChunk, float]]:
        rows = _IN_MEMORY_VECTOR_STORE.get(document_id, [])
        if not rows:
            return []
        qv = embed_text(query)
        scored: list[tuple[RetrievalChunk, float]] = []
        for chunk_text, vec in rows:
            sim = _cosine_similarity(qv, vec)
            scored.append((RetrievalChunk(text=chunk_text), sim))
        scored.sort(key=lambda x: -x[1])
        return scored[:top_k]


class PineconeRetriever:
    def __init__(self) -> None:
        self.client = Pinecone(api_key=PINECONE_API_KEY)
        self.namespace = PINECONE_NAMESPACE
        if PINECONE_HOST:
            self.index = self.client.Index(host=PINECONE_HOST)
        else:
            self.index = self.client.Index(PINECONE_INDEX_NAME)

    def upsert_chunks(self, document_id: str, chunks: list[str]) -> None:
        vectors: list[dict[str, Any]] = []
        for idx, chunk in enumerate(chunks):
            vectors.append(
                {
                    "id": f"{document_id}:{idx}",
                    "values": embed_text(chunk),
                    "metadata": {
                        "document_id": document_id,
                        "chunk_index": idx,
                        "chunk_text": chunk,
                    },
                }
            )
        # Batch upsert (more reliable).
        batch_size = 100
        for start in range(0, len(vectors), batch_size):
            batch = vectors[start : start + batch_size]
            self.index.upsert(vectors=batch, namespace=self.namespace)

    def retrieve(self, document_id: str, query: str, top_k: int) -> list[tuple[RetrievalChunk, float]]:
        query_vec = embed_text(query)
        res = self.index.query(
            vector=query_vec,
            top_k=top_k,
            include_metadata=True,
            namespace=self.namespace,
            filter={"document_id": {"$eq": document_id}},
        )
        matches = getattr(res, "matches", None) or []
        rows: list[tuple[RetrievalChunk, float]] = []
        for m in matches:
            md = getattr(m, "metadata", None) or {}
            chunk_text = str(md.get("chunk_text", "")) if md else ""
            score = float(getattr(m, "score", 0.0) or 0.0)
            if chunk_text:
                rows.append((RetrievalChunk(text=chunk_text), score))
        return rows


def _get_retriever():
    try:
        return PineconeRetriever()
    except Exception:
        return InMemoryRetriever()


# ----------------- DISCLOSURE EVALUATION (heuristic + optional LLM) -----------------
def keyword_coverage(text: str, keywords: list[str]) -> float:
    if not keywords:
        return 0.0
    lowered = text.lower()
    hits = sum(1 for k in keywords if k.lower() in lowered)
    return hits / len(keywords)


def evaluate_item_heuristic(item: ChecklistItem, retrieval_rows: list[tuple[RetrievalChunk, float]]) -> DisclosureResult:
    if not retrieval_rows:
        return DisclosureResult(
            id=item.id,
            requirement=item.requirement,
            status="Missing",
            score=0.0,
            evidence="No document content available.",
        )

    best_chunk, raw_similarity = retrieval_rows[0]
    best_similarity = max(0.0, min(1.0, float(raw_similarity)))
    combined_text = " ".join(chunk.text for chunk, _ in retrieval_rows)
    coverage = keyword_coverage(combined_text, item.keywords)
    score = round((0.65 * best_similarity) + (0.35 * coverage), 3)

    if score >= 0.62:
        status = "Fully Met"
    elif score >= 0.28:
        status = "Partially Met"
    else:
        status = "Missing"

    evidence = "No evidence found in uploaded documents." if score < 0.12 else best_chunk.text[:300]
    return DisclosureResult(
        id=item.id,
        requirement=item.requirement,
        status=status,
        score=round(score, 2),
        evidence=evidence,
    )


def _parse_llm_eval_json(raw: str) -> dict[str, Any] | None:
    txt = raw.strip()
    if txt.startswith("```"):
        txt = "\n".join([l for l in txt.splitlines() if not l.strip().startswith("```")]).strip()
    try:
        return json.loads(txt)
    except Exception:
        return None


def llm_evaluate_item(item: ChecklistItem, evidence_chunks: list[str]) -> DisclosureResult | None:
    if not ENABLE_LLM_EVALUATION:
        return None
    if not OPENAI_API_KEY:
        return None
    if not evidence_chunks:
        return None

    # Local import to avoid hard dependency for non-LLM usage.
    try:
        import requests  # type: ignore
    except Exception:
        return None

    prompt_payload = {
        "requirement_id": item.id,
        "requirement": item.requirement,
        "keywords": item.keywords,
        "evidence_candidates": evidence_chunks,
    }

    prompt = (
        "You are a financial disclosure reviewer.\n"
        "Given one disclosure requirement and evidence snippets from a financial statement,\n"
        "return JSON only with keys:\n"
        "status (exactly one of: Missing, Partially Met, Fully Met),\n"
        "score (number 0-1),\n"
        "evidence (short string).\n\n"
        f"Input:\n{json.dumps(prompt_payload, ensure_ascii=False)}"
    )

    url = f"{OPENAI_BASE_URL}/chat/completions"
    headers = {"Authorization": f"Bearer {OPENAI_API_KEY}", "Content-Type": "application/json"}
    body = {
        "model": OPENAI_MODEL,
        "messages": [
            {"role": "system", "content": "Return strict JSON. No other text."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.1,
    }

    try:
        r = requests.post(url, headers=headers, json=body, timeout=60)
        if not r.ok:
            return None
        data = r.json()
        content = data.get("choices", [{}])[0].get("message", {}).get("content", "")
        parsed = _parse_llm_eval_json(content) if content else None
        if not parsed:
            return None
        status = parsed.get("status")
        if status not in {"Missing", "Partially Met", "Fully Met"}:
            status = "Missing"
        score = parsed.get("score", 0.0)
        try:
            score_f = float(score)
        except Exception:
            score_f = 0.0
        evidence = (parsed.get("evidence") or "").strip()[:300]
        if not evidence:
            evidence = evidence_chunks[0][:300] if evidence_chunks else "No evidence found in uploaded documents."
        return DisclosureResult(
            id=item.id,
            requirement=item.requirement,
            status=status,
            score=round(max(0.0, min(score_f, 1.0)), 2),
            evidence=evidence,
        )
    except Exception:
        return None


def build_document_id(company_name: str, framework: str, redacted_text: str) -> str:
    seed = f"{company_name}|{framework}|{redacted_text[:4000]}"
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()
    return f"{framework.lower()}_{digest[:24]}"


def run_analysis(company_name: str, framework: str, document_text: str, checklist_items: list[ChecklistItem]) -> AnalyzeResponse:
    redaction = redact_pii(document_text)
    chunks = chunk_text(redaction.text)
    if not chunks:
        raise HTTPException(status_code=400, detail="Unable to generate chunks from provided content.")

    document_id = build_document_id(company_name, framework, redaction.text)
    retriever = _get_retriever()
    try:
        retriever.upsert_chunks(document_id=document_id, chunks=chunks)
    except Exception:
        # InMemoryRetriever should still be available
        retriever = InMemoryRetriever()
        retriever.upsert_chunks(document_id=document_id, chunks=chunks)

    results: list[DisclosureResult] = []
    for item in checklist_items:
        query = f"{item.requirement} {' '.join(item.keywords)}"
        rows = retriever.retrieve(document_id=document_id, query=query, top_k=RETRIEVAL_TOP_K)

        evidence_candidates = [chunk.text[:600] for chunk, _ in rows[:RETRIEVAL_TOP_K]]
        llm_result = llm_evaluate_item(item, evidence_candidates) if (ENABLE_LLM_EVALUATION and OPENAI_API_KEY) else None
        results.append(llm_result or evaluate_item_heuristic(item, rows))

    status_count = Counter(r.status for r in results)
    retrieval_name = "pinecone"

    # Pipeline metadata for frontend badges.
    pipeline = {
        "chunkCount": len(chunks),
        "retrieval": retrieval_name,
        "documentId": document_id,
        "topK": RETRIEVAL_TOP_K,
        "pineconeIndex": PINECONE_INDEX_NAME,
        "pineconeNamespace": PINECONE_NAMESPACE,
        "embeddings": "local_hash",
        "llmEvaluation": ENABLE_LLM_EVALUATION and bool(OPENAI_API_KEY),
        "gdprRedactionApplied": True,
    }

    return AnalyzeResponse(
        companyName=company_name,
        framework=framework,
        redactedPreview=redaction.text[:1200],
        pipeline=pipeline,
        totals={
            "total": len(results),
            "missing": status_count.get("Missing", 0),
            "partial": status_count.get("Partially Met", 0),
            "fullyMet": status_count.get("Fully Met", 0),
        },
        results=results,
    )


def _build_export_pdf(analysis: AnalyzeResponse) -> bytes:
    if FPDF is None:
        raise HTTPException(status_code=500, detail="PDF export unavailable (fpdf2 not installed).")

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Arial", size=12)

    pdf.cell(0, 10, txt="Sparkz Disclosure Checklist Report", ln=1)
    pdf.ln(2)
    pdf.set_font("Arial", size=10)
    pdf.cell(0, 8, txt=f"Company: {analysis.companyName}", ln=1)
    pdf.cell(0, 8, txt=f"Framework: {analysis.framework}", ln=1)
    pdf.cell(0, 8, txt=f"Generated: {datetime.now(timezone.utc).isoformat()}", ln=1)
    pdf.ln(4)

    pdf.set_font("Arial", size=9)
    for r in analysis.results:
        pdf.set_text_color(0, 0, 0)
        pdf.multi_cell(0, 5, txt=f"{r.id} | {r.status} | score={r.score}")
        pdf.set_font("Arial", style="B", size=9)
        pdf.multi_cell(0, 5, txt=f"Requirement: {r.requirement}")
        pdf.set_font("Arial", size=9)
        pdf.multi_cell(0, 5, txt=f"Evidence: {r.evidence}")
        pdf.ln(2)

    return pdf.output(dest="S").encode("latin1")


# ----------------- API ENDPOINTS -----------------
@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "backend-python",
        "vectorBackend": VECTOR_BACKEND,
        "pineconeIndex": PINECONE_INDEX_NAME,
        "pineconeNamespace": PINECONE_NAMESPACE,
    }


@app.post("/api/extract-preview")
async def api_extract_preview(file: UploadFile = File(...)) -> dict[str, Any]:
    raw = await file.read()
    if not raw:
        return {
            "text": "",
            "truncated": False,
            "extractedLength": 0,
            "previewLength": 0,
            "emptyExtraction": True,
        }

    extracted_text = await _extract_text_from_upload(file.filename or "uploaded_file", raw)
    redacted = redact_pii(extracted_text).text

    extracted_len = len(redacted)
    truncated = extracted_len > DOCUMENT_TEXT_MAX_CHARS
    preview_text = redacted[:DOCUMENT_TEXT_MAX_CHARS] if truncated else redacted

    empty = len(preview_text.strip()) == 0
    return {
        "text": preview_text,
        "truncated": truncated,
        "extractedLength": extracted_len,
        "previewLength": len(preview_text),
        "emptyExtraction": empty,
    }


async def _extract_text_from_upload(filename: str, raw: bytes) -> str:
    extracted_text = await _run_in_thread(extract_text_from_file, filename, raw)
    if not extracted_text.strip():
        # Extra note for users. This is still redacted later in redact_pii().
        extracted_text = (
            "No extractable text was found in this document. "
            "If this is a scanned PDF or legacy DOC, convert it to searchable PDF/DOCX."
        )
    return extracted_text


def _run_in_thread(fn, *args):
    # FastAPI supports async, but CPU-bound work is offloaded by callers.
    return fn(*args)


@app.post("/api/analyze")
def api_analyze(body: AnalyzeRequest) -> AnalyzeResponse:
    if not body.companyName.strip():
        raise HTTPException(status_code=400, detail="companyName is required.")
    if not body.documentText.strip():
        raise HTTPException(status_code=400, detail="documentText is required.")

    checklist = load_checklist_items_for_framework(body.framework)
    if not checklist:
        raise HTTPException(status_code=400, detail="No checklist configured for selected framework.")

    return run_analysis(
        company_name=body.companyName.strip(),
        framework=body.framework,
        document_text=body.documentText,
        checklist_items=checklist,
    )


@app.post("/api/analyze-upload")
async def api_analyze_upload(
    companyName: str = Form(...),
    framework: str = Form(...),
    file: UploadFile = File(...),
) -> AnalyzeResponse:
    if not companyName.strip():
        raise HTTPException(status_code=400, detail="companyName is required.")

    raw = await file.read()
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"Uploaded file is too large. Maximum supported size is {MAX_UPLOAD_BYTES // (1024 * 1024)}MB.",
        )
    if not raw:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    checklist = load_checklist_items_for_framework(framework)
    if not checklist:
        raise HTTPException(status_code=400, detail="No checklist configured for selected framework.")

    extracted_text = await _extract_text_from_upload(file.filename or "uploaded_file", raw)
    return run_analysis(
        company_name=companyName.strip(),
        framework=framework,
        document_text=extracted_text,
        checklist_items=checklist,
    )


class ExportApiBody(BaseModel):
    companyName: str
    framework: str
    totals: dict[str, Any]
    results: list[DisclosureResult]


@app.post("/api/export/csv")
def api_export_csv(body: ExportApiBody) -> Response:
    if not body.companyName or not body.framework or not body.totals or not body.results:
        raise HTTPException(status_code=400, detail="Invalid analysis payload for CSV export.")

    timestamp = datetime.now(timezone.utc).isoformat()
    lines: list[str] = [
        "Sparkz Disclosure Checklist Report",
        f"Generated At,{_escape_csv_cell(timestamp)}",
        f"Company,{_escape_csv_cell(body.companyName)}",
        f"Framework,{_escape_csv_cell(body.framework)}",
        f"Total Disclosures,{_escape_csv_cell(body.totals.get('total'))}",
        f"Missing,{_escape_csv_cell(body.totals.get('missing'))}",
        f"Partially Met,{_escape_csv_cell(body.totals.get('partial'))}",
        f"Fully Met,{_escape_csv_cell(body.totals.get('fullyMet'))}",
        "",
        "ID,Requirement,Status,Score,Evidence",
    ]

    for r in body.results:
        lines.append(
            ",".join(
                [
                    _escape_csv_cell(r.id),
                    _escape_csv_cell(r.requirement),
                    _escape_csv_cell(r.status),
                    _escape_csv_cell(r.score),
                    _escape_csv_cell(r.evidence),
                ]
            )
        )

    csv_text = "\n".join(lines)
    safe_company = re.sub(r"[^a-zA-Z0-9_-]", "_", str(body.companyName))
    filename = f"sparkz_report_{safe_company}_{int(datetime.now(timezone.utc).timestamp() * 1000)}.csv"
    return Response(
        content=csv_text.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/api/export/pdf")
def api_export_pdf(body: ExportApiBody) -> Response:
    if not body.companyName or not body.framework or not body.totals or not body.results:
        raise HTTPException(status_code=400, detail="Invalid analysis payload for PDF export.")

    analysis = AnalyzeResponse(
        companyName=body.companyName,
        framework=body.framework,
        redactedPreview="",
        pipeline={},
        totals=body.totals,
        results=body.results,
    )

    pdf_bytes = _build_export_pdf(analysis)
    safe_company = re.sub(r"[^a-zA-Z0-9_-]", "_", str(body.companyName))
    filename = f"sparkz_report_{safe_company}_{int(datetime.now(timezone.utc).timestamp() * 1000)}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

# (duplicate __future__ import removed)

import csv
import asyncio
import hashlib
import io
import json
import math
import os
import re
from datetime import datetime, timezone
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from docx import Document
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel, Field
from pypdf import PdfReader
from dotenv import load_dotenv
try:
    from langchain_text_splitters import RecursiveCharacterTextSplitter
except Exception:  # noqa: BLE001
    RecursiveCharacterTextSplitter = None

try:
    from llama_index.embeddings.openai import OpenAIEmbedding
except Exception:  # noqa: BLE001
    OpenAIEmbedding = None
try:
    import pypdfium2 as pdfium
except Exception:  # noqa: BLE001
    pdfium = None

try:
    import easyocr
except Exception:  # noqa: BLE001
    easyocr = None

try:
    from pinecone import Pinecone
except Exception:  # noqa: BLE001
    Pinecone = None

try:
    from langchain_core.messages import HumanMessage, SystemMessage
    from langchain_openai import ChatOpenAI
except Exception:  # noqa: BLE001
    ChatOpenAI = None  # type: ignore[misc, assignment]
    HumanMessage = None  # type: ignore[misc, assignment]
    SystemMessage = None  # type: ignore[misc, assignment]

try:
    from llama_index.llms.openai import OpenAI as LlamaIndexOpenAILLM
except Exception:  # noqa: BLE001
    LlamaIndexOpenAILLM = None  # type: ignore[misc, assignment]

load_dotenv()


app = FastAPI(title="Sparkz Python AI Engine", version="1.2.0")

# Browsers reject Access-Control-Allow-Origin: * together with credentials.
# Default: explicit dev origins so CORS always works with the Vite app.
_cors_default = "http://localhost:5173,http://127.0.0.1:5173"
_cors_raw = os.getenv("CORS_ORIGINS", _cors_default).strip()
if _cors_raw == "*":
    _cors_origins: list[str] = ["*"]
else:
    _cors_origins = [o.strip() for o in _cors_raw.split(",") if o.strip()] or _cors_default.split(",")
_cors_wildcard = _cors_origins == ["*"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=not _cors_wildcard,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Pinecone-only vector storage policy.
_env_vector = os.getenv("VECTOR_BACKEND", "").strip().lower()
if _env_vector and _env_vector != "pinecone":
    raise RuntimeError("Only Pinecone is supported for vector storage. Set VECTOR_BACKEND=pinecone or unset it.")
VECTOR_BACKEND = "pinecone"

EMBEDDING_DIM = int(os.getenv("EMBEDDING_DIM", "256"))
RETRIEVAL_TOP_K = int(os.getenv("RETRIEVAL_TOP_K", "3"))
PINECONE_API_KEY = os.getenv("PINECONE_API_KEY", "").strip()
PINECONE_INDEX_NAME = os.getenv("PINECONE_INDEX_NAME", "sparkz-disclosures").strip()
PINECONE_NAMESPACE = os.getenv("PINECONE_NAMESPACE", "default").strip()
PINECONE_HOST = os.getenv("PINECONE_HOST", "").strip()
ENABLE_LLM_EVALUATION = os.getenv("ENABLE_LLM_EVALUATION", "false").strip().lower() in {"1", "true", "yes", "on"}
LLAMA_API_KEY = os.getenv("LLAMA_API_KEY", "").strip()
OPENAI_API_KEY = (os.getenv("OPENAI_API_KEY", "").strip() or LLAMA_API_KEY).strip()
OPENAI_MODEL = (
    os.getenv("OPENAI_MODEL", "").strip()
    or os.getenv("LLAMA_MODEL", "").strip()
    or ("Llama-3.3-8B-Instruct" if LLAMA_API_KEY else "gpt-4o-mini")
)
_configured_openai_base_url = os.getenv("OPENAI_BASE_URL", "").strip()
OPENAI_BASE_URL = (
    _configured_openai_base_url.rstrip("/")
    if _configured_openai_base_url
    else ("https://api.llama.com/compat/v1" if LLAMA_API_KEY else "https://api.openai.com/v1")
)
ENABLE_OCR_FALLBACK = os.getenv("ENABLE_OCR_FALLBACK", "true").strip().lower() in {"1", "true", "yes", "on"}
OCR_LANG = os.getenv("OCR_LANG", "eng")
OCR_DPI = int(os.getenv("OCR_DPI", "200"))
OCR_MAX_PAGES = int(os.getenv("OCR_MAX_PAGES", "40"))
OCR_USE_GPU = os.getenv("OCR_USE_GPU", "false").strip().lower() in {"1", "true", "yes", "on"}
USE_LANGCHAIN_CHUNKING = os.getenv("USE_LANGCHAIN_CHUNKING", "true").strip().lower() in {"1", "true", "yes", "on"}
OPENAI_EMBEDDING_MODEL = os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small").strip()
CHECKLIST_MAX_ITEMS = int(os.getenv("CHECKLIST_MAX_ITEMS", "300"))
MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", str(20 * 1024 * 1024)))
# Align with frontend textarea limit (`MAX_DOCUMENT_CHARS` in constants.ts).
DOCUMENT_TEXT_MAX_CHARS = int(os.getenv("DOCUMENT_TEXT_MAX_CHARS", "300000"))
# Disclosure status LLM: "langchain" (structured ChatOpenAI) or "llamaindex" (LlamaIndex LLM + JSON).
_raw_eval_backend = os.getenv("DISCLOSURE_EVAL_BACKEND", "langchain").strip().lower()
DISCLOSURE_EVAL_BACKEND = _raw_eval_backend if _raw_eval_backend in {"langchain", "llamaindex"} else "langchain"

if not PINECONE_API_KEY:
    raise RuntimeError("PINECONE_API_KEY is required. Vector data is stored only in Pinecone.")
if Pinecone is None:
    raise RuntimeError("pinecone package is required. Install with: pip install pinecone")


class ChecklistItem(BaseModel):
    id: str
    framework: str
    requirement: str
    keywords: list[str] = Field(default_factory=list)


class AnalyzeRequest(BaseModel):
    company_name: str
    framework: str
    document_text: str
    checklist_items: list[ChecklistItem] = Field(default_factory=list)


class ResultItem(BaseModel):
    id: str
    requirement: str
    status: Literal["Missing", "Partially Met", "Fully Met"]
    score: float
    evidence: str


class DisclosureEvalLLMOut(BaseModel):
    """Structured output for LangChain / manual JSON parse from LlamaIndex."""

    status: Literal["Missing", "Partially Met", "Fully Met"]
    score: float = Field(ge=0.0, le=1.0)
    evidence: str = Field(default="")


class AnalyzeFrontendBody(BaseModel):
    """JSON body from React (same shape as former Node /api/analyze)."""

    companyName: str
    framework: str
    documentText: str


class ExportApiBody(BaseModel):
    companyName: str
    framework: str
    totals: dict[str, Any]
    results: list[dict[str, Any]]


@dataclass
class RedactionResult:
    text: str
    stats: dict[str, int]


@dataclass
class RetrievalChunk:
    text: str
    vector: list[float]


_llamaindex_embedder: Any | None = None
_langchain_disclosure_llm: Any | None = None
_framework_checklist_cache: dict[str, list[ChecklistItem]] = {}

DATABASE_DIR = Path(__file__).resolve().parent / "database"
FRAMEWORK_JSON_FILES: dict[str, str] = {
    "IFRS": "ifrs.json",
    "FRS102": "frs102.json",
    "FRS102(1A)": "frs102_1a.json",
    "FRS105": "frs105.json",
}


def _replace_with_unique_tags(text: str, pattern: str, tag_prefix: str, *, flags: int = 0) -> tuple[str, int]:
    counter = 0

    def _replacement(_: re.Match[str]) -> str:
        nonlocal counter
        counter += 1
        return f"[{tag_prefix}_{counter}]"

    updated = re.sub(pattern, _replacement, text, flags=flags)
    return updated, counter


def normalize_framework(framework: str) -> str:
    raw = str(framework or "").strip().upper()
    normalized = re.sub(r"[\s_]+", "", raw)
    if normalized in {"FRS1021A", "FRS102(1A)"}:
        return "FRS102(1A)"
    if normalized == "FRS102":
        return "FRS102"
    if normalized == "FRS105":
        return "FRS105"
    if normalized == "IFRS":
        return "IFRS"
    return raw


def extract_keywords(requirement: str, max_keywords: int = 6) -> list[str]:
    words = re.findall(r"[a-zA-Z][a-zA-Z0-9_]+", requirement.lower())
    deduped: list[str] = []
    seen: set[str] = set()
    for word in words:
        if len(word) < 4:
            continue
        if word in seen:
            continue
        seen.add(word)
        deduped.append(word)
        if len(deduped) >= max_keywords:
            break
    return deduped


def load_checklist_items_for_framework(framework: str) -> list[ChecklistItem]:
    normalized = normalize_framework(framework)
    if normalized in _framework_checklist_cache:
        return _framework_checklist_cache[normalized]

    file_name = FRAMEWORK_JSON_FILES.get(normalized)
    if not file_name:
        raise HTTPException(status_code=400, detail=f"Unsupported framework: {framework}")

    json_path = DATABASE_DIR / file_name
    if not json_path.exists():
        raise HTTPException(
            status_code=500,
            detail=f"Checklist database file not found for {normalized}: {json_path.name}",
        )

    payload = json.loads(json_path.read_text(encoding="utf-8"))
    workbooks = payload.get("workbooks", [])
    parsed: list[ChecklistItem] = []
    seen_ids: set[str] = set()

    for workbook in workbooks:
        for sheet in workbook.get("sheets", []):
            for row in sheet.get("rows", []):
                if not isinstance(row, list) or len(row) < 2:
                    continue
                raw_id = "" if row[0] is None else str(row[0]).strip()
                requirement = "" if row[1] is None else str(row[1]).strip()
                if not raw_id or not requirement:
                    continue

                requirement_lower = requirement.lower()
                id_lower = raw_id.lower()
                if requirement_lower == "ifrs" or "disclosure checklist" in requirement_lower:
                    continue
                if len(requirement) < 8:
                    continue
                if (
                    "client name" in id_lower
                    or "year-end" in id_lower
                    or "file number" in id_lower
                    or "period end" in id_lower
                    or "prepared by" in id_lower
                ):
                    continue

                item_key = f"{normalized}:{raw_id}:{requirement[:80]}"
                if item_key in seen_ids:
                    continue
                seen_ids.add(item_key)
                parsed.append(
                    ChecklistItem(
                        id=raw_id,
                        framework=normalized,
                        requirement=requirement,
                        keywords=extract_keywords(requirement),
                    )
                )

    if not parsed:
        raise HTTPException(status_code=500, detail=f"No checklist items parsed for framework {normalized}")

    _framework_checklist_cache[normalized] = parsed
    return parsed


def limit_checklist_items(items: list[ChecklistItem]) -> list[ChecklistItem]:
    if CHECKLIST_MAX_ITEMS <= 0:
        return items
    return items[:CHECKLIST_MAX_ITEMS]


def redact_pii(text: str) -> RedactionResult:
    redacted = text
    stats: dict[str, int] = {
        "emails": 0,
        "phones": 0,
        "identifiers": 0,
        "names": 0,
        "ip_addresses": 0,
        "bank_accounts": 0,
    }

    redacted, stats["emails"] = _replace_with_unique_tags(
        redacted,
        r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b",
        "REDACTED_EMAIL",
        flags=re.IGNORECASE,
    )

    redacted, stats["phones"] = _replace_with_unique_tags(
        redacted,
        r"\b(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{2,4}\)?[\s.-]?)\d{3,4}[\s.-]?\d{3,4}\b",
        "REDACTED_PHONE",
    )

    redacted, stats["identifiers"] = _replace_with_unique_tags(
        redacted,
        r"\b(?:passport|national\s+id|ssn|tax\s+id|ni\s+number|employee\s+id)[:\s-]*[A-Za-z0-9-]{5,}\b",
        "REDACTED_IDENTIFIER",
        flags=re.IGNORECASE,
    )

    redacted, stats["ip_addresses"] = _replace_with_unique_tags(
        redacted,
        r"\b(?:\d{1,3}\.){3}\d{1,3}\b",
        "REDACTED_IP",
    )

    redacted, stats["bank_accounts"] = _replace_with_unique_tags(
        redacted,
        r"\b(?:iban|account\s+number|sort\s+code|routing\s+number)[:\s-]*[A-Za-z0-9\s-]{6,}\b",
        "REDACTED_BANK",
        flags=re.IGNORECASE,
    )

    redacted, name_hits_honorific = _replace_with_unique_tags(
        redacted,
        r"\b(?:Mr|Mrs|Ms|Dr|Prof)\.?\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?\b",
        "REDACTED_NAME",
    )

    contextual_name_pattern = (
        r"\b(?:prepared\s+by|approved\s+by|reviewed\s+by|contact|author|director)[:\s-]+"
        r"([A-Z][a-z]+\s+[A-Z][a-z]+)\b"
    )

    contextual_counter = 0

    def _contextual_replacement(match: re.Match[str]) -> str:
        nonlocal contextual_counter
        contextual_counter += 1
        prefix = match.group(0).split(match.group(1))[0]
        return f"{prefix}[REDACTED_NAME_{name_hits_honorific + contextual_counter}]"

    redacted = re.sub(contextual_name_pattern, _contextual_replacement, redacted, flags=re.IGNORECASE)
    stats["names"] = name_hits_honorific + contextual_counter

    return RedactionResult(text=redacted, stats=stats)


def chunk_text(text: str, chunk_size: int = 650, overlap: int = 140) -> list[str]:
    cleaned = " ".join(text.split())
    if not cleaned:
        return []

    if USE_LANGCHAIN_CHUNKING:
        if RecursiveCharacterTextSplitter is None:
            raise RuntimeError(
                "LangChain text splitter is not installed. Install dependencies with: pip install -r requirements.txt"
            )
        splitter = RecursiveCharacterTextSplitter(
            chunk_size=chunk_size,
            chunk_overlap=overlap,
            separators=["\n\n", "\n", ". ", "; ", ", ", " ", ""],
        )
        return [chunk.strip() for chunk in splitter.split_text(cleaned) if chunk.strip()]

    if len(cleaned) <= chunk_size:
        return [cleaned]

    chunks: list[str] = []
    start = 0
    while start < len(cleaned):
        end = start + chunk_size
        chunk = cleaned[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= len(cleaned):
            break
        start = max(0, end - overlap)
    return chunks


STOPWORDS_FOR_EMBED = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "in", "is", "it", "of", "on",
    "or", "that", "the", "to", "with", "this", "those", "these", "must", "should", "under", "per",
}


def _tokenize_for_embed(text: str) -> list[str]:
    tokens = re.findall(r"[a-zA-Z][a-zA-Z0-9_]+", text.lower())
    return [t for t in tokens if t not in STOPWORDS_FOR_EMBED and len(t) > 1]


def _embed_text_local_hash(text: str) -> list[float]:
    """Deterministic local vectors when OPENAI_API_KEY is unset or remote embedding fails."""
    vec = [0.0] * EMBEDDING_DIM
    tokens = _tokenize_for_embed(text)
    if not tokens:
        return vec
    for token in tokens:
        digest = hashlib.md5(token.encode("utf-8")).digest()
        idx = int.from_bytes(digest[:4], "big") % EMBEDDING_DIM
        sign = 1.0 if digest[4] % 2 == 0 else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def _get_llamaindex_embedder() -> Any | None:
    global _llamaindex_embedder
    if _llamaindex_embedder is not None:
        return _llamaindex_embedder
    if OpenAIEmbedding is None:
        raise RuntimeError(
            "LlamaIndex OpenAI embedding package is not installed. Install dependencies with: pip install -r requirements.txt"
        )
    if not OPENAI_API_KEY:
        raise RuntimeError("OPENAI_API_KEY (or LLAMA_API_KEY) is required to initialize remote embeddings")

    _llamaindex_embedder = OpenAIEmbedding(
        api_key=OPENAI_API_KEY,
        model=OPENAI_EMBEDDING_MODEL,
        api_base=OPENAI_BASE_URL,
    )
    return _llamaindex_embedder


def _normalize_embedding_size(vector: list[float]) -> list[float]:
    if len(vector) == EMBEDDING_DIM:
        return vector
    if len(vector) > EMBEDDING_DIM:
        return vector[:EMBEDDING_DIM]
    return vector + [0.0] * (EMBEDDING_DIM - len(vector))


def embed_text(text: str) -> list[float]:
    if OPENAI_API_KEY and OpenAIEmbedding is not None:
        try:
            embedder = _get_llamaindex_embedder()
            vector = embedder.get_text_embedding(text)
            return _normalize_embedding_size([float(value) for value in vector])
        except Exception:  # noqa: BLE001
            # Bad key, network, or dimension mismatch — still return analysis with local vectors.
            pass
    return _embed_text_local_hash(text)


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    if len(a) != len(b):
        n = min(len(a), len(b))
        a, b = a[:n], b[:n]
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


# document_id -> list of (chunk_text, embedding vector)
_IN_MEMORY_VECTOR_STORE: dict[str, list[tuple[str, list[float]]]] = {}


def keyword_coverage(text: str, keywords: list[str]) -> float:
    if not keywords:
        return 0.0

    lowered = text.lower()
    hits = sum(1 for keyword in keywords if keyword.lower() in lowered)
    return hits / len(keywords)


class PineconeRetriever:
    def __init__(self, api_key: str, index_name: str, namespace: str, host: str = ""):
        if not api_key:
            raise RuntimeError("PINECONE_API_KEY is required")
        if Pinecone is None:
            raise RuntimeError("pinecone package is not installed. Add it to requirements.txt")

        self.namespace = namespace
        self.client = Pinecone(api_key=api_key)
        if host:
            self.index = self.client.Index(host=host)
        else:
            self.index = self.client.Index(index_name)

    def upsert_chunks(self, document_id: str, chunks: list[str]) -> None:
        vectors: list[dict[str, Any]] = []
        for idx, chunk in enumerate(chunks):
            vectors.append(
                {
                    "id": f"{document_id}:{idx}",
                    "values": embed_text(chunk),
                    "metadata": {
                        "document_id": document_id,
                        "chunk_index": idx,
                        "chunk_text": chunk,
                    },
                }
            )
        # Batch upsert for reliability on larger documents.
        batch_size = 100
        for start in range(0, len(vectors), batch_size):
            self.index.upsert(vectors=vectors[start : start + batch_size], namespace=self.namespace)

    def retrieve(self, document_id: str, query: str, top_k: int) -> list[tuple[RetrievalChunk, float]]:
        query_vec = embed_text(query)
        result = self.index.query(
            vector=query_vec,
            top_k=top_k,
            include_metadata=True,
            namespace=self.namespace,
            filter={"document_id": {"$eq": document_id}},
        )

        matches = getattr(result, "matches", []) or []
        rows: list[tuple[RetrievalChunk, float]] = []
        for match in matches:
            metadata = getattr(match, "metadata", {}) or {}
            chunk_text = str(metadata.get("chunk_text", ""))
            score = float(getattr(match, "score", 0.0) or 0.0)
            rows.append((RetrievalChunk(text=chunk_text, vector=[]), score))
        return rows


class InMemoryRetriever:
    """Process-local vector store for dev/offline (no Pinecone)."""

    def upsert_chunks(self, document_id: str, chunks: list[str]) -> None:
        rows: list[tuple[str, list[float]]] = []
        for chunk in chunks:
            rows.append((chunk, embed_text(chunk)))
        _IN_MEMORY_VECTOR_STORE[document_id] = rows

    def retrieve(self, document_id: str, query: str, top_k: int) -> list[tuple[RetrievalChunk, float]]:
        rows = _IN_MEMORY_VECTOR_STORE.get(document_id, [])
        if not rows:
            return []
        qv = embed_text(query)
        scored: list[tuple[RetrievalChunk, float]] = []
        for chunk_text, vec in rows:
            sim = _cosine_similarity(qv, vec)
            scored.append((RetrievalChunk(text=chunk_text, vector=[]), sim))
        scored.sort(key=lambda x: -x[1])
        return scored[:top_k]


def _get_vector_retriever() -> PineconeRetriever | InMemoryRetriever:
    if VECTOR_BACKEND == "pinecone":
        return PineconeRetriever(
            api_key=PINECONE_API_KEY,
            index_name=PINECONE_INDEX_NAME,
            namespace=PINECONE_NAMESPACE,
            host=PINECONE_HOST,
        )
    return InMemoryRetriever()


def build_document_id(company_name: str, framework: str, redacted_text: str) -> str:
    seed = f"{company_name}|{framework}|{redacted_text[:4000]}"
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()
    return f"{framework.lower()}_{digest[:24]}"


def evaluate_item(
    item: ChecklistItem,
    retrieval_rows: list[tuple[RetrievalChunk, float]],
) -> ResultItem:
    if not retrieval_rows:
        return ResultItem(
            id=item.id,
            requirement=item.requirement,
            status="Missing",
            score=0.0,
            evidence="No document content available.",
        )

    best_chunk, raw_similarity = retrieval_rows[0]
    raw = float(raw_similarity)
    # In-memory cosine can be negative; Pinecone match scores are typically already in [0, 1].
    if raw < 0.0:
        best_similarity = max(0.0, min(1.0, (raw + 1.0) / 2.0))
    else:
        best_similarity = max(0.0, min(1.0, raw))
    combined_text = " ".join(chunk.text for chunk, _ in retrieval_rows)

    coverage = keyword_coverage(combined_text, item.keywords)
    score = round((0.65 * best_similarity) + (0.35 * coverage), 3)

    if score >= 0.62:
        status: Literal["Missing", "Partially Met", "Fully Met"] = "Fully Met"
    elif score >= 0.28:
        status = "Partially Met"
    else:
        status = "Missing"

    evidence = "No evidence found in uploaded documents." if score < 0.12 else best_chunk.text[:300]

    return ResultItem(
        id=item.id,
        requirement=item.requirement,
        status=status,
        score=round(score, 2),
        evidence=evidence,
    )


def _disclosure_eval_user_payload(item: ChecklistItem, evidence_chunks: list[str]) -> dict[str, Any]:
    return {
        "requirement_id": item.id,
        "requirement": item.requirement,
        "keywords": item.keywords,
        "evidence_candidates": evidence_chunks,
    }


def _parse_disclosure_json_from_text(raw: str) -> DisclosureEvalLLMOut | None:
    text = raw.strip()
    if text.startswith("```"):
        lines = text.split("\n")
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        data = json.loads(text)
        return DisclosureEvalLLMOut.model_validate(data)
    except Exception:  # noqa: BLE001
        return None


def _disclosure_eval_to_result(item: ChecklistItem, parsed: DisclosureEvalLLMOut, top_chunks: list[str]) -> ResultItem:
    status = parsed.status
    if status not in {"Missing", "Partially Met", "Fully Met"}:
        status = "Missing"
    score = max(0.0, min(round(float(parsed.score), 2), 1.0))
    evidence = (parsed.evidence or "").strip()[:300]
    if not evidence and top_chunks:
        evidence = top_chunks[0][:300]
    return ResultItem(
        id=item.id,
        requirement=item.requirement,
        status=status,
        score=score,
        evidence=evidence or "No evidence found in uploaded documents.",
    )


def _get_langchain_disclosure_chain() -> Any | None:
    global _langchain_disclosure_llm
    if ChatOpenAI is None or HumanMessage is None or SystemMessage is None:
        return None
    if _langchain_disclosure_llm is None:
        try:
            base_llm = ChatOpenAI(
                model=OPENAI_MODEL,
                api_key=OPENAI_API_KEY,
                base_url=OPENAI_BASE_URL or None,
                temperature=0.1,
                timeout=60,
                max_retries=1,
            )
            _langchain_disclosure_llm = base_llm.with_structured_output(DisclosureEvalLLMOut)
        except Exception:  # noqa: BLE001
            # Common on older openai SDKs (e.g. AttributeError: module 'openai' has no attribute 'OpenAI').
            # Never hard-fail analysis due to LLM deps; fall back to heuristic evaluation.
            _langchain_disclosure_llm = None
    return _langchain_disclosure_llm


def _llm_evaluate_with_langchain(item: ChecklistItem, top_chunks: list[str]) -> ResultItem | None:
    chain = _get_langchain_disclosure_chain()
    if chain is None:
        return None
    payload = _disclosure_eval_user_payload(item, top_chunks)
    system = (
        "You are a financial disclosure reviewer. "
        "Given one disclosure requirement and evidence snippets from a financial statement, "
        "assess compliance. Output must match the provided schema exactly."
    )
    try:
        raw_out = chain.invoke(
            [
                SystemMessage(content=system),
                HumanMessage(content=json.dumps(payload, ensure_ascii=False)),
            ]
        )
        if isinstance(raw_out, DisclosureEvalLLMOut):
            parsed = raw_out
        else:
            parsed = DisclosureEvalLLMOut.model_validate(raw_out)
        return _disclosure_eval_to_result(item, parsed, top_chunks)
    except Exception:  # noqa: BLE001
        return None


_llamaindex_disclosure_llm: Any | None = None


def _get_llamaindex_disclosure_llm() -> Any | None:
    global _llamaindex_disclosure_llm
    if LlamaIndexOpenAILLM is None:
        return None
    if _llamaindex_disclosure_llm is None:
        _llamaindex_disclosure_llm = LlamaIndexOpenAILLM(
            model=OPENAI_MODEL,
            api_key=OPENAI_API_KEY,
            api_base=OPENAI_BASE_URL,
            temperature=0.1,
            timeout=60,
        )
    return _llamaindex_disclosure_llm


def _llm_evaluate_with_llamaindex(item: ChecklistItem, top_chunks: list[str]) -> ResultItem | None:
    llm = _get_llamaindex_disclosure_llm()
    if llm is None:
        return None
    payload = _disclosure_eval_user_payload(item, top_chunks)
    prompt = (
        "You are a financial disclosure reviewer. Given one disclosure requirement and evidence snippets "
        "from a financial statement, return JSON only with keys: "
        'status (exactly one of: Missing, Partially Met, Fully Met), score (number 0-1), evidence (short string).\n\n'
        f"Input:\n{json.dumps(payload, ensure_ascii=False)}"
    )
    try:
        response = llm.complete(prompt)
        raw = str(getattr(response, "text", response) or "")
        parsed = _parse_disclosure_json_from_text(raw)
        if parsed is None:
            return None
        return _disclosure_eval_to_result(item, parsed, top_chunks)
    except Exception:  # noqa: BLE001
        return None


def llm_evaluate_item(
    item: ChecklistItem,
    retrieval_rows: list[tuple[RetrievalChunk, float]],
) -> ResultItem | None:
    if not OPENAI_API_KEY:
        return None
    if not retrieval_rows:
        return None

    top_chunks = [chunk.text[:600] for chunk, _ in retrieval_rows[:RETRIEVAL_TOP_K]]
    backend = DISCLOSURE_EVAL_BACKEND

    if backend == "llamaindex":
        try:
            out = _llm_evaluate_with_llamaindex(item, top_chunks)
            if out is not None:
                return out
            return _llm_evaluate_with_langchain(item, top_chunks)
        except Exception:  # noqa: BLE001
            return None

    try:
        out_lc = _llm_evaluate_with_langchain(item, top_chunks)
        if out_lc is not None:
            return out_lc
        return _llm_evaluate_with_llamaindex(item, top_chunks)
    except Exception:  # noqa: BLE001
        return None


def run_analysis(company_name: str, framework: str, document_text: str, checklist_items: list[ChecklistItem]) -> dict:
    redaction = redact_pii(document_text)
    chunks = chunk_text(redaction.text)

    if not chunks:
        raise HTTPException(status_code=400, detail="Unable to generate chunks from provided content.")

    document_id = build_document_id(company_name, framework, redaction.text)

    results: list[ResultItem] = []
    retriever = _get_vector_retriever()
    retriever.upsert_chunks(document_id=document_id, chunks=chunks)
    # If OPENAI_API_KEY is configured, use the LLM evaluator to decide
    # Missing / Partially Met / Fully Met. If the call fails, fall back to
    # the existing heuristic evaluator so the analysis never hard-fails.
    use_llm_eval = bool(OPENAI_API_KEY)
    for item in checklist_items:
        query = f"{item.requirement} {' '.join(item.keywords)}"
        rows = retriever.retrieve(document_id=document_id, query=query, top_k=RETRIEVAL_TOP_K)
        if use_llm_eval:
            llm_result = llm_evaluate_item(item, rows)
            results.append(llm_result or evaluate_item(item, rows))
        else:
            results.append(evaluate_item(item, rows))

    status_count = Counter(item.status for item in results)

    return {
        "companyName": company_name,
        "framework": framework,
        "redactedPreview": redaction.text[:1200],
        "piiStats": redaction.stats,
        "pipeline": {
            "chunkCount": len(chunks),
            "retrieval": VECTOR_BACKEND,
            "documentId": document_id,
            "topK": RETRIEVAL_TOP_K,
            "pineconeIndex": PINECONE_INDEX_NAME if VECTOR_BACKEND == "pinecone" else None,
            "pineconeNamespace": PINECONE_NAMESPACE if VECTOR_BACKEND == "pinecone" else None,
            "embeddings": (
                "llamaindex_openai"
                if (OPENAI_API_KEY and OpenAIEmbedding is not None)
                else "local_hash"
            ),
            "llmEvaluation": use_llm_eval,
            "disclosureEvalBackend": DISCLOSURE_EVAL_BACKEND
            if use_llm_eval
            else None,
            "gdprRedactionApplied": True,
        },
        "totals": {
            "total": len(results),
            "missing": status_count.get("Missing", 0),
            "partial": status_count.get("Partially Met", 0),
            "fullyMet": status_count.get("Fully Met", 0),
        },
        "results": [item.model_dump() for item in results],
    }


def ingest_document(company_name: str, framework: str, extracted_text: str) -> dict:
    redaction = redact_pii(extracted_text)
    chunks = chunk_text(redaction.text)
    if not chunks:
        raise HTTPException(status_code=400, detail="Unable to generate chunks from provided content.")

    document_id = build_document_id(company_name, framework, redaction.text)

    retriever = _get_vector_retriever()
    retriever.upsert_chunks(document_id=document_id, chunks=chunks)

    return {
        "status": "ingested",
        "vectorBackend": VECTOR_BACKEND,
        "documentId": document_id,
        "chunkCount": len(chunks),
        "redactionStats": redaction.stats,
        "pineconeIndex": PINECONE_INDEX_NAME if VECTOR_BACKEND == "pinecone" else None,
        "pineconeNamespace": PINECONE_NAMESPACE if VECTOR_BACKEND == "pinecone" else None,
    }


_easyocr_reader: Any | None = None


def _easyocr_lang_list(raw_lang: str) -> list[str]:
    """
    EasyOCR expects language codes like 'en', 'fr', etc.
    If the env uses common 3-letter codes (e.g. 'eng'), shorten to 2 letters (eng -> en).
    """
    raw = str(raw_lang or "").strip().lower()
    if not raw:
        return ["en"]

    parts = [p for p in re.split(r"[,\s]+", raw) if p]
    mapped: list[str] = []
    for p in parts:
        if len(p) == 3:
            mapped.append(p[:2])
        else:
            mapped.append(p)
    return mapped or ["en"]


def _get_easyocr_reader() -> Any | None:
    global _easyocr_reader
    if easyocr is None:
        return None
    if _easyocr_reader is not None:
        return _easyocr_reader

    langs = _easyocr_lang_list(OCR_LANG)
    use_gpu = OCR_USE_GPU
    if use_gpu:
        try:
            import torch  # imported lazily; only needed if GPU requested

            use_gpu = bool(torch.cuda.is_available())
        except Exception:  # noqa: BLE001
            use_gpu = False

    try:
        _easyocr_reader = easyocr.Reader(langs, gpu=use_gpu)
    except Exception:  # noqa: BLE001
        _easyocr_reader = None
    return _easyocr_reader


def extract_text_from_file(filename: str, file_bytes: bytes) -> str:
    lower_name = filename.lower()

    if lower_name.endswith(".pdf"):
        reader = PdfReader(io.BytesIO(file_bytes))
        page_texts: list[str] = []
        for page in reader.pages:
            # Try default extraction first, then layout-style fallback.
            text = (page.extract_text() or "").strip()
            if not text:
                try:
                    text = (page.extract_text(extraction_mode="layout") or "").strip()
                except Exception:  # noqa: BLE001
                    text = ""
            page_texts.append(text)
        extracted = "\n\n".join(page_texts).strip()
        if extracted:
            return extracted

        if ENABLE_OCR_FALLBACK:
            ocr_text = ocr_pdf_with_easyocr(file_bytes)
            if ocr_text:
                return ocr_text

        return extracted

    if lower_name.endswith(".docx"):
        document = Document(io.BytesIO(file_bytes))
        return "\n\n".join(paragraph.text for paragraph in document.paragraphs).strip()

    if lower_name.endswith(".doc"):
        # Legacy .doc is not reliably parseable without external converters.
        # Try best-effort decoding variants before giving up.
        utf8_text = file_bytes.decode("utf-8", errors="ignore").strip()
        if utf8_text:
            return utf8_text
        utf16_text = file_bytes.decode("utf-16", errors="ignore").strip()
        return utf16_text

    if lower_name.endswith(".csv"):
        decoded = file_bytes.decode("utf-8", errors="ignore")
        rows = list(csv.reader(io.StringIO(decoded)))
        return "\n".join(", ".join(cell for cell in row if cell) for row in rows).strip()

    if lower_name.endswith(".txt") or lower_name.endswith(".md") or lower_name.endswith(".json"):
        return file_bytes.decode("utf-8", errors="ignore").strip()

    raise HTTPException(status_code=400, detail="Unsupported file type. Use PDF, DOC/DOCX, CSV, or TXT.")


def ocr_pdf_with_easyocr(file_bytes: bytes) -> str:
    """
    OCR fallback for scanned PDFs without embedded text.
    Uses EasyOCR (no system-wide Tesseract dependency).
    """
    if pdfium is None or easyocr is None:
        return ""

    reader = _get_easyocr_reader()
    if reader is None:
        return ""

    try:
        import numpy as np
    except Exception:  # noqa: BLE001
        return ""

    try:
        pdf = pdfium.PdfDocument(io.BytesIO(file_bytes))
    except Exception:  # noqa: BLE001
        return ""

    extracted_pages: list[str] = []

    try:
        page_count = min(len(pdf), OCR_MAX_PAGES)
        scale = max(1.0, OCR_DPI / 72.0)

        for page_index in range(page_count):
            page = pdf[page_index]
            bitmap = page.render(scale=scale)
            image = bitmap.to_pil()
            if image.mode != "RGB":
                image = image.convert("RGB")

            try:
                # easyocr returns [(bbox, text, conf), ...] when detail=1
                # detail=0 returns only text lines, which is what we need for downstream chunking.
                ocr_lines = reader.readtext(np.array(image), detail=0) or []
                page_text = "\n".join(line.strip() for line in ocr_lines if str(line).strip()).strip()
                if page_text:
                    extracted_pages.append(page_text)
            except Exception:  # noqa: BLE001
                continue
    except Exception:  # noqa: BLE001
        return ""
    finally:
        try:
            pdf.close()
        except Exception:  # noqa: BLE001
            pass

    return "\n".join(extracted_pages).strip()


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "backend-python",
        "vectorBackend": VECTOR_BACKEND,
        "pineconeIndex": PINECONE_INDEX_NAME if VECTOR_BACKEND == "pinecone" else None,
        "pineconeNamespace": PINECONE_NAMESPACE if VECTOR_BACKEND == "pinecone" else None,
    }


@app.post("/analyze")
def analyze(request: AnalyzeRequest) -> dict:
    selected_checklist = request.checklist_items or load_checklist_items_for_framework(request.framework)
    selected_checklist = limit_checklist_items(selected_checklist)
    return run_analysis(
        company_name=request.company_name,
        framework=request.framework,
        document_text=request.document_text,
        checklist_items=selected_checklist,
    )


@app.post("/analyze-file")
async def analyze_file(
    company_name: str = Form(...),
    framework: str = Form(...),
    checklist_items: str = Form("[]"),
    file: UploadFile = File(...),
) -> dict:
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    parsed_checklist: list[ChecklistItem]
    if checklist_items and checklist_items.strip() and checklist_items.strip() != "[]":
        try:
            checklist_data = json.loads(checklist_items)
            parsed_checklist = [ChecklistItem.model_validate(item) for item in checklist_data]
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=400, detail=f"Invalid checklist payload: {exc}") from exc
    else:
        parsed_checklist = load_checklist_items_for_framework(framework)

    parsed_checklist = limit_checklist_items(parsed_checklist)

    extracted_text = await asyncio.to_thread(extract_text_from_file, file.filename or "uploaded_file", raw)
    if len(extracted_text.strip()) == 0:
        # Do not hard-fail: return analysis response with a marker text so UI can continue.
        # This happens often for scanned PDFs without embedded text.
        extracted_text = (
            "No extractable text was found in this document. "
            "If this is a scanned PDF or legacy DOC, convert it to searchable PDF/DOCX."
        )

    return await asyncio.to_thread(
        run_analysis,
        company_name=company_name,
        framework=framework,
        document_text=extracted_text,
        checklist_items=parsed_checklist,
    )


@app.post("/ingest-file")
async def ingest_file(
    company_name: str = Form(...),
    framework: str = Form(...),
    file: UploadFile = File(...),
) -> dict:
    """
    Ingest: extract text -> chunk -> upsert vectors into Pinecone only.
    """
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    extracted_text = await asyncio.to_thread(extract_text_from_file, file.filename or "uploaded_file", raw)
    if len(extracted_text.strip()) == 0:
        raise HTTPException(status_code=400, detail="No extractable text found in uploaded file.")
    return await asyncio.to_thread(ingest_document, company_name, framework, extracted_text)


def _escape_csv_cell(value: Any) -> str:
    text = str(value if value is not None else "")
    if "," in text or '"' in text or "\n" in text:
        return '"' + text.replace('"', '""') + '"'
    return text


def _load_api_frameworks() -> list[dict[str, str]]:
    index_path = DATABASE_DIR / "framework_index.json"
    if index_path.exists():
        try:
            data = json.loads(index_path.read_text(encoding="utf-8"))
            names = data.get("frameworks", [])
            if names:
                return [{"id": str(n), "name": str(n)} for n in names]
        except Exception:  # noqa: BLE001
            pass
    return [
        {"id": "FRS102", "name": "FRS102"},
        {"id": "FRS102(1A)", "name": "FRS102(1A)"},
        {"id": "FRS105", "name": "FRS105"},
        {"id": "IFRS", "name": "IFRS"},
    ]


def _format_extracted_text_for_display(text: str) -> str:
    """
    Normalize PDF/DOC text for the Financial Statement Text box: clean whitespace
    and insert line breaks after sentence boundaries (best-effort readability).
    """
    if not text:
        return text
    t = text.replace("\r\n", "\n").replace("\r", "\n")
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\n[ \t]+", "\n", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    # One line per sentence where a new sentence starts with a capital (common in IFRS prose)
    t = re.sub(r"(?<=[.!?])\s+(?=[A-Z(])", "\n", t)
    return t.strip()


def _pdf_ascii_safe(text: str) -> str:
    return "".join(c if ord(c) < 256 else "?" for c in (text or ""))


def _build_export_pdf_bytes(body: ExportApiBody) -> bytes:
    try:
        from fpdf import FPDF
    except ModuleNotFoundError as exc:
        raise HTTPException(
            status_code=503,
            detail="PDF export requires fpdf2. Install with: pip install fpdf2",
        ) from exc

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, "Sparkz Disclosure Checklist Report", ln=True)
    pdf.set_font("Helvetica", "", 11)
    ts = datetime.now(timezone.utc).isoformat()
    pdf.cell(0, 8, f"Generated: {ts}", ln=True)
    pdf.cell(0, 8, f"Company: {_pdf_ascii_safe(body.companyName)}", ln=True)
    pdf.cell(0, 8, f"Framework: {_pdf_ascii_safe(body.framework)}", ln=True)
    pdf.ln(4)
    totals = body.totals
    pdf.multi_cell(
        0,
        8,
        (
            f"Total: {totals.get('total', '')} | Missing: {totals.get('missing', '')} | "
            f"Partially Met: {totals.get('partial', '')} | Fully Met: {totals.get('fullyMet', '')}"
        ),
    )
    pdf.ln(4)

    for index, row in enumerate(body.results[:300], start=1):
        rid = _pdf_ascii_safe(str(row.get("id", "")))
        status = _pdf_ascii_safe(str(row.get("status", "")))
        score = row.get("score", "")
        req = _pdf_ascii_safe(str(row.get("requirement", ""))[:500])
        ev = _pdf_ascii_safe(str(row.get("evidence", ""))[:240])
        pdf.set_font("Helvetica", "B", 11)
        pdf.multi_cell(0, 8, f"{index}. {rid} - {status} (score: {score})")
        pdf.set_font("Helvetica", "", 10)
        pdf.multi_cell(0, 6, f"Requirement: {req}")
        pdf.multi_cell(0, 6, f"Evidence: {ev}")
        pdf.ln(3)
        if pdf.get_y() > 270:
            pdf.add_page()

    out = pdf.output(dest="S")
    if isinstance(out, str):
        return out.encode("latin-1")
    return bytes(out)


@app.get("/api/frameworks")
def api_frameworks() -> list[dict[str, str]]:
    return sorted(_load_api_frameworks(), key=lambda x: x["name"])


@app.get("/api/integration-status")
def api_integration_status() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "sparkz-python",
        "python": "ok",
        "vectorBackend": VECTOR_BACKEND,
    }


@app.get("/api/extract-preview")
def api_extract_preview_probe() -> dict[str, str]:
    """Probe: confirms this route is registered (use POST with multipart `file` for extraction)."""
    return {"detail": "POST multipart form field 'file' to extract text for the upload preview."}


@app.post("/api/extract-preview")
async def api_extract_preview(file: UploadFile = File(...)) -> dict[str, Any]:
    """Extract text from PDF/DOC/DOCX/CSV/TXT for display in the upload dashboard textarea."""
    raw = await file.read()
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"Uploaded file is too large. Maximum supported size is {MAX_UPLOAD_BYTES // (1024 * 1024)}MB.",
        )
    if not raw:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    try:
        text = await asyncio.to_thread(extract_text_from_file, file.filename or "uploaded_file", raw)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"Could not read file: {exc}") from exc

    stripped = (text or "").strip()
    if not stripped:
        placeholder = (
            "No extractable text was found in this document. "
            "If this is a scanned PDF or legacy DOC, convert it to searchable PDF/DOCX."
        )
        return {
            "text": placeholder,
            "truncated": False,
            "extractedLength": 0,
            "previewLength": len(placeholder),
            "emptyExtraction": True,
        }

    extracted_length = len(stripped)
    display_text = _format_extracted_text_for_display(stripped)
    truncated = len(display_text) > DOCUMENT_TEXT_MAX_CHARS
    preview_text = display_text[:DOCUMENT_TEXT_MAX_CHARS] if truncated else display_text
    return {
        "text": preview_text,
        "truncated": truncated,
        "extractedLength": extracted_length,
        "previewLength": len(preview_text),
        "emptyExtraction": False,
    }


@app.post("/api/analyze")
def api_analyze(body: AnalyzeFrontendBody) -> dict:
    if not body.companyName.strip():
        raise HTTPException(status_code=400, detail="companyName is required.")
    if not body.documentText.strip():
        raise HTTPException(status_code=400, detail="documentText is required.")
    checklist = limit_checklist_items(load_checklist_items_for_framework(body.framework))
    if not checklist:
        raise HTTPException(status_code=400, detail="No checklist configured for selected framework.")
    return run_analysis(
        company_name=body.companyName.strip(),
        framework=body.framework,
        document_text=body.documentText,
        checklist_items=checklist,
    )


@app.post("/api/analyze-upload")
async def api_analyze_upload(
    companyName: str = Form(...),
    framework: str = Form(...),
    file: UploadFile = File(...),
) -> dict:
    if not companyName.strip():
        raise HTTPException(status_code=400, detail="companyName is required.")
    raw = await file.read()
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"Uploaded file is too large. Maximum supported size is {MAX_UPLOAD_BYTES // (1024 * 1024)}MB.",
        )
    if not raw:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    checklist = limit_checklist_items(load_checklist_items_for_framework(framework))
    if not checklist:
        raise HTTPException(status_code=400, detail="No checklist configured for selected framework.")

    extracted_text = await asyncio.to_thread(extract_text_from_file, file.filename or "uploaded_file", raw)
    if len(extracted_text.strip()) == 0:
        extracted_text = (
            "No extractable text was found in this document. "
            "If this is a scanned PDF or legacy DOC, convert it to searchable PDF/DOCX."
        )

    return await asyncio.to_thread(
        run_analysis,
        company_name=companyName.strip(),
        framework=framework,
        document_text=extracted_text,
        checklist_items=checklist,
    )


@app.post("/api/export/csv")
def api_export_csv(body: ExportApiBody) -> Response:
    if not body.companyName or not body.framework or not body.totals or not body.results:
        raise HTTPException(status_code=400, detail="Invalid analysis payload for CSV export.")

    timestamp = datetime.now(timezone.utc).isoformat()
    lines: list[str] = [
        "Sparkz Disclosure Checklist Report",
        f"Generated At,{_escape_csv_cell(timestamp)}",
        f"Company,{_escape_csv_cell(body.companyName)}",
        f"Framework,{_escape_csv_cell(body.framework)}",
        f"Total Disclosures,{_escape_csv_cell(body.totals.get('total'))}",
        f"Missing,{_escape_csv_cell(body.totals.get('missing'))}",
        f"Partially Met,{_escape_csv_cell(body.totals.get('partial'))}",
        f"Fully Met,{_escape_csv_cell(body.totals.get('fullyMet'))}",
        "",
        "ID,Requirement,Status,Score,Evidence",
    ]
    for row in body.results:
        lines.append(
            ",".join(
                [
                    _escape_csv_cell(row.get("id")),
                    _escape_csv_cell(row.get("requirement")),
                    _escape_csv_cell(row.get("status")),
                    _escape_csv_cell(row.get("score")),
                    _escape_csv_cell(row.get("evidence")),
                ]
            )
        )
    csv_text = "\n".join(lines)
    safe_company = re.sub(r"[^a-zA-Z0-9_-]", "_", str(body.companyName))
    filename = f"sparkz_report_{safe_company}_{int(datetime.now(timezone.utc).timestamp() * 1000)}.csv"
    return Response(
        content=csv_text.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/api/export/pdf")
def api_export_pdf(body: ExportApiBody) -> Response:
    if not body.companyName or not body.framework or not body.totals or not body.results:
        raise HTTPException(status_code=400, detail="Invalid analysis payload for PDF export.")

    pdf_bytes = _build_export_pdf_bytes(body)
    safe_company = re.sub(r"[^a-zA-Z0-9_-]", "_", str(body.companyName))
    filename = f"sparkz_report_{safe_company}_{int(datetime.now(timezone.utc).timestamp() * 1000)}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )