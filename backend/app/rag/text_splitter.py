import re
from dataclasses import dataclass
from typing import List, Optional, Sequence

from app.rag.document_parser import ExtractedPage


@dataclass
class PolicyChunk:
    chunk_id: str
    policy_id: int
    company_name: str
    filename: str
    policy_title: str
    policy_category: str
    page_number: int
    section: str
    chunk_index: int
    text: str


HEADING_PATTERN = re.compile(
    r"^(?:"
    r"section\s+\d+(?:\.\d+)*[:.\s-]+|"
    r"[IVXLCDM]{1,6}\.\s*(?:\([A-Z]\)\.?\s*)?|"
    r"\([A-Z]\)\.?\s+|"
    r"\d+(?:\.\d+)*\.\s+"
    r")[A-Za-z].{2,95}$",
    re.IGNORECASE,
)


def _detect_section_heading(line: str) -> Optional[str]:
    cleaned = line.strip()
    if len(cleaned) < 4 or len(cleaned) > 95:
        return None
    if HEADING_PATTERN.match(cleaned):
        return cleaned
    # Detect standalone concise title headings (no ending sentence period, 1-8 words, starts uppercase)
    words = cleaned.split()
    if (
        1 <= len(words) <= 8
        and cleaned[0].isupper()
        and not cleaned.endswith((".", ",", ";", ":"))
        and not cleaned.startswith(("•", "-", "*"))
        and not any(ch.isdigit() for ch in cleaned)
    ):
        return cleaned
    if cleaned.isupper() and len(words) <= 8 and any(c.isalpha() for c in cleaned):
        return cleaned.title()
    return None


class RecursiveCharacterTextSplitter:
    """Split text recursively using ordered separators while preserving chunk overlap."""

    def __init__(
        self,
        chunk_size: int = 900,
        chunk_overlap: int = 180,
        separators: Optional[Sequence[str]] = None,
    ) -> None:
        if chunk_overlap >= chunk_size:
            raise ValueError("chunk_overlap must be smaller than chunk_size")
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self.separators = list(separators or ["\n\n", "\n", ". ", " ", ""])

    def split_text(self, text: str) -> List[str]:
        cleaned = (text or "").strip()
        if not cleaned:
            return []
        if len(cleaned) <= self.chunk_size:
            return [cleaned]
        return self._split_recursive(cleaned, self.separators)

    def _split_recursive(self, text: str, separators: List[str]) -> List[str]:
        if len(text) <= self.chunk_size:
            return [text]

        separator = ""
        remaining_seps: List[str] = []
        for idx, sep in enumerate(separators):
            if sep == "" or sep in text:
                separator = sep
                remaining_seps = separators[idx + 1 :]
                break

        if separator == "":
            return self._hard_split(text)

        parts = text.split(separator)
        merged: List[str] = []
        current = ""

        for part in parts:
            piece = part.strip()
            if not piece:
                continue
            candidate = f"{current}{separator}{piece}" if current else piece
            if len(candidate) <= self.chunk_size:
                current = candidate
                continue

            if current:
                merged.append(current)
                overlap_tail = current[-self.chunk_overlap :] if self.chunk_overlap > 0 else ""
            else:
                overlap_tail = ""

            if len(piece) > self.chunk_size:
                if remaining_seps:
                    merged.extend(self._split_recursive(piece, remaining_seps))
                else:
                    merged.extend(self._hard_split(piece))
                current = ""
            else:
                if overlap_tail and len(overlap_tail) + len(separator) + len(piece) <= self.chunk_size:
                    current = f"{overlap_tail.lstrip()}{separator}{piece}".strip()
                else:
                    current = piece

        if current:
            merged.append(current)
        return merged

    def _hard_split(self, text: str) -> List[str]:
        step = max(1, self.chunk_size - self.chunk_overlap)
        chunks = []
        for start in range(0, len(text), step):
            seg = text[start : start + self.chunk_size].strip()
            if seg:
                chunks.append(seg)
            if start + self.chunk_size >= len(text):
                break
        return chunks


def split_policy_pages(
    policy_id: int,
    filename: str,
    pages: List[ExtractedPage],
    company_name: str = "General",
    policy_title: str = "Company Policy",
    policy_category: str = "Expense Policy",
    chunk_size: int = 900,
    chunk_overlap: int = 180,
) -> List[PolicyChunk]:
    """Split extracted policy pages into section-aware overlapping chunks with full metadata."""
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    )
    all_chunks: List[PolicyChunk] = []
    running_section = policy_title or "General Policy"
    chunk_idx = 0

    for page in pages:
        segments: List[tuple[str, str]] = []
        current_lines: List[str] = []
        seg_section = running_section

        for line in page.text.splitlines():
            heading = _detect_section_heading(line)
            if heading:
                if current_lines:
                    segments.append((seg_section, "\n".join(current_lines)))
                    current_lines = []
                seg_section = heading
                running_section = heading
                current_lines.append(line)
            else:
                current_lines.append(line)

        if current_lines:
            segments.append((seg_section, "\n".join(current_lines)))

        for section_title, seg_text in segments:
            for chunk_text in splitter.split_text(seg_text):
                all_chunks.append(
                    PolicyChunk(
                        chunk_id=f"policy_{policy_id}_p{page.page_number}_c{chunk_idx}",
                        policy_id=int(policy_id),
                        company_name=company_name[:120],
                        filename=filename,
                        policy_title=policy_title[:255],
                        policy_category=policy_category[:120],
                        page_number=int(page.page_number),
                        section=section_title[:160],
                        chunk_index=chunk_idx,
                        text=chunk_text,
                    )
                )
                chunk_idx += 1

    return all_chunks
