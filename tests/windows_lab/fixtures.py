"""Build tiny local Office documents with no external links or macros."""

import os
from pathlib import Path

from docx import Document
from openpyxl import Workbook
from pptx import Presentation


def create(root):
    marker = "WB-Office-17"
    doc = Document()
    doc.add_paragraph(marker)
    doc.save(root / "winback.docx")
    book = Workbook()
    book.active["A1"] = marker
    book.active["B1"] = 17
    book.save(root / "winback.xlsx")
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[0])
    slide.shapes.title.text = marker
    deck.save(root / "winback.pptx")


if __name__ == "__main__":
    create(Path(os.environ["RUNNER_TEMP"]) / "wb-programs")
