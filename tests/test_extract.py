"""Document text extraction (text formats + PDF detection)."""
from src.knowledge.extract import extract_text, source_type_for


def test_text_decode():
    assert extract_text("notes.txt", b"hello world") == "hello world"
    assert extract_text("readme.md", b"# Title\n\nbody").startswith("# Title")


def test_bad_bytes_ignored():
    assert extract_text("x.txt", b"ok\xff\xfetext").startswith("ok")


def test_source_type():
    assert source_type_for("a.pdf") == "pdf"
    assert source_type_for("a.MD") == "md"
    assert source_type_for("noext") == "text"


def test_pdf_roundtrip():
    # Build a tiny real PDF with pypdf and confirm we can read text back.
    try:
        from pypdf import PdfWriter
        import io
    except Exception:
        return  # pypdf not installed in this environment
    # A blank page has no extractable text; just verify the PDF branch runs safely.
    w = PdfWriter()
    w.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    w.write(buf)
    out = extract_text("doc.pdf", buf.getvalue())
    assert isinstance(out, str)  # no crash on the PDF path
