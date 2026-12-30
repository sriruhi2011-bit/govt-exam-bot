# epaper_fetcher.py
"""
Daily ePaper PDF Fetcher & Extractor for dailyepaper.in.
Downloads today's ePaper PDFs (Prajavani / The Hindu Analysis) from Google Drive
links on dailyepaper.in, extracts clean text using PyMuPDF, and selects
high-yield civil services articles/editorials.
"""

import os
import re
import time
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Any, Optional, Tuple
import requests
from bs4 import BeautifulSoup

from config.settings import DATA_DIR
from config.logger import setup_logger
from ai_engine import get_ai_engine
from browser_agent import fetch_html_with_chromium

logger = setup_logger("epaper_fetcher")

EPAPER_DIR = os.path.join(DATA_DIR, "epapers")
os.makedirs(EPAPER_DIR, exist_ok=True)

EPAPER_PAGE_URLS = {
    "prajavani": "https://dailyepaper.in/prajavani-epaper-free-download-2026/",
    "the_hindu_analysis": "https://dailyepaper.in/the-hindu-analysis-free-download-in-pdf-2026/",
}

KANNADA_EPAPER_LIST_URL = "https://dailyepaper.in/kannad-newspapers/"

DEFAULT_KANNADA_EPAPERS = {
    "Kannada Prabha": "https://dailyepaper.in/kannada-prabha-epaper-free-download-2026/",
    "Prajavani": "https://dailyepaper.in/prajavani-epaper-free-download-2026/",
    "Udayavani": "https://dailyepaper.in/udayavani-epaper-free-download-2026/",
    "Vijay Karnataka": "https://dailyepaper.in/vijay-karnataka-epaper-free-download-2026/",
    "Suddi Moola": "https://dailyepaper.in/suddi-moola-epaper-free-download-2026/",
    "Vartha Bharati": "https://dailyepaper.in/vartha-bharati-epaper-free-download-2026/",
    "Vishwavani": "https://dailyepaper.in/vishwavani-epaper-free-download-2026/",
}


