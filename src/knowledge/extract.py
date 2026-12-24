"""Extract plain text from an uploaded document for RAG ingestion.

Supports PDF (via pypdf) and text-like formats (txt/md/html/csv). Detection is by
extension first, then by magic bytes, so a mislabeled file still works.
"""
import io


def extract_text(filename: str, data: bytes) -> str:
    """Return the extracted text of an uploaded file (best-effort, empty if none)."""
    name = (filename or "").lower()

    if name.endswith(".pdf") or data[:5] == b"%PDF-":
        try:
            from pypdf import PdfReader

            reader = PdfReader(io.BytesIO(data))
            pages = [(page.extract_text() or "") for page in reader.pages]
            return "\n\n".join(pages).strip()
        except Exception:
            return ""

    # Text-like formats: decode as UTF-8, ignoring undecodable bytes.
    try:
        return data.decode("utf-8", errors="ignore").strip()
    except Exception:
        return ""


def source_type_for(filename: str) -> str:
    name = (filename or "").lower()
    for ext in ("pdf", "md", "txt", "html", "csv"):
        if name.endswith("." + ext):
            return ext
    return "text"
