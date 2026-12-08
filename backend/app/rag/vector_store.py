import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from app.config import get_settings
from app.rag.document_parser import extract_policy_pages, summarize_extraction_method
from app.rag.policy_classifier import classify_policy_document
from app.rag.text_splitter import split_policy_pages

logger = logging.getLogger(__name__)

_policy_embed_model = None
_policy_chroma_client = None
_policy_chroma_collection = None

POLICY_COLLECTION_NAME = "company_policies"


@dataclass
class RetrievedPolicyChunk:
    chunk_id: str
    policy_id: int
    company_name: str
    document_name: str
    policy_title: str
    policy_category: str
    page_number: int
    section: str
    excerpt: str
    relevance_score: float


def _store_json_path() -> Path:
    settings = get_settings()
    base = Path(settings.CHROMA_PERSIST_DIR)
    base.mkdir(parents=True, exist_ok=True)
    return base / "policy_chunks_store.json"


def _load_local_store() -> Dict[str, Any]:
    path = _store_json_path()
    if not path.exists():
        return {"chunks": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("chunks"), dict):
            return data
    except Exception as exc:
        logger.warning("Failed to read local policy chunk store (%s); resetting empty store.", exc)
    return {"chunks": {}}


def _save_local_store(store: Dict[str, Any]) -> None:
    path = _store_json_path()
    path.write_text(json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")


def _get_embedding_model():
    global _policy_embed_model
    if _policy_embed_model is None:
        from sentence_transformers import SentenceTransformer

        settings = get_settings()
        logger.info("Loading SentenceTransformer embedding model for policies: %s", settings.EMBEDDING_MODEL)
        _policy_embed_model = SentenceTransformer(settings.EMBEDDING_MODEL)
    return _policy_embed_model


def _get_policy_collection():
    global _policy_chroma_client, _policy_chroma_collection
    if _policy_chroma_collection is None:
        import chromadb

        settings = get_settings()
        _policy_chroma_client = chromadb.PersistentClient(path=settings.CHROMA_PERSIST_DIR)
        _policy_chroma_collection = _policy_chroma_client.get_or_create_collection(
            name=POLICY_COLLECTION_NAME,
            metadata={"hnsw:space": "cosine"},
        )
    return _policy_chroma_collection


def get_policy_vector_status() -> Dict[str, Any]:
    store = _load_local_store()
    local_count = len(store.get("chunks", {}))
    chroma_active = False
    chroma_count = 0
    try:
        col = _get_policy_collection()
        chroma_count = int(col.count())
        chroma_active = True
    except Exception:
        chroma_active = False

    return {
        "vector_backend": "chromadb" if chroma_active else "local_tfidf_persistent",
        "chromadb_available": chroma_active,
        "indexed_chunks": chroma_count if chroma_active and chroma_count > 0 else local_count,
    }


def index_policy_document(
    policy_id: int,
    filename: str,
    file_path: Path,
    file_format: str,
    company_name: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Extract (with scanned PDF OCR fallback), classify company scope, split into chunks,
    embed, and persist chunks to ChromaDB and local persistent store.
    """
    pages = extract_policy_pages(file_path, file_format)
    extraction_method = summarize_extraction_method(pages)
    classification = classify_policy_document(
        filename=filename,
        pages=pages,
        company_override=company_name,
    )

    chunks = split_policy_pages(
        policy_id=policy_id,
        filename=filename,
        pages=pages,
        company_name=classification.company_name,
        policy_title=classification.policy_title,
        policy_category=classification.policy_category,
        chunk_size=900,
        chunk_overlap=180,
    )
    if not chunks:
        raise ValueError(f"Policy document '{filename}' produced zero text chunks.")

    store = _load_local_store()
    chunks_map: Dict[str, Dict[str, Any]] = store.get("chunks", {})
    for k in [cid for cid, entry in chunks_map.items() if int(entry.get("policy_id", -1)) == int(policy_id)]:
        chunks_map.pop(k, None)

    for ch in chunks:
        chunks_map[ch.chunk_id] = {
            "chunk_id": ch.chunk_id,
            "policy_id": int(ch.policy_id),
            "company_name": ch.company_name,
            "filename": ch.filename,
            "policy_title": ch.policy_title,
            "policy_category": ch.policy_category,
            "page_number": int(ch.page_number),
            "section": ch.section,
            "chunk_index": int(ch.chunk_index),
            "text": ch.text,
        }
    store["chunks"] = chunks_map
    _save_local_store(store)

    backend_used = "local_tfidf_persistent"
    try:
        model = _get_embedding_model()
        texts = [f"{ch.company_name} | {ch.policy_title} | {ch.section}\n{ch.text}" for ch in chunks]
        vectors = model.encode(texts, normalize_embeddings=True)
        vec_lists = [v.astype(float).tolist() for v in vectors]

        collection = _get_policy_collection()
        try:
            collection.delete(where={"policy_id": int(policy_id)})
        except Exception:
            pass

        collection.upsert(
            ids=[ch.chunk_id for ch in chunks],
            embeddings=vec_lists,
            documents=[ch.text for ch in chunks],
            metadatas=[
                {
                    "policy_id": int(ch.policy_id),
                    "company_name": ch.company_name,
                    "filename": ch.filename,
                    "policy_title": ch.policy_title,
                    "policy_category": ch.policy_category,
                    "page_number": int(ch.page_number),
                    "section": ch.section,
                    "chunk_index": int(ch.chunk_index),
                }
                for ch in chunks
            ],
        )
        backend_used = "chromadb"
    except Exception as exc:
        logger.warning(
            "ChromaDB / SentenceTransformers indexing unavailable (%s); using persistent local vector cache.",
            exc,
        )

    return {
        "page_count": len(pages),
        "chunk_count": len(chunks),
        "vector_backend": backend_used,
        "company_name": classification.company_name,
        "policy_title": classification.policy_title,
        "policy_category": classification.policy_category,
        "extraction_method": extraction_method,
        "scope_note": classification.scope_note,
    }


def delete_policy_chunks(policy_id: int) -> None:
    """Remove all indexed chunks belonging to policy_id from ChromaDB and persistent local store."""
    try:
        collection = _get_policy_collection()
        collection.delete(where={"policy_id": int(policy_id)})
    except Exception as exc:
        logger.warning("ChromaDB delete for policy %s skipped (%s).", policy_id, exc)

    try:
        store = _load_local_store()
        chunks_map: Dict[str, Any] = store.get("chunks", {})
        to_remove = [
            cid for cid, entry in chunks_map.items() if int(entry.get("policy_id", -1)) == int(policy_id)
        ]
        if to_remove:
            for cid in to_remove:
                chunks_map.pop(cid, None)
            store["chunks"] = chunks_map
            _save_local_store(store)
    except Exception as exc:
        logger.warning("Failed removing local chunks for policy %s: %s", policy_id, exc)


def _keyword_overlap_score(query_tokens: set, chunk_text: str, meta_str: str) -> float:
    if not query_tokens:
        return 0.0
    combined = f"{meta_str} {chunk_text}".lower()
    hits = sum(1 for tok in query_tokens if tok in combined)
    return hits / max(len(query_tokens), 1)


def _filter_entries(
    entries: List[Dict[str, Any]],
    company_name: Optional[str],
    exclude_categories: Optional[Set[str]],
) -> List[Dict[str, Any]]:
    filtered = entries
    if company_name and company_name.strip():
        target = company_name.strip().lower()
        filtered = [
            e for e in filtered if str(e.get("company_name") or "").strip().lower() == target
        ]
    elif exclude_categories:
        excluded_low = {c.lower() for c in exclude_categories}
        filtered = [
            e
            for e in filtered
            if str(e.get("policy_category") or "").strip().lower() not in excluded_low
        ]
    return filtered


def _diversify_chunks(chunks: List[RetrievedPolicyChunk], top_k: int, max_per_policy: int) -> List[RetrievedPolicyChunk]:
    if len(chunks) <= top_k:
        return chunks
    out: List[RetrievedPolicyChunk] = []
    counts: Dict[int, int] = {}
    for ch in chunks:
        cur = counts.get(ch.policy_id, 0)
        if cur >= max_per_policy:
            continue
        out.append(ch)
        counts[ch.policy_id] = cur + 1
        if len(out) >= top_k:
            return out
    for ch in chunks:
        if ch not in out:
            out.append(ch)
            if len(out) >= top_k:
                break
    return out


def _retrieve_via_local_tfidf(
    query_text: str,
    focus_terms: List[str],
    company_name: Optional[str],
    exclude_categories: Optional[Set[str]],
    top_k: int,
    min_score: float,
) -> List[RetrievedPolicyChunk]:
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_similarity

    store = _load_local_store()
    entries = _filter_entries(
        list(store.get("chunks", {}).values()),
        company_name=company_name,
        exclude_categories=exclude_categories,
    )
    if not entries:
        return []

    corpus = [
        f"{e.get('company_name', '')} {e.get('policy_title', '')} {e.get('section', '')}\n{e.get('text', '')}"
        for e in entries
    ]
    vectorizer = TfidfVectorizer(ngram_range=(1, 2), stop_words="english")
    matrix = vectorizer.fit_transform(corpus + [query_text])
    cos_sims = cosine_similarity(matrix[-1], matrix[:-1])[0]

    focus_set = {t.lower() for t in focus_terms if len(t) >= 3}
    scored: List[RetrievedPolicyChunk] = []
    for idx, entry in enumerate(entries):
        cos = float(cos_sims[idx])
        meta_str = f"{entry.get('company_name', '')} {entry.get('policy_title', '')} {entry.get('section', '')}"
        kw = _keyword_overlap_score(focus_set, entry.get("text", ""), meta_str)
        combined = round(min(1.0, (0.72 * cos) + (0.28 * kw)), 4)
        if combined >= min_score or cos >= min_score:
            scored.append(
                RetrievedPolicyChunk(
                    chunk_id=str(entry.get("chunk_id")),
                    policy_id=int(entry.get("policy_id", 0)),
                    company_name=str(entry.get("company_name") or "General Organization"),
                    document_name=str(entry.get("filename", "Policy Document")),
                    policy_title=str(entry.get("policy_title") or entry.get("filename", "Policy Document")),
                    policy_category=str(entry.get("policy_category") or "Company Policy"),
                    page_number=int(entry.get("page_number", 1)),
                    section=str(entry.get("section", "General Policy")),
                    excerpt=str(entry.get("text", "")),
                    relevance_score=combined,
                )
            )

    scored.sort(key=lambda item: item.relevance_score, reverse=True)
    max_per_doc = top_k if company_name else 3
    return _diversify_chunks(scored, top_k=top_k, max_per_policy=max_per_doc)


def retrieve_relevant_policy_chunks(
    query_text: str,
    focus_terms: Optional[List[str]] = None,
    company_name: Optional[str] = None,
    exclude_categories: Optional[Set[str]] = None,
    top_k: int = 8,
    min_score: float = 0.05,
) -> List[RetrievedPolicyChunk]:
    """Retrieve only the most relevant policy chunks, optionally scoped to a specific company."""
    terms = focus_terms or [t for t in re.findall(r"[A-Za-z]{3,}", query_text)]
    try:
        model = _get_embedding_model()
        collection = _get_policy_collection()
        total = int(collection.count())
        if total == 0:
            return []

        q_vec = model.encode([query_text], normalize_embeddings=True)[0]
        where_filter = {"company_name": company_name.strip()} if (company_name and company_name.strip()) else None
        res = collection.query(
            query_embeddings=[q_vec.astype(float).tolist()],
            n_results=min(max(top_k * 3, top_k), total),
            where=where_filter,
            include=["documents", "metadatas", "distances"],
        )
        ids = (res.get("ids") or [[]])[0]
        docs = (res.get("documents") or [[]])[0]
        metas = (res.get("metadatas") or [[]])[0]
        dists = (res.get("distances") or [[]])[0]

        excluded_low = {c.lower() for c in (exclude_categories or set())}
        focus_set = {t.lower() for t in terms if len(t) >= 3}
        hits: List[RetrievedPolicyChunk] = []
        for cid, doc_text, meta, dist in zip(ids, docs, metas, dists):
            m = meta or {}
            pol_cat = str(m.get("policy_category") or "Company Policy")
            if not where_filter and pol_cat.strip().lower() in excluded_low:
                continue
            cos_sim = max(0.0, min(1.0, 1.0 - float(dist)))
            comp = str(m.get("company_name") or "General Organization")
            title = str(m.get("policy_title") or m.get("filename") or "Policy Document")
            section = str(m.get("section") or "General Policy")
            kw = _keyword_overlap_score(focus_set, doc_text or "", f"{comp} {title} {section}")
            score = round(min(1.0, (0.8 * cos_sim) + (0.2 * kw)), 4)
            if score >= min_score:
                hits.append(
                    RetrievedPolicyChunk(
                        chunk_id=str(cid),
                        policy_id=int(m.get("policy_id", 0)),
                        company_name=comp,
                        document_name=str(m.get("filename") or "Policy Document"),
                        policy_title=title,
                        policy_category=pol_cat,
                        page_number=int(m.get("page_number", 1)),
                        section=section,
                        excerpt=str(doc_text or ""),
                        relevance_score=score,
                    )
                )

        hits.sort(key=lambda item: item.relevance_score, reverse=True)
        max_per_doc = top_k if where_filter else 3
        return _diversify_chunks(hits, top_k=top_k, max_per_policy=max_per_doc)
    except Exception as exc:
        logger.warning("ChromaDB retrieval unavailable (%s); querying local TF-IDF store.", exc)
        return _retrieve_via_local_tfidf(
            query_text=query_text,
            focus_terms=terms,
            company_name=company_name,
            exclude_categories=exclude_categories,
            top_k=top_k,
            min_score=min_score,
        )
