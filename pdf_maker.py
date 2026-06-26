"""
Перетворює markdown ТЗ у PDF.
Простий рендер: заголовки, списки, параграфи.
"""

from io import BytesIO
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.enums import TA_LEFT
import os


# Реєструємо шрифт що підтримує кирилицю (на macOS він є системно)
FONT_REGISTERED = False

def register_font():
    global FONT_REGISTERED
    if FONT_REGISTERED:
        return
    candidates = [
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
        "/Library/Fonts/Arial Unicode.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
    ]
    for path in candidates:
        if os.path.exists(path):
            try:
                pdfmetrics.registerFont(TTFont("Body", path))
                FONT_REGISTERED = True
                return
            except Exception:
                continue
    # fallback — стандартний (без кирилиці, але хоч не впаде)
    FONT_REGISTERED = True


def markdown_to_pdf(markdown_text: str) -> bytes:
    """Конвертує markdown-текст у PDF. Повертає bytes."""
    register_font()

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=2 * cm,
        rightMargin=2 * cm,
        topMargin=2 * cm,
        bottomMargin=2 * cm,
    )

    font_name = "Body"

    styles = {
        "h1": ParagraphStyle(
            "h1", fontName=font_name, fontSize=20, leading=26,
            spaceAfter=12, textColor="#111111"
        ),
        "h2": ParagraphStyle(
            "h2", fontName=font_name, fontSize=14, leading=20,
            spaceBefore=14, spaceAfter=8, textColor="#222222"
        ),
        "h3": ParagraphStyle(
            "h3", fontName=font_name, fontSize=12, leading=16,
            spaceBefore=10, spaceAfter=6, textColor="#333333"
        ),
        "body": ParagraphStyle(
            "body", fontName=font_name, fontSize=10.5, leading=15,
            alignment=TA_LEFT, spaceAfter=4
        ),
        "bullet": ParagraphStyle(
            "bullet", fontName=font_name, fontSize=10.5, leading=15,
            leftIndent=12, bulletIndent=0, spaceAfter=3
        ),
    }

    story = []

    for raw_line in markdown_text.splitlines():
        line = raw_line.rstrip()
        if not line.strip():
            story.append(Spacer(1, 6))
            continue

        if line.startswith("### "):
            story.append(Paragraph(escape(line[4:]), styles["h3"]))
        elif line.startswith("## "):
            story.append(Paragraph(escape(line[3:]), styles["h2"]))
        elif line.startswith("# "):
            story.append(Paragraph(escape(line[2:]), styles["h1"]))
        elif line.lstrip().startswith(("- ", "* ")):
            text = line.lstrip()[2:]
            story.append(Paragraph(f"• {escape(text)}", styles["bullet"]))
        elif line.lstrip().startswith("- [ ] "):
            text = line.lstrip()[6:]
            story.append(Paragraph(f"☐ {escape(text)}", styles["bullet"]))
        else:
            story.append(Paragraph(escape(line), styles["body"]))

    doc.build(story)
    pdf_bytes = buffer.getvalue()
    buffer.close()
    return pdf_bytes


def escape(text: str) -> str:
    """Екранує спецсимволи для ReportLab paragraph."""
    return (
        text.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace("**", "")  # прибираємо markdown жирність
            .replace("*", "")
    )