class EPaperFetcher:
    def __init__(self):
        self.ist_offset = timezone(timedelta(hours=5, minutes=30))
        self.headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
            )
        }

    def get_ist_now(self) -> datetime:
        return datetime.now(self.ist_offset)

    def _get_page_html(self, url: str) -> str:
        """Fetch page HTML via requests, falling back to local Chromium if needed."""
        try:
            r = requests.get(url, headers=self.headers, timeout=15)
            if r.status_code == 200 and len(r.text) > 500:
                return r.text
        except Exception as e:
            logger.warning(f"HTTP fetch failed for {url}: {e}")
        return fetch_html_with_chromium(url, wait_ms=2500, timeout_ms=25000)

    def _date_patterns_for_ist(self, dt: datetime) -> List[str]:
        """Generate date string variants as formatted on dailyepaper.in (e.g. '07 Dec 2026')."""
        day_padded = dt.strftime("%d")
        day_unpadded = str(dt.day)
        mon_abbr = dt.strftime("%b")
        mon_full = dt.strftime("%B")
        year = dt.strftime("%Y")
        return [
            f"{day_padded} {mon_abbr} {year}".lower(),
            f"{day_unpadded} {mon_abbr} {year}".lower(),
            f"{day_padded} {mon_full} {year}".lower(),
            f"{day_unpadded} {mon_full} {year}".lower(),
            dt.strftime("%d-%m-%Y").lower(),
            dt.strftime("%d/%m/%Y").lower(),
        ]

    def find_drive_link_for_today(self, source_key: str, custom_url: str = None) -> Tuple[Optional[str], Optional[str]]:
        """
        Inspect dailyepaper.in page for source_key (or custom_url) and return
        (drive_file_id, matched_label) if today's (IST) PDF link is published.
        """
        page_url = custom_url or EPAPER_PAGE_URLS.get(source_key)
        if not page_url:
            return None, None

        html = self._get_page_html(page_url)
        if not html:
            return None, None

        soup = BeautifulSoup(html, "html.parser")
        today_dt = self.get_ist_now()
        date_variants = self._date_patterns_for_ist(today_dt)

        for a in soup.find_all("a", href=True):
            href = a["href"]
            if "drive.google.com" not in href:
                continue

            parent = a.find_parent(["tr", "p", "div", "li"])
            row_text = (parent.get_text(" ", strip=True) if parent else a.get_text(" ", strip=True)).lower()

            if any(dv in row_text for dv in date_variants):
                m = re.search(r"/file/d/([a-zA-Z0-9_-]+)", href)
                if not m:
                    m = re.search(r"[?&]id=([a-zA-Z0-9_-]+)", href)
                if m:
                    return m.group(1), row_text[:60]

        return None, None

    def download_drive_pdf(self, file_id: str, output_path: str) -> bool:
        """Download a Google Drive file by ID and verify it is a valid %PDF."""
        session = requests.Session()
        session.headers.update(self.headers)
        base_url = f"https://drive.google.com/uc?export=download&id={file_id}"

        try:
            r = session.get(base_url, stream=True, timeout=60, allow_redirects=True)
            content_type = r.headers.get("Content-Type", "").lower()

            # Handle Google Drive virus-scan confirmation page for larger files
            if "text/html" in content_type:
                html = r.text
                soup = BeautifulSoup(html, "html.parser")
                form = soup.find("form", id="download-form")
                if form and form.get("action"):
                    params = {
                        inp.get("name"): inp.get("value", "")
                        for inp in form.find_all("input")
                        if inp.get("name")
                    }
                    r = session.get(form["action"], params=params, stream=True, timeout=90, allow_redirects=True)

            first_chunk = None
            with open(output_path, "wb") as f:
                for chunk in r.iter_content(chunk_size=65536):
                    if not chunk:
                        continue
                    if first_chunk is None:
                        first_chunk = chunk
                        if not first_chunk.startswith(b"%PDF"):
                            logger.warning(f"Google Drive download {file_id} is not a valid PDF.")
                            return False
                    f.write(chunk)

            if first_chunk and os.path.exists(output_path) and os.path.getsize(output_path) > 10000:
                logger.info(f"Downloaded ePaper PDF: {output_path} ({os.path.getsize(output_path)} bytes)")
                return True
        except Exception as e:
            logger.warning(f"Failed downloading Drive file {file_id}: {e}")

        if os.path.exists(output_path):
            try:
                os.remove(output_path)
            except Exception:
                pass
        return False

    def _clean_pdf_text(self, text: str) -> str:
        """Remove control characters and normalize whitespace in extracted PDF text."""
        text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()

    def extract_articles_from_pdf(
        self, pdf_path: str, source_name: str, max_articles: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        """
        Extract all exam-relevant articles from a downloaded ePaper PDF using PyMuPDF
        and AI curation (with clean block-based fallback if AI is unavailable).
        """
        import pymupdf

        try:
            doc = pymupdf.open(pdf_path)
        except Exception as e:
            logger.warning(f"Could not open ePaper PDF {pdf_path}: {e}")
            return []

        page_texts: List[str] = []
        raw_blocks: List[Tuple[int, str]] = []
        for idx in range(len(doc)):
            raw = doc[idx].get_text() or ""
            cleaned = self._clean_pdf_text(raw)
            if len(cleaned) > 150:
                page_texts.append(f"[PAGE {idx + 1}]\n{cleaned[:4000]}")
                for b in doc[idx].get_text("blocks"):
                    if len(b) >= 5 and isinstance(b[4], str):
                        b_clean = self._clean_pdf_text(b[4])
                        if len(b_clean) > 220:
                            raw_blocks.append((idx + 1, b_clean))

        doc.close()

        if not page_texts:
            logger.warning(f"No selectable text found in ePaper PDF {pdf_path} (likely image-only scan).")
            return []

        ai = get_ai_engine()
        base_page_url = EPAPER_PAGE_URLS.get(source_key_from_name(source_name), "")
        ai_articles: List[Dict[str, Any]] = []

        # Process all pages in batches of 5 pages so no exam-relevant story is missed
        batch_size = 5
        for start in range(0, len(page_texts), batch_size):
            batch_text = "\n\n".join(page_texts[start:start + batch_size])[:18000]
            prompt = f"""You are a senior UPSC & KPSC (KAS) civil services educator.
Below is raw text extracted from pages {start + 1}-{min(start + batch_size, len(page_texts))} of today's {source_name} ePaper PDF (ignore any minor font/glyph artifacts, advertisements, or sports).
Extract ALL exam-relevant news and editorial stories (Polity, Governance, Economy, Science, Environment, International Relations, Karnataka State Affairs).

Respond ONLY with a valid JSON array of objects:
[
  {{
    "title": "Clean, accurate headline in English (or Kannada if Prajavani)",
    "summary": "3-4 clear sentences summarizing the full story, key facts, numbers, and policy context."
  }}
]

EPAPER TEXT:
{batch_text}"""

            response = ai.query_cached(prompt, temperature=0.2, max_tokens=2400)
            if response:
                try:
                    parsed = ai.extract_json(response)
                    if isinstance(parsed, list):
                        for item in parsed:
                            title = str(item.get("title", "")).strip()
                            summary = str(item.get("summary", "")).strip()
                            if title and summary:
                                idx_num = len(ai_articles) + 1
                                ai_articles.append({
                                    "title": title,
                                    "link": f"{base_page_url}#item-{idx_num}",
                                    "summary": summary,
                                    "source": f"{source_name} (dailyepaper.in PDF)",
                                    "published_ts": time.time(),
                                    "score": 10,
                                })
                except Exception as e:
                    logger.warning(f"AI parsing failed for ePaper {source_name} batch {start}: {e}")
            else:
                # AI unavailable/exhausted; break out to layout-block fallback
                break

        if ai_articles:
            logger.info(f"AI extracted {len(ai_articles)} exam articles from {source_name} ePaper PDF.")
            return ai_articles[:max_articles] if max_articles else ai_articles

        # Fallback: extract all substantial layout blocks directly from the PDF pages
        fallback_articles: List[Dict[str, Any]] = []
        for b_idx, (page_num, block_txt) in enumerate(raw_blocks):
            lines = [ln.strip() for ln in block_txt.splitlines() if len(ln.strip()) > 6]
            if not lines:
                continue
            title = lines[0][:90]
            if len(title) < 15:
                continue
            summary = " ".join(lines[1:])[:500] or block_txt[:500]
            fallback_articles.append({
                "title": title,
                "link": f"{base_page_url}#p{page_num}-{b_idx+1}",
                "summary": summary,
                "source": f"{source_name} (dailyepaper.in PDF)",
                "published_ts": time.time(),
                "score": 5,
            })
            if max_articles and len(fallback_articles) >= max_articles:
                break

        return fallback_articles

    def fetch_today_articles(self, source_key: str, max_articles: Optional[int] = None) -> List[Dict[str, Any]]:
        """
        Download today's ePaper PDF from dailyepaper.in (if available) and return
        extracted exam-relevant articles. Returns [] if today's PDF is not yet posted.
        """
        file_id, label = self.find_drive_link_for_today(source_key)
        if not file_id:
            logger.info(f"Today's {source_key} ePaper is not yet listed on dailyepaper.in.")
            return []

        today_str = self.get_ist_now().strftime("%Y-%m-%d")
        pdf_path = os.path.join(EPAPER_DIR, f"{source_key}_{today_str}.pdf")

        if not os.path.exists(pdf_path) or os.path.getsize(pdf_path) < 10000:
            ok = self.download_drive_pdf(file_id, pdf_path)
            if not ok:
                return []

        source_label = "Prajavani" if source_key == "prajavani" else "The Hindu Analysis"
        return self.extract_articles_from_pdf(pdf_path, source_label, max_articles=max_articles)

    def discover_kannada_epaper_pages(self) -> Dict[str, str]:
        """Discover all Kannada ePaper pages listed on dailyepaper.in/kannad-newspapers/."""
        discovered: Dict[str, str] = {}
        try:
            html = self._get_page_html(KANNADA_EPAPER_LIST_URL)
            if html:
                soup = BeautifulSoup(html, "html.parser")
                for a in soup.find_all("a", href=True):
                    href = a["href"].strip()
                    txt = a.get_text(" ", strip=True).lower()
                    if not href.startswith("https://dailyepaper.in/"):
                        continue
                    slug = href.rstrip("/").split("/")[-1].lower()
                    if "download" in txt and ("epaper" in slug or "newspaper" in slug):
                        if any(skip in href for skip in ["/english-", "/hindi-", "/tamil-", "/telugu-", "/marathi-", "/punjabi-", "/odia-", "/malyalam-", "/bengali-", "/gujrati-", "/assam-", "/urdu-", "/kannad-"]):
                            continue
                        name_part = slug.split("-epaper")[0].replace("-", " ").title()
                        if name_part and href not in discovered.values():
                            discovered[name_part] = href
        except Exception as e:
            logger.warning(f"Failed discovering Kannada ePapers list: {e}")

        if not discovered:
            return dict(DEFAULT_KANNADA_EPAPERS)
        return discovered

    def download_all_kannada_epapers(self) -> List[Dict[str, str]]:
        """
        Download today's (IST) PDFs for all available Kannada newspapers + The Hindu on dailyepaper.in.
        Returns a list of dicts: [{'name': ..., 'pdf_path': ...}, ...].
        """
        pages = self.discover_kannada_epaper_pages()
        if "The Hindu" not in pages:
            pages["The Hindu"] = EPAPER_PAGE_URLS["the_hindu_analysis"]
        today_str = self.get_ist_now().strftime("%Y-%m-%d")
        downloaded: List[Dict[str, str]] = []

        for paper_name, page_url in pages.items():
            try:
                file_id, _ = self.find_drive_link_for_today(paper_name, custom_url=page_url)
                if not file_id:
                    logger.info(f"Today's {paper_name} ePaper not yet posted on dailyepaper.in.")
                    continue

                safe_name = re.sub(r"[^a-zA-Z0-9]+", "_", paper_name).strip("_")
                pdf_path = os.path.join(EPAPER_DIR, f"{safe_name}_{today_str}.pdf")

                if os.path.exists(pdf_path) and os.path.getsize(pdf_path) > 10000:
                    downloaded.append({"name": paper_name, "pdf_path": pdf_path})
                    continue

                if self.download_drive_pdf(file_id, pdf_path):
                    downloaded.append({"name": paper_name, "pdf_path": pdf_path})
            except Exception as e:
                logger.warning(f"Error downloading {paper_name} ePaper: {e}")

        return downloaded


def source_key_from_name(name: str) -> str:
    return "prajavani" if "prajavani" in name.lower() else "the_hindu_analysis"
