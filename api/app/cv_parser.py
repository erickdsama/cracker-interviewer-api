import io

from docx import Document
from pypdf import PdfReader

ALLOWED = {
    "application/pdf": "pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "text/plain": "txt",
}


def detect_kind(filename: str, content_type: str | None, data: bytes) -> str | None:
    if data[:4] == b"%PDF":
        return "pdf"
    if data[:2] == b"PK" and filename.lower().endswith(".docx"):
        return "docx"
    if (content_type or "").startswith("text/plain") or filename.lower().endswith(".txt"):
        try:
            data.decode("utf-8")
            return "txt"
        except UnicodeDecodeError:
            return None
    return None


def extract_text(kind: str, data: bytes) -> str:
    """Returns plain text. An empty result means a scanned PDF (image only)."""
    if kind == "pdf":
        reader = PdfReader(io.BytesIO(data))
        text = "\n".join((page.extract_text() or "") for page in reader.pages)
    elif kind == "docx":
        doc = Document(io.BytesIO(data))
        text = "\n".join(p.text for p in doc.paragraphs)
    else:
        text = data.decode("utf-8")
    lines = [ln.strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln).strip()
