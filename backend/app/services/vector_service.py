import json
import logging
import re
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from app.config import get_settings
from app.models.models import Claim
from app.utils.constants import CATEGORY_ALIASES, EXPENSE_CATEGORIES

logger = logging.getLogger(__name__)

_embedding_model = None
_chroma_client = None
_chroma_collection = None
_faiss_index = None
_faiss_id_map: List[int] = []


def _get_embedding_model():
    global _embedding_model
    if _embedding_model is None:
        from sentence_transformers import SentenceTransformer
        settings = get_settings()
        logger.info("Loading SentenceTransformer model: %s", settings.EMBEDDING_MODEL)
        _embedding_model = SentenceTransformer(settings.EMBEDDING_MODEL)
    return _embedding_model


def _get_chroma_collection():
    global _chroma_client, _chroma_collection
    if _chroma_collection is None:
        import chromadb
        settings = get_settings()
        _chroma_client = chromadb.PersistentClient(path=settings.CHROMA_PERSIST_DIR)
        _chroma_collection = _chroma_client.get_or_create_collection(
            name="expense_claims",
            metadata={"hnsw:space": "cosine"},
        )
    return _chroma_collection


def _faiss_paths() -> Tuple[Path, Path]:
    settings = get_settings()
    base = Path(settings.FAISS_PERSIST_DIR)
    base.mkdir(parents=True, exist_ok=True)
    return base / "claims.index", base / "claim_ids.json"


def _load_or_init_faiss(dim: int = 384):
    global _faiss_index, _faiss_id_map
    if _faiss_index is not None:
        return _faiss_index, _faiss_id_map
    import faiss
    idx_path, map_path = _faiss_paths()
    if idx_path.exists() and map_path.exists():
        _faiss_index = faiss.read_index(str(idx_path))
        _faiss_id_map = json.loads(map_path.read_text(encoding="utf-8"))
    else:
        _faiss_index = faiss.IndexFlatIP(dim)
        _faiss_id_map = []
    return _faiss_index, _faiss_id_map


def _save_faiss():
    if _faiss_index is None:
        return
    import faiss
    idx_path, map_path = _faiss_paths()
    faiss.write_index(_faiss_index, str(idx_path))
    map_path.write_text(json.dumps(_faiss_id_map), encoding="utf-8")


def build_claim_document_text(claim: Claim) -> str:
    parts = [
        f"Merchant: {claim.merchant_name or 'Unknown'}",
        f"Category: {claim.expense_category or 'Other'}",
        f"Purpose: {claim.expense_purpose or ''}",
        f"Amount: {claim.total_amount or ''} {claim.currency or ''}",
        f"Date: {claim.receipt_date.isoformat() if claim.receipt_date else ''}",
        f"Payment: {claim.payment_method or ''}",
        f"Receipt Number: {claim.receipt_number or ''}",
    ]
    if claim.receipt and claim.receipt.ocr_text:
        parts.append(f"OCR: {claim.receipt.ocr_text[:1200]}")
    return " | ".join(p for p in parts if p)


def index_claim_embedding(claim: Claim) -> bool:
    """Embed claim document using Hugging Face sentence-transformers and persist to ChromaDB (and FAISS if selected)."""
    settings = get_settings()
    try:
        model = _get_embedding_model()
        doc_text = build_claim_document_text(claim)
        vector = model.encode([doc_text], normalize_embeddings=True)[0]
        vec_list = vector.astype(float).tolist()

        metadata = {
            "claim_id": int(claim.id),
            "user_id": int(claim.user_id),
            "category": claim.expense_category or "Other",
            "merchant": (claim.merchant_name or "")[:120],
            "currency": claim.currency or "INR",
        }

        # Always keep ChromaDB updated as primary vector DB
        collection = _get_chroma_collection()
        collection.upsert(
            ids=[f"claim_{claim.id}"],
            embeddings=[vec_list],
            documents=[doc_text],
            metadatas=[metadata],
        )

        # Optional FAISS index update if configured or already initialized
        if settings.VECTOR_BACKEND.lower() == "faiss":
            index, id_map = _load_or_init_faiss(len(vec_list))
            if claim.id not in id_map:
                arr = np.array([vec_list], dtype="float32")
                index.add(arr)
                id_map.append(int(claim.id))
                _save_faiss()

        return True
    except Exception as exc:
        logger.warning("Primary vector indexing unavailable (%s); persisting local TF-IDF document cache.", exc)
        _upsert_local_doc_cache(claim.id, claim.user_id, build_claim_document_text(claim))
        return False


def _local_cache_path() -> Path:
    settings = get_settings()
    base = Path(settings.CHROMA_PERSIST_DIR)
    base.mkdir(parents=True, exist_ok=True)
    return base / "local_docs_cache.json"


def _upsert_local_doc_cache(claim_id: int, user_id: int, doc_text: str) -> None:
    path = _local_cache_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except Exception:
        data = {}
    data[str(claim_id)] = {"claim_id": int(claim_id), "user_id": int(user_id), "text": doc_text}
    path.write_text(json.dumps(data), encoding="utf-8")


