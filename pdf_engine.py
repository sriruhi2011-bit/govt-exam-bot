# pdf_engine.py
"""
High-Fidelity PDF Study Material Engine.
Renders Jinja2 HTML/CSS templates into pixel-perfect 2-column A4 study material PDFs
with full Indic (Kannada) typography, custom callouts, traps, and exam styling.
"""

import os
import sys
import jinja2
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, Optional

from config.logger import setup_logger

logger = setup_logger("pdf_engine")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TEMPLATES_DIR = os.path.join(BASE_DIR, "templates")
OUTPUT_DIR = os.path.join(BASE_DIR, "data", "pdfs")


class PDFEngine:
    def __init__(self):
        os.makedirs(OUTPUT_DIR, exist_ok=True)
        self.jinja_env = jinja2.Environment(
            loader=jinja2.FileSystemLoader(TEMPLATES_DIR),
            autoescape=jinja2.select_autoescape(["html", "xml"])
        )

    def render_html(self, template_name: str, context: Dict[str, Any]) -> str:
        """Render a Jinja2 template with the given context."""
        template = self.jinja_env.get_template(template_name)
        return template.render(**context)

    def generate_pdf_from_html(self, html_content: str, output_path: str) -> str:
        """
        Converts HTML string to a vector PDF using Playwright Chromium with full
        Google Fonts and HarfBuzz Kannada ligature shaping.
        """
        from playwright.sync_api import sync_playwright

        temp_html_path = os.path.join(OUTPUT_DIR, f"_temp_{os.getpid()}.html")
        try:
            with open(temp_html_path, "w", encoding="utf-8") as f:
                f.write(html_content)

            abs_html_uri = f"file:///{os.path.abspath(temp_html_path).replace(os.sep, '/')}"

            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                page = browser.new_page()

                # Navigate and wait for external fonts (Lora, Noto Sans Kannada) to finish loading
                page.goto(abs_html_uri, wait_until="networkidle")
                page.wait_for_timeout(500)  # Brief buffer for font rendering

                page.pdf(
                    path=output_path,
                    format="A4",
                    print_background=True,
                    prefer_css_page_size=True,
                    margin={"top": "0mm", "bottom": "0mm", "left": "0mm", "right": "0mm"}
                )
                browser.close()

            self._add_footer_cta_buttons(output_path)
            logger.info(f"Successfully generated PDF: {output_path}")
            return output_path

        except Exception as e:
            logger.error(f"Error generating PDF: {e}")
            raise e
        finally:
            if os.path.exists(temp_html_path):
                try:
                    os.remove(temp_html_path)
                except Exception:
                    pass

    def _draw_telegram_icon(self, page, x: float, yc: float) -> None:
        """Draw a crisp white vector Telegram paper-plane icon centered vertically at yc."""
        s = page.new_shape()
        # Outer paper-plane triangle pointing top-right
        p_tip = (x + 9.0, yc - 4.0)
        p_left = (x, yc - 0.4)
        p_bot = (x + 6.2, yc + 4.0)
        p_mid = (x + 3.4, yc + 1.0)
        s.draw_polyline([p_left, p_tip, p_bot, p_mid, p_left])
        s.finish(color=(1, 1, 1), fill=(1, 1, 1), width=0.5, closePath=True)
        # Inner fold accent line
        s.draw_line(p_mid, p_tip)
        s.finish(color=(31 / 255, 42 / 255, 86 / 255), width=0.7)
        s.commit(overlay=True)

    def _draw_android_icon(self, page, x: float, yc: float, bg_fill: tuple) -> None:
        """Draw a crisp white vector Android icon centered vertically at yc."""
        import pymupdf
        s = page.new_shape()
        # Antennae
        s.draw_line((x + 2.2, yc - 2.6), (x + 1.2, yc - 4.4))
        s.draw_line((x + 6.8, yc - 2.6), (x + 7.8, yc - 4.4))
        s.finish(color=(1, 1, 1), width=0.85, lineCap=1)
        # Head dome (rounded top)
        s.draw_oval(pymupdf.Rect(x + 1.0, yc - 3.2, x + 8.0, yc + 1.8))
        s.finish(color=(1, 1, 1), fill=(1, 1, 1), width=0.4)
        # Body rectangle
        s.draw_rect(pymupdf.Rect(x + 1.0, yc - 0.3, x + 8.0, yc + 3.8))
        s.finish(color=(1, 1, 1), fill=(1, 1, 1), width=0.4)
        # Arms
        s.draw_rect(pymupdf.Rect(x - 0.4, yc - 0.2, x + 0.5, yc + 2.8))
        s.draw_rect(pymupdf.Rect(x + 8.5, yc - 0.2, x + 9.4, yc + 2.8))
        s.finish(color=(1, 1, 1), fill=(1, 1, 1), width=0.4)
        # Legs
        s.draw_rect(pymupdf.Rect(x + 2.3, yc + 3.8, x + 3.5, yc + 5.1))
        s.draw_rect(pymupdf.Rect(x + 5.5, yc + 3.8, x + 6.7, yc + 5.1))
        s.finish(color=(1, 1, 1), fill=(1, 1, 1), width=0.4)
        # Seam line between head and body + eyes
        s.draw_line((x + 1.0, yc - 0.5), (x + 8.0, yc - 0.5))
        s.finish(color=bg_fill, width=0.7)
        s.draw_circle((x + 3.0, yc - 1.6), 0.55)
        s.draw_circle((x + 6.0, yc - 1.6), 0.55)
        s.finish(color=bg_fill, fill=bg_fill, width=0.2)
        s.commit(overlay=True)

    def _add_footer_cta_buttons(self, pdf_path: str) -> None:
        """Overlay clickable Telegram & App Download pill buttons in the bottom footer of every PDF page."""
        import pymupdf
        tmp_path = f"{pdf_path}.tmp.pdf"
        try:
            doc = pymupdf.open(pdf_path)
            buttons = [
                {
                    "kind": "telegram",
                    "label": "Join @Kansiri_exam_prep",
                    "uri": "https://t.me/Kansiri_exam_prep",
                    "width": 138,
                    "fill": (31 / 255, 42 / 255, 86 / 255),  # #1F2A56 Navy
                },
                {
                    "kind": "android",
                    "label": "Download App",
                    "uri": "https://kansiri.in/downloads/KANSIRI.apk",
                    "width": 98,
                    "fill": (15 / 255, 139 / 255, 141 / 255),  # #0F8B8D Teal
                },
            ]
            for page in doc:
                h = page.rect.height
                y0, y1 = h - 27, h - 10
                yc = (y0 + y1) / 2.0
                x_cursor = 51.0  # Align with 18mm left margin
                # Clear any template @bottom-left text in this footer zone
                page.draw_rect(
                    pymupdf.Rect(x_cursor - 2, y0 - 2, x_cursor + 255, y1 + 2),
                    color=None,
                    fill=(1, 1, 1),
                    overlay=True,
                )
                for btn in buttons:
                    rect = pymupdf.Rect(x_cursor, y0, x_cursor + btn["width"], y1)
                    page.draw_rect(
                        rect,
                        color=btn["fill"],
                        fill=btn["fill"],
                        radius=0.45,
                        overlay=True,
                    )
                    if btn["kind"] == "telegram":
                        self._draw_telegram_icon(page, rect.x0 + 9.5, yc)
                    else:
                        self._draw_android_icon(page, rect.x0 + 9.5, yc, btn["fill"])
                    page.insert_textbox(
                        pymupdf.Rect(rect.x0 + 21.0, rect.y0 + 3.2, rect.x1 - 5.0, rect.y1),
                        btn["label"],
                        fontsize=7.3,
                        fontname="helv",
                        color=(1, 1, 1),
                        align=pymupdf.TEXT_ALIGN_CENTER,
                        overlay=True,
                    )
                    page.insert_link({
                        "kind": pymupdf.LINK_URI,
                        "from": rect,
                        "uri": btn["uri"],
                    })
                    x_cursor += btn["width"] + 7.0
            doc.save(tmp_path, garbage=4, deflate=True)
            doc.close()
            os.replace(tmp_path, pdf_path)
        except Exception as e:
            logger.warning(f"Could not add footer CTA buttons to {pdf_path}: {e}")
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except Exception:
                    pass

    def generate_english_pdf(self, context: Dict[str, Any], filename: Optional[str] = None) -> str:
        """Generates English 'The Civils Vault' style Prelims + Mains + MCQ PDF"""
        ist_offset = timezone(timedelta(hours=5, minutes=30))
        today_str = datetime.now(ist_offset).strftime("%Y-%m-%d")

        if not filename:
            filename = f"CivilsVault_Analysis_{today_str}.pdf"
        output_path = os.path.join(OUTPUT_DIR, filename)

        html = self.render_html("civils_vault_en.html", context)
        return self.generate_pdf_from_html(html, output_path)

    def generate_kannada_pdf(self, context: Dict[str, Any], filename: Optional[str] = None) -> str:
        """Generates Kannada 'KPSCinsights' style Prajavani/Deccan Herald PDF"""
        ist_offset = timezone(timedelta(hours=5, minutes=30))
        today_str = datetime.now(ist_offset).strftime("%Y-%m-%d")

        if not filename:
            filename = f"KPSCinsights_Prajavani_{today_str}.pdf"
        output_path = os.path.join(OUTPUT_DIR, filename)

        html = self.render_html("kpsc_insights_kn.html", context)
        return self.generate_pdf_from_html(html, output_path)
