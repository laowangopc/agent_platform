from __future__ import annotations

import csv
import io
import zipfile
from pathlib import Path

from bs4 import BeautifulSoup
from docx import Document
from openpyxl import load_workbook
from pypdf import PdfReader

from .common import WorkerError, digest

MAX_BYTES = 20 * 1024 * 1024
MAX_TEXT = 2_000_000


def _zip_guard(payload: bytes) -> None:
    with zipfile.ZipFile(io.BytesIO(payload)) as zf:
        infos = zf.infolist()
        if len(infos) > 10_000 or sum(x.file_size for x in infos) > 100 * 1024 * 1024:
            raise WorkerError("DOCUMENT_EXPANSION_LIMIT", "Office document expanded size exceeds limits")
        if any(x.flag_bits & 1 for x in infos):
            raise WorkerError("DOCUMENT_ENCRYPTED", "Encrypted Office files are unsupported")


def extract(filename: str, payload: bytes) -> dict:
    if len(payload) > MAX_BYTES:
        raise WorkerError("DOCUMENT_TOO_LARGE", "Document must be at most 20 MB", 413)
    ext = Path(filename).suffix.lower()
    warnings: list[str] = []
    meta = {"filename": Path(filename).name, "bytes": len(payload), "sha256": digest(payload), "format": ext.lstrip(".")}
    try:
        if ext == ".pdf":
            pdf = PdfReader(io.BytesIO(payload), strict=True)
            if pdf.is_encrypted:
                raise WorkerError("DOCUMENT_ENCRYPTED", "Password-protected PDF is unsupported")
            if len(pdf.pages) > 1000:
                raise WorkerError("DOCUMENT_PAGE_LIMIT", "PDF exceeds 1000 pages")
            texts = [page.extract_text() or "" for page in pdf.pages]
            text = "\n\n".join(texts)
            meta["pages"] = len(texts)
            if any(not t.strip() for t in texts):
                warnings.append("Some pages have no extractable text; OCR was not run")
        elif ext == ".docx":
            _zip_guard(payload)
            document = Document(io.BytesIO(payload))
            text = "\n".join([p.text for p in document.paragraphs] + ["\t".join(c.text for c in row.cells) for table in document.tables for row in table.rows])
            warnings.append("Headers, footers, comments and tracked changes are not included in this text extraction")
        elif ext in {".html", ".htm"}:
            soup = BeautifulSoup(payload.decode("utf-8-sig"), "html.parser")
            for item in soup(["script", "style", "noscript", "iframe"]):
                item.decompose()
            text = soup.get_text("\n", strip=True)
        elif ext in {".md", ".markdown", ".txt"}:
            text = payload.decode("utf-8-sig")
        elif ext == ".csv":
            rows = csv.reader(io.StringIO(payload.decode("utf-8-sig")))
            out = []
            for index, row in enumerate(rows):
                if index >= 100_000:
                    raise WorkerError("DOCUMENT_ROW_LIMIT", "CSV exceeds 100000 rows")
                out.append("\t".join(row))
            text = "\n".join(out)
            meta["rows"] = len(out)
        elif ext == ".xlsx":
            _zip_guard(payload)
            book = load_workbook(io.BytesIO(payload), read_only=True, data_only=False, keep_links=False)
            blocks, rows_seen = [], 0
            try:
                for sheet in book.worksheets:
                    blocks.append(f"[Sheet: {sheet.title}]")
                    for row in sheet.iter_rows(values_only=True):
                        rows_seen += 1
                        if rows_seen > 100_000:
                            raise WorkerError("DOCUMENT_ROW_LIMIT", "Workbook exceeds 100000 rows")
                        blocks.append("\t".join("" if value is None else str(value) for value in row))
                meta["sheets"] = book.sheetnames
            finally:
                book.close()
            text = "\n".join(blocks)
            warnings.append("Formulas are returned as source expressions; no spreadsheet formulas or macros were executed")
        else:
            raise WorkerError("FORMAT_UNSUPPORTED", "Supported formats: PDF, DOCX, HTML, MD, TXT, CSV, XLSX", 415)
    except WorkerError:
        raise
    except (UnicodeError, ValueError, OSError, KeyError, zipfile.BadZipFile) as exc:
        raise WorkerError("DOCUMENT_INVALID", "Document is invalid, unsupported, or not UTF-8 text") from exc
    if len(text) > MAX_TEXT:
        text = text[:MAX_TEXT]
        warnings.append("Extracted text was truncated at 2000000 characters")
        meta["truncated"] = True
    else:
        meta["truncated"] = False
    meta["characters"] = len(text)
    return {"text": text, "metadata": meta, "warnings": warnings}
