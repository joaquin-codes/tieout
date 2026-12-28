"""Reading reports: PDF text per page, plus a small JSON page cache for offline evals."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

# Some reports are typeset with symbol-encoded fonts: their text layer puts every character in
# the Unicode private use area (U+F020-U+F0FF), so "253,417" extracts as "\uf032\uf035\uf033,...".
# Shifting those back by 0xF000 recovers the real characters. A few ligatures sit at the
# Mac Roman positions (0xDE = fi, 0xDF = fl).
_PUA_LIGATURES = {0xF0DE: "fi", 0xF0DF: "fl"}
_TRANSLATE = {
    **{cp: chr(cp - 0xF000) for cp in range(0xF020, 0xF07F)},
    **{cp: text for cp, text in _PUA_LIGATURES.items()},
    0xFB01: "fi",
    0xFB02: "fl",
    0x00AD: "",  # soft hyphen
    0x00A0: " ",  # no-break space
    0x202F: " ",  # narrow no-break space, used as a thousands separator
}


def clean_text(text: str) -> str:
    """Undo PDF text-layer quirks that would hide figures from both the model and the checks."""
    return text.replace("\r\n", "\n").replace("\r", "\n").translate(_TRANSLATE)


@dataclass
class Page:
    number: int  # 1-based physical page number, the one a PDF viewer jumps to
    text: str


@dataclass
class Document:
    name: str
    sha256: str
    total_pages: int
    pages: list[Page] = field(default_factory=list)
    path: str | None = None

    def page(self, number: int) -> Page | None:
        for p in self.pages:
            if p.number == number:
                return p
        return None

    @property
    def text(self) -> str:
        return "\n".join(p.text for p in self.pages)


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_pdf(path: str | Path) -> Document:
    import pypdfium2 as pdfium  # imported lazily so offline evals don't need it

    path = Path(path)
    pdf = pdfium.PdfDocument(str(path))
    pages: list[Page] = []
    try:
        for index in range(len(pdf)):
            page = pdf[index]
            textpage = page.get_textpage()
            try:
                text = textpage.get_text_range() or ""
            finally:
                textpage.close()
                page.close()
            pages.append(Page(number=index + 1, text=clean_text(text)))
    finally:
        pdf.close()
    return Document(name=path.name, sha256=sha256_file(path), total_pages=len(pages), pages=pages, path=str(path))


def save_page_cache(doc: Document, numbers: Iterable[int], path: str | Path) -> None:
    """Keep only the pages the pipeline used, so evals can be replayed without the PDF."""
    keep = sorted(set(numbers))
    data = {
        "name": doc.name,
        "sha256": doc.sha256,
        "total_pages": doc.total_pages,
        "pages": [{"number": p.number, "text": p.text} for p in doc.pages if p.number in keep],
    }
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def load_page_cache(path: str | Path) -> Document:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return Document(
        name=data["name"],
        sha256=data["sha256"],
        total_pages=data["total_pages"],
        pages=[Page(**p) for p in data["pages"]],
        path=None,
    )