def _query_local_tfidf(query_text: str, top_k: int, user_id: Optional[int]) -> List[Tuple[int, float]]:
    path = _local_cache_path()
    if not path.exists():
        return []
    try:
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.metrics.pairwise import cosine_similarity

        data = json.loads(path.read_text(encoding="utf-8"))
        entries = [
            v for v in data.values()
            if user_id is None or int(v.get("user_id", -1)) == int(user_id)
        ]
        if not entries:
            return []
        corpus = [e["text"] for e in entries]
        vec = TfidfVectorizer(stop_words="english")
        matrix = vec.fit_transform(corpus + [query_text])
        sims = cosine_similarity(matrix[-1], matrix[:-1])[0]
        scored = [
            (int(entries[i]["claim_id"]), round(float(sims[i]), 4))
            for i in range(len(entries))
            if sims[i] > 0.01
        ]
        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[:top_k]
    except Exception:
        return []


def delete_claim_embedding(claim_id: int) -> None:
    try:
        collection = _get_chroma_collection()
        collection.delete(ids=[f"claim_{claim_id}"])
    except Exception as exc:
        logger.warning("Failed to delete embedding for claim %s: %s", claim_id, exc)
    try:
        path = _local_cache_path()
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if str(claim_id) in data:
                data.pop(str(claim_id), None)
                path.write_text(json.dumps(data), encoding="utf-8")
    except Exception:
        pass


def query_similar_claims(
    query_text: str,
    top_k: int = 15,
    user_id: Optional[int] = None,
) -> List[Tuple[int, float]]:
    """Return list of (claim_id, cosine_similarity) using configured vector backend."""
    settings = get_settings()
    try:
        model = _get_embedding_model()
        q_vec = model.encode([query_text], normalize_embeddings=True)[0]

        if settings.VECTOR_BACKEND.lower() == "faiss":
            import faiss
            index, id_map = _load_or_init_faiss(len(q_vec))
            if index.ntotal == 0:
                return []
            k = min(top_k, index.ntotal)
            distances, indices = index.search(np.array([q_vec], dtype="float32"), k)
            out: List[Tuple[int, float]] = []
            for score, idx in zip(distances[0], indices[0]):
                if idx >= 0 and idx < len(id_map):
                    out.append((int(id_map[idx]), float(score)))
            return out

        collection = _get_chroma_collection()
        count = collection.count()
        if count == 0:
            return []

        where_filter = {"user_id": int(user_id)} if user_id is not None else None
        res = collection.query(
            query_embeddings=[q_vec.astype(float).tolist()],
            n_results=min(top_k, count),
            where=where_filter,
        )
        ids = (res.get("ids") or [[]])[0]
        distances = (res.get("distances") or [[]])[0]
        results: List[Tuple[int, float]] = []
        for doc_id, dist in zip(ids, distances):
            try:
                cid = int(str(doc_id).replace("claim_", ""))
                # Chroma cosine distance = 1 - cosine_similarity
                sim = max(0.0, min(1.0, 1.0 - float(dist)))
                results.append((cid, round(sim, 4)))
            except ValueError:
                continue
        return results
    except Exception as exc:
        logger.warning("Primary vector search unavailable (%s); using local TF-IDF cosine fallback.", exc)
        return _query_local_tfidf(query_text, top_k=top_k, user_id=user_id)


MONTH_MAP = {
    "january": 1, "jan": 1,
    "february": 2, "feb": 2,
    "march": 3, "mar": 3,
    "april": 4, "apr": 4,
    "may": 5,
    "june": 6, "jun": 6,
    "july": 7, "jul": 7,
    "august": 8, "aug": 8,
    "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10,
    "november": 11, "nov": 11,
    "december": 12, "dec": 12,
}


def parse_natural_language_query(query: str) -> Dict[str, Any]:
    """
    Extract exact numeric, date, category, and merchant filters from natural language queries:
    - "Show all food expenses"
    - "Find receipts above ₹1,000"
    - "Find transportation expenses from December"
    - "Show claims from ABC Restaurant"
    """
    q = query.strip()
    low = q.lower()
    filters: Dict[str, Any] = {}

    # Amount comparisons: above/over/more than/> vs under/below/less than/<
    above_match = re.search(
        r"(?:above|over|greater\s+than|more\s+than|>=?|at\s+least)\s*(?:₹|rs\.?|inr|\$|usd|eur|gbp)?\s*([\d,]+(?:\.\d{1,2})?)",
        low,
    )
    if above_match:
        filters["min_amount"] = Decimal(above_match.group(1).replace(",", ""))

    below_match = re.search(
        r"(?:below|under|less\s+than|<=?|at\s+most)\s*(?:₹|rs\.?|inr|\$|usd|eur|gbp)?\s*([\d,]+(?:\.\d{1,2})?)",
        low,
    )
    if below_match:
        filters["max_amount"] = Decimal(below_match.group(1).replace(",", ""))

    # Category detection
    for cat in EXPENSE_CATEGORIES:
        if cat.lower() in low:
            filters["category"] = cat
            break
    if "category" not in filters:
        for alias, canonical in CATEGORY_ALIASES.items():
            if re.search(rf"\b{re.escape(alias)}\b", low):
                filters["category"] = canonical
                break

    # Month / Year detection
    for m_name, m_num in MONTH_MAP.items():
        if re.search(rf"\b{m_name}\b", low):
            filters["month"] = m_num
            break
    year_match = re.search(r"\b(20\d{2})\b", low)
    if year_match:
        filters["year"] = int(year_match.group(1))

    # Merchant hint: "from <Merchant>" (when not followed by a month)
    from_match = re.search(r"\bfrom\s+([A-Za-z0-9 &.'\-]{2,50})$", q, re.IGNORECASE)
    if from_match:
        candidate = from_match.group(1).strip()
        if candidate.lower() not in MONTH_MAP and not re.fullmatch(r"20\d{2}", candidate):
            filters["merchant_hint"] = candidate

    return filters
