"""Render tailored CVs to Markdown, HTML and PDF.

The PDF renderer is a small, dependency-light Markdown subset renderer built on
reportlab.  It handles headings, bullets, bold/italic, links and horizontal
rules -- enough for a clean, ATS-friendly one-page CV.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import markdown as markdown_lib
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    HRFlowable,
    ListFlowable,
    ListItem,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
)

from .config import Settings
from .models import Job, slugify

_HTML_TEMPLATE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
  :root {{ color-scheme: light; }}
  body {{ font-family: -apple-system, Segoe UI, Roboto, Helvetica, Arial, sans-serif;
         max-width: 820px; margin: 40px auto; padding: 0 24px; color: #1a1a1a;
         line-height: 1.55; font-size: 15px; }}
  h1 {{ font-size: 30px; margin: 0 0 4px; letter-spacing: -0.02em; }}
  h2 {{ font-size: 15px; text-transform: uppercase; letter-spacing: 0.08em;
        color: #6b6b6b; border-bottom: 1px solid #e5e5e5; padding-bottom: 4px;
        margin-top: 26px; }}
  h3 {{ font-size: 15px; margin: 16px 0 2px; }}
  p {{ margin: 6px 0; }}
  ul {{ margin: 6px 0; padding-left: 20px; }}
  li {{ margin: 3px 0; }}
  a {{ color: #0b63ce; text-decoration: none; }}
  strong {{ font-weight: 650; }}
</style></head>
<body>
{body}
</body></html>
"""


def render_markdown_to_html(md_text: str, title: str = "CV") -> str:
    body = markdown_lib.markdown(md_text, extensions=["extra", "sane_lists"])
    return _HTML_TEMPLATE.format(title=title, body=body)


def _inline(text: str) -> str:
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    text = re.sub(r"\[(.+?)\]\((.+?)\)", r"\1 (\2)", text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)", r"<i>\1</i>", text)
    return text


def _styles() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    name = ParagraphStyle("cv_name", parent=base["Title"], fontName="Helvetica-Bold",
                          fontSize=20, leading=24, alignment=TA_LEFT, spaceAfter=2)
    h2 = ParagraphStyle("cv_h2", parent=base["Heading2"], fontName="Helvetica-Bold",
                        fontSize=10.5, leading=13, textColor=colors.HexColor("#555555"),
                        spaceBefore=10, spaceAfter=4)
    h3 = ParagraphStyle("cv_h3", parent=base["Heading3"], fontName="Helvetica-Bold",
                        fontSize=10, leading=13, spaceBefore=6, spaceAfter=1)
    body = ParagraphStyle("cv_body", parent=base["BodyText"], fontName="Helvetica",
                          fontSize=9.5, leading=13, spaceAfter=3)
    bullet = ParagraphStyle("cv_bullet", parent=body, leftIndent=12, bulletIndent=2,
                            spaceAfter=1.5)
    return {"name": name, "h2": h2, "h3": h3, "body": body, "bullet": bullet}


def render_markdown_to_pdf(md_text: str, out_path: str | Path, title: str = "CV") -> Path:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    styles = _styles()
    doc = SimpleDocTemplate(
        str(out_path),
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=15 * mm,
        bottomMargin=15 * mm,
        title=title,
        author=title,
    )
    flow: list = []
    bullets: list[str] = []

    def flush_bullets() -> None:
        nonlocal bullets
        if not bullets:
            return
        items = [ListItem(Paragraph(_inline(b), styles["bullet"]), leftIndent=12) for b in bullets]
        flow.append(ListFlowable(items, bulletType="bullet", start="•", leftIndent=12,
                                 bulletFontSize=8, spaceAfter=3))
        bullets = []

    for raw in md_text.splitlines():
        line = raw.rstrip()
        if not line.strip():
            flush_bullets()
            flow.append(Spacer(1, 3))
            continue
        if line.startswith("# "):
            flush_bullets()
            flow.append(Paragraph(_inline(line[2:].strip()), styles["name"]))
        elif line.startswith("## "):
            flush_bullets()
            flow.append(Paragraph(_inline(line[3:].strip()), styles["h2"]))
        elif line.startswith("### "):
            flush_bullets()
            flow.append(Paragraph(_inline(line[4:].strip()), styles["h3"]))
        elif line.strip() in {"---", "***", "___"}:
            flush_bullets()
            flow.append(HRFlowable(width="100%", thickness=0.6, color=colors.HexColor("#dddddd"),
                                   spaceBefore=4, spaceAfter=4))
        elif re.match(r"^\s*[-*]\s+", line):
            bullets.append(re.sub(r"^\s*[-*]\s+", "", line))
        else:
            flush_bullets()
            flow.append(Paragraph(_inline(line.strip()), styles["body"]))
    flush_bullets()
    doc.build(flow)
    return out_path


@dataclass
class CVBundle:
    markdown: str
    md_path: Path
    html_path: Path
    pdf_path: Path

    def as_dict(self) -> dict[str, str]:
        return {
            "markdown": self.markdown,
            "md_path": str(self.md_path),
            "html_path": str(self.html_path),
            "pdf_path": str(self.pdf_path),
        }


def save_cv_bundle(settings: Settings, job: Job, markdown_text: str) -> CVBundle:
    """Write .md, .html and .pdf versions of a tailored CV under data/generated."""
    settings.ensure_dirs()
    base = f"{slugify(job.company)}-{slugify(job.title)}-{job.id[-6:]}"
    md_path = settings.generated_dir / f"{base}.md"
    html_path = settings.generated_dir / f"{base}.html"
    pdf_path = settings.generated_dir / f"{base}.pdf"

    md_path.write_text(markdown_text)
    html_path.write_text(render_markdown_to_html(markdown_text, title=f"CV - {job.title}"))
    render_markdown_to_pdf(markdown_text, pdf_path, title=f"CV - {job.title}")
    return CVBundle(markdown=markdown_text, md_path=md_path, html_path=html_path, pdf_path=pdf_path)
