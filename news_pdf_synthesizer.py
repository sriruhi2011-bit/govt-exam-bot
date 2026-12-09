# news_pdf_synthesizer.py
"""
Daily 24-Hour News Scraper & Exam Material Synthesizer.
Scrapes live news published in the last 24 hours from:
- The Hindu (National, Economy, International, Sci-Tech, Environment, Karnataka)
- Prajavani (Live Feed, Karnataka Governance, National Affairs)
- Deccan Herald & Indian Express (Bangalore / Karnataka)

Synthesizes rich UPSC / KPSC civil services study material:
- In Focus (Current context from the last 24h)
- Core Static Depth & Constitutional Mandate (Articles, Acts, Judicial rulings)
- Analytical Concept Linkage & Traps
- Bilingual English & Kannada matching
- High-yield Practice MCQs with detailed explanations
- State Perspective & Daily One-Liners (for Prajavani)
"""

import os
import sys
import json
import time
import re
import hashlib
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Any, Tuple, Optional
import feedparser
import requests
from bs4 import BeautifulSoup

from config.settings import DATA_DIR, RSS_FEEDS
from config.logger import setup_logger
from ai_engine import get_ai_engine

logger = setup_logger("pdf_synthesizer")
STATE_FILE = os.path.join(DATA_DIR, "pdf_scraper_state.json")
SCRAPED_CACHE_DIR = os.path.join(DATA_DIR, "daily_scraped")
os.makedirs(SCRAPED_CACHE_DIR, exist_ok=True)

# Sources for The Hindu (Single Newspaper)
HINDU_FEED_URLS = [
    ("The Hindu - National", "https://www.thehindu.com/news/national/feeder/default.rss"),
    ("The Hindu - Economy", "https://www.thehindu.com/business/Economy/feeder/default.rss"),
    ("The Hindu - International", "https://www.thehindu.com/news/international/feeder/default.rss"),
    ("The Hindu - Sci-Tech", "https://www.thehindu.com/sci-tech/science/feeder/default.rss"),
    ("The Hindu - Environment", "https://www.thehindu.com/sci-tech/energy-and-environment/feeder/default.rss"),
]

HINDU_EDITORIAL_URL = "https://www.thehindu.com/opinion/editorial/feeder/default.rss"

# Sources for Karnataka & National KPSC Digest (Prajavani Live Feed + Karnataka Governance RSS)
PRAJAVANI_FEED_URLS = [
    ("Prajavani Live Feed", "https://www.prajavani.net/feed"),
    ("The Hindu - Karnataka", "https://www.thehindu.com/news/national/karnataka/feeder/default.rss"),
]

# Noise filter words (Sports, Entertainment, Petty Crime, Astrology, Low-value trivia/defamation risk)
NOISE_WORDS = [
    # Sports
    "cricket", "ipl", "t20", "odi", "bcci", "world cup", "vs", "match", "wicket", "wickets",
    "stadium", "football", "tennis", "badminton", "hockey", "olympic", "run-chase", "scorecard",
    "brief score", "overs", "innings", "half-century", "century", "bowled", "batting",
    "ಕ್ರಿಕೆಟ್", "ಟೆಸ್ಟ್", "ಪಂದ್ಯ", "ವಿಕೆಟ್", "ಐಪಿಎಲ್", "ವಿಶ್ವಕಪ್", "ಕ್ರೀಡೆ", "ಗೋಲು",
    "ಓವರ್", "ರನ್", "ಬೌಲಿಂಗ್", "ಬ್ಯಾಟಿಂಗ್", "ಟೂರ್ನಿ", "ಲೀಗ್", "ಫುಟ್‌ಬಾಲ್", "ಫುಟ್ ಬಾಲ್",
    "ಕ್ರೀಡಾಂಗಣ", "ಪಂದ್ಯಾವಳಿ", "ಸ್ಕೋರ್", "ಅರ್ಧಶತಕ", "ಶತಕ", "ಸೆಮಿಫೈನಲ್", "ಫೈನಲ್",
    # Entertainment / Cinema / Concerts / Viral Stunts / Trivia
    "bollywood", "sandalwood", "cinema", "film", "movie", "celebrity", "box office", "actor",
    "actress", "trailer", "teaser", "song", "hero", "heroine", "ott", "web series", "box-office",
    "concert", "concerts", "dj", "music festival", "traffic advisory", "goes viral", "viral video",
    "stunt", "parachute stunt", "daily quiz", "undisclosed relationship", "fires americas ceo",
    "nvidia ceo", "affair", "college prize", "annual day", "graffiti", "parakeet", "postal cover",
    "between budget and basket", "tiger-dosa", "dosa", "real estate summit",
    "ಸಿನಿಮಾ", "ಚಿತ್ರ", "ನಟ", "ನಟಿ", "ಚಿತ್ರರಂಗ", "ಹಾಡು", "ಟ್ರೇಲರ್", "ಸೀರಿಯಲ್", "ಕಿರುತೆರೆ",
    # Astrology / Lifestyle / Trivia / Routine Visits
    "horoscope", "astrology", "recipe", "fashion", "wedding", "dating", "love affair",
    "pay obeisance", "temple visit", "embarks upon", "family tradition", "trade licence", "trade licences",
    "ದಿನಭವಿಷ್ಯ", "ಜ್ಯೋತಿಷ್ಯ", "ರಾಶಿಫಲ", "ಪಾಕವಿಧಾನ", "ವಿವಾಹ", "ಮದುವೆ",
    # Petty Crime & Local Accidents
    "murder", "killed in road accident", "subway killing", "stabbed", "theft", "arrested for snatching",
    "body found", "suicide", "drowned", "ganja", "drug peddler", "robbery", "chain snatching", "fatal accident",
    "ಕೊಲೆ", "ಅಪಘಾತ", "ಆತ್ಮಹತ್ಯೆ", "ಕಳ್ಳತನ", "ದರೋಡೆ", "ಗಾಂಜಾ", "ಡ್ರಗ್ಸ್", "ಶವ ಪತ್ತೆ", "ಲಾರಿ ಡಿಕ್ಕಿ",
    # Political defection / party gossip / rallies
    "ಪಕ್ಷ ತೊರೆದು", "ಸೇರ್ಪಡೆ", "ಬಂಡಾಯ", "ಅಸಮಾಧಾನ", "rahul gandhi rally", "election rally"
]

# Tiered limits: 12 strong Deep-Dive items + up to 12 Prelims Bites
TOP_DEEP_DIVE_LIMIT = 12
PRELIMS_BITES_LIMIT = 12
TOP_INDEX_LIMIT = 10

EXAM_KEYWORDS = [
    # Polity & Law
    "constitution", "parliament", "supreme court", "high court", "governor", "president",
    "ordinance", "bill", "act", "amendment", "cbi", "ed", "lokayukta", "election commission",
    "uapa", "nia", "fundamental rights", "tribunal", "inter-state", "boundary", "panchayat",
    "ಸಂವಿಧಾನ", "ಸುಪ್ರೀಂ ಕೋರ್ಟ್", "ಹೈಕೋರ್ಟ್", "ರಾಜ್ಯಪಾಲ", "ಕಾಯ್ದೆ", "ಮಸೂದೆ", "ಲೋಕಾಯುಕ್ತ",
    "ಚುನಾವಣಾ ಆಯೋಗ", "ನ್ಯಾಯಾಲಯ", "ಪಂಚಾಯತ್", "ಯುಎಪಿಎ",
    # Economy & Schemes
    "rbi", "inflation", "cpi", "gdp", "repo rate", "banking", "budget", "fiscal", "tax", "gst",
    "sebi", "scheme", "yojana", "subsidies", "disinvestment", "trade", "export",
    "ಆರ್ಬಿಐ", "ಹಣದುಬ್ಬರ", "ಬಜೆಟ್", "ಜಿಡಿಪಿ", "ಯೋಜನೆ", "ತೆರಿಗೆ",
    # Science, Environment & Karnataka
    "isro", "space", "satellite", "chandrayaan", "lupex", "environment", "wildlife", "pollution",
    "tiger reserve", "biodiversity", "renewable", "solar", "cauvery", "kaveri", "bengaluru",
    "karnataka", "kpsc", "namma metro", "forest", "climate", "cop",
    "ಇಸ್ರೋ", "ಬಾಹ್ಯಾಕಾಶ", "ಉಪಗ್ರಹ", "ಪರಿಸರ", "ವನ್ಯಜೀವಿ", "ಕಾವೇರಿ", "ಕರ್ನಾಟಕ", "ಬೆಂಗಳೂರು"
]


HISTORY_FILE = os.path.join(DATA_DIR, "published_news_history.json")

ENGLISH_STOPWORDS = {
    "the", "and", "for", "with", "from", "this", "that", "after", "over", "into", "under",
    "about", "will", "have", "been", "were", "they", "their", "more", "than", "first",
    "says", "said", "amid", "take", "seek", "held", "meet", "back", "next", "also", "case"
}

KANNADA_STOPWORDS = {
    "ಮತ್ತು", "ಹಾಗೂ", "ಮೇಲೆ", "ಅಡಿಯಲ್ಲಿ", "ಕುರಿತು", "ಇಂದು", "ಎಂದು", "ಇಲ್ಲಿ", "ಅಲ್ಲಿ",
    "ಬಗ್ಗೆ", "ನಡುವೆ", "ಮುಂದೆ", "ಹಿಂದೆ", "ನಂತರ", "ಮೊದಲು", "ಎರಡು", "ಒಂದು"
}


class NewsDeduplicator:
    """
    Guarantees zero repeated news across multiple days and cross-sources:
    1. Multi-day history tracking (retains 14 days of published news).
    2. URL normalization (strips tracking queries and fragments).
    3. Fuzzy title similarity & Jaccard keyword overlap.
    4. Cross-source intra-day deduplication (prevents The Hindu and Prajavani from repeating the same story).
    """

    def __init__(self, history_file: str = HISTORY_FILE):
        self.history_file = history_file
        self.today_selected: List[Dict[str, Any]] = []
        self.history = self._load_history()

    def _normalize_url(self, url: str) -> str:
        """Strip tracking parameters and trailing slashes (preserve ePaper item/page anchors)"""
        if not url:
            return ""
        base = url.split("?")[0]
        if "#item-" in base or re.search(r"#p\d+-\d+$", base):
            return base.rstrip("/").lower()
        return base.split("#")[0].rstrip("/").lower()

    def _extract_keywords(self, text: str) -> set:
        """Extract significant content tokens of length >= 3, minus stopwords"""
        tokens = set(re.findall(r'[a-zA-Z0-9\u0C80-\u0CFF]{3,}', text.lower()))
        return tokens - ENGLISH_STOPWORDS - KANNADA_STOPWORDS

    def _load_history(self) -> List[Dict[str, Any]]:
        if os.path.exists(self.history_file):
            try:
                with open(self.history_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    return data.get("published", [])
            except Exception as e:
                logger.warning(f"Error loading publication history: {e}")
        return []

    def save_history(self):
        try:
            with open(self.history_file, "w", encoding="utf-8") as f:
                json.dump({"published": self.history}, f, indent=2, ensure_ascii=False)
        except Exception as e:
            logger.warning(f"Error saving publication history: {e}")

    def is_duplicate(self, candidate_title: str, candidate_url: str = "") -> Tuple[bool, str]:
        """
        Returns (True, reason) if candidate story was already published
        in the last 14 days or selected in the current run.
        """
        cand_norm_url = self._normalize_url(candidate_url)
        cand_keywords = self._extract_keywords(candidate_title)

        # Check against current run's already selected items (cross-source intra-day)
        for sel in self.today_selected:
            if cand_norm_url and self._normalize_url(sel.get("link", "")) == cand_norm_url:
                return True, f"Duplicate URL in today's selection: {candidate_url}"
            sel_keywords = self._extract_keywords(sel.get("title", ""))
            if self._has_keyword_overlap(cand_keywords, sel_keywords):
                return True, f"Duplicate story in today's selection ('{sel.get('title')}')"

        # Check against 14-day persistent history
        for item in self.history:
            hist_url = self._normalize_url(item.get("url", ""))
            if cand_norm_url and hist_url and cand_norm_url == hist_url:
                return True, f"Article URL already published on {item.get('published_date')}"

            hist_title = item.get("title", "")
            hist_keywords = set(item.get("keywords", [])) or self._extract_keywords(hist_title)

            if self._has_keyword_overlap(cand_keywords, hist_keywords):
                return True, f"Similar story already published on {item.get('published_date')}: '{hist_title}'"

        return False, ""

    def _has_keyword_overlap(self, kw1: set, kw2: set) -> bool:
        if not kw1 or not kw2:
            return False
        overlap = kw1 & kw2
        overlap_len = len(overlap)
        min_len = min(len(kw1), len(kw2))
        if overlap_len >= 3 or (min_len >= 2 and overlap_len / min_len >= 0.5):
            return True
        return False

    def record_selection(self, article: Dict[str, Any]):
        """Register an article in today's active batch"""
        self.today_selected.append(article)

    def commit_published(self, articles: List[Dict[str, Any]], source_type: str, date_str: str):
        """Record permanently in history and prune items older than 14 days"""
        cutoff_date = (datetime.strptime(date_str, "%Y-%m-%d") - timedelta(days=14)).strftime("%Y-%m-%d") if re.match(r'^\d{4}-\d{2}-\d{2}$', date_str) else "2000-01-01"

        new_entries = []
        for art in articles:
            t = art.get("title", "")
            u = art.get("link", "")
            if t:
                new_entries.append({
                    "title": t,
                    "url": u,
                    "keywords": list(self._extract_keywords(t)),
                    "published_date": date_str,
                    "source_type": source_type
                })

        pruned_history = [
            item for item in self.history
            if item.get("published_date", "9999-99-99") >= cutoff_date
        ]
        pruned_history.extend(new_entries)
        self.history = pruned_history
        self.save_history()
        logger.info(f"Recorded {len(new_entries)} articles into 14-day published history (Total active: {len(self.history)})")


class DailyNewsPDFSynthesizer:
    def __init__(self):
        self.ist_offset = timezone(timedelta(hours=5, minutes=30))
        self.ai = get_ai_engine()
        self.dedup = NewsDeduplicator()
        self.headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}

    def get_ist_now(self) -> datetime:
        return datetime.now(self.ist_offset)

    def load_scraper_state(self) -> Dict[str, Any]:
        if os.path.exists(STATE_FILE):
            try:
                with open(STATE_FILE, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                logger.warning(f"Error reading scraper state: {e}")
        return {"last_search_time": None, "seen_links": []}

    def save_scraper_state(self, state: Dict[str, Any]):
        try:
            with open(STATE_FILE, "w", encoding="utf-8") as f:
                json.dump(state, f, indent=2, ensure_ascii=False)
        except Exception as e:
            logger.warning(f"Error saving scraper state: {e}")

    def is_exam_relevant(self, title: str, summary: str = "") -> bool:
        """Filter out entertainment, petty crime, sports, and sensational noise."""
        full_text = f"{title} {summary}".lower()
        for nw in NOISE_WORDS:
            if any('\u0C80' <= ch <= '\u0CFF' for ch in nw):
                if nw in full_text:
                    return False
            elif re.search(r'\b' + re.escape(nw) + r'\b', full_text, re.IGNORECASE):
                return False
        # Catch cricket/sports scorecard patterns like "2 for 13" or "13.2 overs"
        if re.search(r'\b\d+\s+for\s+\d+\b|\b\d+\.\d+\s+overs\b', full_text):
            return False
        return True

    def _has_any_word(self, text: str, keywords: List[str]) -> bool:
        """Match English keywords on word boundaries to prevent substring false positives (e.g. 'ed' in 'proposed')."""
        if not text or not keywords:
            return False
        text_lower = text.lower()
        for kw in keywords:
            if not kw:
                continue
            if any('\u0C80' <= ch <= '\u0CFF' for ch in kw):
                if kw in text_lower:
                    return True
            else:
                if re.search(r'\b' + re.escape(kw.lower()) + r'\b', text_lower):
                    return True
        return False

    def calculate_exam_score(self, title: str, summary: str = "") -> int:
        """Scores articles based on whole-word presence of high-yield civil services keywords."""
        full_text = f"{title} {summary}".lower()
        score = 0
        for kw in EXAM_KEYWORDS:
            if any('\u0C80' <= ch <= '\u0CFF' for ch in kw):
                if kw in full_text:
                    score += 3
            elif re.search(r'\b' + re.escape(kw) + r'\b', full_text):
                score += 3
        # Slight boost if keyword appears directly in the headline
        title_lower = title.lower()
        for kw in EXAM_KEYWORDS:
            if not any('\u0C80' <= ch <= '\u0CFF' for ch in kw):
                if re.search(r'\b' + re.escape(kw) + r'\b', title_lower):
                    score += 1
        # Boost flagship constitutional, judicial, monetary, and infrastructure policy stories
        flagship_terms = [
            "constitutional amendment", "132nd", "constitution bench", "delimitation",
            "supreme court", "rbi", "mpc", "federal reserve", "sagarmala", "municipal bond",
            "bncc", "gaganyaan", "gba", "fiscal responsibility", "cag"
        ]
        for ft in flagship_terms:
            if re.search(r'\b' + re.escape(ft) + r'\b', full_text):
                score += 6
        return score

    def _clean_rss_artifacts(self, text: str) -> str:
        """Strip RSS datelines/promo lines like 'Published – December 09...' or 'Read more:'."""
        if not text:
            return ""
        cleaned = re.sub(r'Published\s*[–—-]\s*[A-Za-z]+\s+\d{1,2},?\s*\d{4}[^.]*\.?', '', text, flags=re.IGNORECASE)
        cleaned = re.sub(r'Updated\s*[–—-]\s*[A-Za-z]+\s+\d{1,2},?\s*\d{4}[^.]*\.?', '', cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r'\bRead more:.*$', '', cleaned, flags=re.IGNORECASE)
        return re.sub(r'\s+', ' ', cleaned).strip()

    def _trim_cleanly(self, text: str, max_chars: int = 280) -> str:
        """Trim text at a complete sentence boundary without cutting mid-sentence."""
        if not text:
            return ""
        cleaned = self._clean_rss_artifacts(text)
        if len(cleaned) <= max_chars:
            return cleaned
        # Allow a small +80 char grace window to finish the current sentence cleanly
        window = cleaned[:max_chars + 80]
        min_sentence_pos = int(max_chars * 0.4)
        for sep in ['. ', '! ', '? ', '। ']:
            idx = window.rfind(sep)
            if idx >= min_sentence_pos:
                return window[:idx + 1].strip()
        # Fallback: word boundary without abrupt mid-word cut
        snippet = cleaned[:max_chars]
        last_space = snippet.rfind(' ')
        if last_space > min_sentence_pos:
            return snippet[:last_space].rstrip(' ,;:-') + "."
        return snippet.rstrip(' ,;:-') + "."

    def _split_into_bullets(self, text: str, max_bullets: int = 5) -> List[str]:
        """Split a paragraph into up to 5 detailed, readable bullet points without breaking on initials or titles."""
        if not text:
            return []
        cleaned = self._clean_rss_artifacts(text)
        protected = cleaned
        # Protect honorifics and abbreviations
        for abbr in ["Mr.", "Mrs.", "Ms.", "Dr.", "Prof.", "St.", "Sr.", "Jr.", "Rs.", "No.", "Art.", "Sec.", "vs."]:
            protected = re.sub(r'\b' + re.escape(abbr), abbr.replace('.', '<DOT>'), protected)
        # Protect multi-letter initials like D.K. / K.R. / U.S. / P.H. / C.V.
        protected = re.sub(r'\b([A-Za-z])\.([A-Za-z])\.', r'\1<DOT>\2<DOT>', protected)
        # Protect single-letter middle initials like 'A. Joshi' or 'K. Abdul'
        protected = re.sub(r'\b([A-Za-z])\.(?=\s+[A-Za-z])', r'\1<DOT>', protected)
        sentences = [s.replace('<DOT>', '.').strip() for s in re.split(r'(?<=[.!?।])\s+', protected) if len(s.strip()) > 18]
        if not sentences:
            return [self._trim_cleanly(cleaned, 450)]
        bullets = [self._trim_cleanly(s, 320) for s in sentences[:max_bullets]]
        return bullets

    def _bold_key_terms(self, text: str) -> str:
        """Highlight key exam entities, articles, and bodies in bold for rapid scanning."""
        if not text or '<b>' in text:
            return text
        patterns = [
            r'\b(Article\s+\d+[A-Z]?(?:\(\d+\))?)\b',
            r'\b(Section\s+\d+[A-Z]?(?:\(\d+\))?)\b',
            r'\b(Supreme Court|High Court|Parliament|RBI|SEBI|ISRO|DRDO|NITI Aayog|CAG|ECI|UPSC|KPSC|UAPA|PMLA|FRBM|MPC|GST|UNESCO|UNFCCC|WTO|IMF|WHO|MEA|CBI|ED|NIA)\b',
        ]
        out = text
        for pat in patterns:
            out = re.sub(pat, r'<b>\1</b>', out)
        return out

    def _classify_gs_paper(self, title: str, summary: str = "") -> Tuple[str, str, str, int]:
        """Classify an article into the accurate UPSC/KPSC GS Paper group for structured reading."""
        text = f"{title} {summary}".lower()
        # 1. History, Art & Culture (checked early so historical figures like Kittur/Balappa/museums don't hit IR/Economy)
        if self._has_any_word(text, [
            "kittur", "balappa", "statue", "museum", "yuge yugeen", "inscription", "halmidi",
            "heritage", "monument", "freedom fighter", "archaeological", "unesco heritage", "dynasty"
        ]):
            return ("GS-I: History, Art & Culture", "GS-I · History & Culture", "GS-I · ಇತಿಹಾಸ ಮತ್ತು ಸಂಸ್ಕೃತಿ", 1)
        # 2. Health & Social Justice (checked before IR so Nipah / AB-ArK don't hit IR)
        if self._has_any_word(text, [
            "nipah", "ab-ark", "ayushman", "health insurance", "hospital", "vaccine", "epidemic",
            "disease", "public health", "icmr", "who", "medical", "nutrition", "malnutrition"
        ]):
            return ("GS-II: Social Justice & Health", "GS-II · Health & Welfare", "GS-II · ಆರೋಗ್ಯ ಮತ್ತು ಸಾಮಾಜಿಕ ನ್ಯಾಯ", 2)
        # 3. Economy, Fiscal Policy & Infrastructure (checked before Polity so RBI/Sagarmala/Fed/Bonds don't hit Polity)
        if self._has_any_word(text, [
            "rbi", "liquidity", "inflation", "cpi", "gdp", "repo", "bank", "banking", "npa", "moody",
            "budget", "fiscal", "liability", "liabilities", "deficit", "tax", "gst", "sebi", "bond",
            "bonds", "bncc", "sagarmala", "port", "shipping", "fed", "federal reserve", "trade",
            "export", "import", "disinvestment", "subsidy", "subsidies", "rupee", "tariff", "frbm",
            "mpc", "bmtc", "metro", "udan", "aviation", "cag", "accounts"
        ]):
            return ("GS-III: Economy & Infrastructure", "GS-III · Economy & Infra", "GS-III · ಆರ್ಥಿಕತೆ ಮತ್ತು ಮೂಲಸೌಕರ್ಯ", 3)
        # 4. International Relations (checked before Polity so Israel/US NDAA/Ukraine aren't tagged Polity)
        if self._has_any_word(text, [
            "india-", "bilateral", "summit", "treaty", "united nations", "wto", "imf", "mea",
            "foreign", "diplomacy", "ukraine", "russia", "china", "ndaa", "usa", "u.s.", "israel",
            "gaza", "yemen", "pakistan", "bangladesh", "sri lanka", "g20", "brics", "asean"
        ]):
            return ("GS-II: International Relations", "GS-II · Int. Relations", "GS-II · ಅಂತರರಾಷ್ಟ್ರೀಯ ಸಂಬಂಧಗಳು", 4)
        # 5. Environment & Ecology
        if self._has_any_word(text, [
            "environment", "wildlife", "forest", "tiger", "biodiversity", "climate", "pollution",
            "cop", "unfccc", "renewable", "solar", "carbon", "emission", "river", "cauvery",
            "kaveri", "biosphere", "wetland", "glacier", "monsoon"
        ]):
            return ("GS-III: Environment & Ecology", "GS-III · Environment", "GS-III · ಪರಿಸರ ಮತ್ತು ಜೀವವೈವಿಧ್ಯ", 5)
        # 6. Science, Space & Tech
        if self._has_any_word(text, [
            "isro", "space", "satellite", "chandrayaan", "gaganyaan", "lupex", "nasa", "telescope",
            "ai", "artificial intelligence", "quantum", "semiconductor", "cyber", "biotech", "genome",
            "nuclear", "launch vehicle", "pslv", "gslv", "lvm3", "digital arrest", "data centre"
        ]):
            return ("GS-III: Science, Space & Tech", "GS-III · Sci & Tech", "GS-III · ವಿಜ್ಞಾನ ಮತ್ತು ತಂತ್ರಜ್ಞಾನ", 6)
        # 7. Internal Security & Defence
        if self._has_any_word(text, [
            "uapa", "nia", "terror", "insurgency", "naxal", "border security", "defence",
            "missile", "navy", "army", "air force", "drdo", "pmla", "money laundering"
        ]):
            return ("GS-III: Internal Security & Defence", "GS-III · Security", "GS-III · ಆಂತರಿಕ ಭದ್ರತೆ", 7)
        # 8. Polity, Governance & Law
        if self._has_any_word(text, [
            "constitution", "constitutional amendment", "132nd", "delimitation", "ratification",
            "supreme court", "high court", "parliament", "governor", "president", "parliament bill",
            "amendment bill", "money bill", "finance bill", "act", "lokayukta", "election",
            "municipal", "gba", "panchayat", "tribunal", "fundamental rights", "ordinance",
            "cabinet", "judiciary", "bail", "writ", "kpsc", "upsc", "societies registration"
        ]):
            return ("GS-II: Polity, Governance & Law", "GS-II · Polity & Law", "GS-II · ರಾಜ್ಯಶಾಸ್ತ್ರ ಮತ್ತು ಆಡಳಿತ", 8)
        return ("GS-I & Current Affairs: Society", "GS-I · Society", "GS-I · ಸಮಾಜ ಮತ್ತು ಪ್ರಚಲಿತ ವಿದ್ಯಮಾನ", 9)

    def _clean_kannada_text(self, text: str) -> str:
        """Collapse duplicated Kannada vowel signs/matras and stray marks caused by broken ePaper PDF fonts."""
        if not text:
            return ""
        # Collapse consecutive identical Kannada dependent vowel signs / virama / anusvara / visarga
        cleaned = re.sub(r'([\u0CBE-\u0CCD\u0C82\u0C83\u0CD5\u0CD6])\1+', r'\1', text)
        # Remove stray combining marks right after whitespace
        cleaned = re.sub(r'(\s)[\u0CBE-\u0CCD]+', r'\1', cleaned)
        return re.sub(r'\s+', ' ', cleaned).strip()

    def _is_garbled_kannada(self, text: str) -> bool:
        """Detect broken ToUnicode PDF text (missing spaces or invalid vowel-sign pairs like ೆೋ/ಿೀ)."""
        if not text:
            return False
        # Broken Prajavani ePaper PDF font produces invalid consecutive vowel signs or merged words
        if re.search(r'[\u0CC6\u0CCA][\u0CC0\u0CCB]|[\u0CBF][\u0CC0]|[\u0CC2][\u0CC2]', text):
            return True
        words = text.split()
        if len(text) > 45 and words:
            avg_len = sum(len(w) for w in words) / len(words)
            if avg_len > 20:
                return True
        return False

    def _translate_text(self, text: str, sl: str, tl: str) -> str:
        """Translate text using multi-provider HTTP fallback so 429 rate limits never leave untranslated text."""
        if not text:
            return ""
        if not hasattr(self, "_trans_cache"):
            self._trans_cache = {}
        cache_key = (sl, tl, text)
        if cache_key in self._trans_cache:
            return self._trans_cache[cache_key]

        # 1. clients5 dict-chrome-ex (high reliability, handles longer strings)
        try:
            r = requests.get(
                "https://clients5.google.com/translate_a/t",
                params={"client": "dict-chrome-ex", "sl": sl, "tl": tl, "q": text},
                timeout=5,
            )
            if r.status_code == 200:
                data = r.json()
                translated = data[0] if isinstance(data, list) and data and isinstance(data[0], str) else ""
                if not translated and isinstance(data, list) and data and isinstance(data[0], list):
                    translated = "".join(seg[0] for seg in data if seg and isinstance(seg[0], str))
                if translated:
                    self._trans_cache[cache_key] = translated
                    return translated
        except Exception:
            pass

        # 2. translate.googleapis.com gtx
        try:
            r = requests.get(
                "https://translate.googleapis.com/translate_a/single",
                params={"client": "gtx", "sl": sl, "tl": tl, "dt": "t", "q": text},
                timeout=5,
            )
            if r.status_code == 200:
                data = r.json()
                translated = "".join(seg[0] for seg in data[0] if seg and seg[0])
                if translated:
                    self._trans_cache[cache_key] = translated
                    return translated
        except Exception:
            pass

        # 3. MyMemory fallback (max 450 chars per call)
        try:
            chunks = [text[i:i + 450] for i in range(0, min(len(text), 900), 450)]
            out_parts = []
            for ch in chunks:
                r = requests.get(
                    "https://api.mymemory.translated.net/get",
                    params={"q": ch, "langpair": f"{sl}|{tl}"},
                    timeout=5,
                )
                if r.status_code == 200:
                    t_part = r.json().get("responseData", {}).get("translatedText", "")
                    if t_part:
                        out_parts.append(t_part)
            if out_parts:
                translated = " ".join(out_parts)
                self._trans_cache[cache_key] = translated
                return translated
        except Exception:
            pass

        return text

    def _apply_kannada_glossary(self, text: str) -> str:
        """Standardize Kannada legal, constitutional, and economic terminology."""
        if not text:
            return text
        replacements = [
            (r'\bಆರ್ಟಿಕಲ್\s*(\d+)', r'ವಿಧಿ \1'),
            (r'\bಪರಿಚ್ಛೇದ\s*(\d+)', r'ವಿಧಿ \1'),
            (r'\bಆರ್ಟಿಕಲ್\b', 'ವಿಧಿ'),
            (r'ಗುರುತಿಸಲಾಗುವುದಿಲ್ಲ', 'ಅಸಂಜ್ಞೇಯ (Non-cognizable)'),
            (r'ಅರಿಯಲು ಸಾಧ್ಯವಿಲ್ಲ', 'ಅಸಂಜ್ಞೇಯ (Non-cognizable)'),
            (r'ಮತ ಚಲಾಯಿಸುವ ಅವಕಾಶ', 'ನಿರ್ಣಾಯಕ ಮತ (Casting vote)'),
            (r'ಸುಳ್ಳು ಮತ್ತು ಸುಳ್ಳು', 'ಸುಳ್ಳು ಮತ್ತು ಕಪೋಲಕಲ್ಪಿತ'),
            (r'ಬಾಂಡ್‌ಗಳು ಚಂದಾದಾರರಾಗಿದ್ದಾರೆ', 'ಬಾಂಡ್‌ಗಳಿಗೆ ಚಂದಾದಾರಿಕೆ ಲಭಿಸಿದೆ'),
            (r'ಚಂದಾದಾರರಾಗಿದ್ದಾರೆ', 'ಚಂದಾದಾರಿಕೆ ಪಡೆದಿವೆ'),
        ]
        out = text
        for pat, rep in replacements:
            out = re.sub(pat, rep, out)
        return out

    def _translate_to_kannada(self, text: str) -> str:
        """Translate English text to Kannada cleanly and apply the legal/economic glossary."""
        if not text:
            return ""
        kn_chars = sum(1 for ch in text if '\u0C80' <= ch <= '\u0CFF')
        if kn_chars > len(text) * 0.25:
            return self._apply_kannada_glossary(self._clean_kannada_text(text))
        return self._apply_kannada_glossary(self._translate_text(text, "en", "kn"))

    def _translate_to_english(self, text: str) -> str:
        """Translate Kannada text to English cleanly when AI translation is unavailable."""
        if not text:
            return ""
        if not any('\u0C80' <= ch <= '\u0CFF' for ch in text):
            return text
        cleaned_src = self._clean_kannada_text(text)
        return self._translate_text(cleaned_src, "kn", "en")

    def _extract_body_from_html(self, html_bytes_or_str) -> str:
        soup = BeautifulSoup(html_bytes_or_str, "html.parser")
        for junk in soup.find_all(['script', 'style', 'nav', 'footer', 'aside', 'header']):
            junk.decompose()

        container = (
            soup.find('article') or
            soup.find('div', class_='articlebodycontent') or
            soup.find('div', class_='content-body') or
            soup.find('div', class_='story-element') or
            soup.find('div', class_='content-data') or
            soup.find('div', id='article-body')
        )
        if container:
            paras = [p.get_text().strip() for p in container.find_all('p') if len(p.get_text().strip()) > 35]
            if paras:
                return " ".join(paras[:8])
        return ""

    def fetch_article_body(self, url: str) -> str:
        """Fetch real article paragraph content, falling back to local Chromium if blocked."""
        if not url or not url.startswith("http"):
            return ""
        try:
            r = requests.get(url, headers=self.headers, timeout=6)
            if r.status_code == 200:
                text = self._extract_body_from_html(r.content)
                if text:
                    return text
        except Exception:
            pass

        # Fallback to local Chromium browser to bypass HTTP/JS bot blocks
        try:
            from browser_agent import fetch_html_with_chromium
            html = fetch_html_with_chromium(url, wait_ms=2000, timeout_ms=20000)
            if html:
                return self._extract_body_from_html(html)
        except Exception:
            pass
        return ""

    def fetch_24h_news(self, source_type: str = "hindu", max_articles: Optional[int] = None) -> List[Dict[str, Any]]:
        """
        Scrapes news feeds and retrieves all exam-relevant articles published
        within the last 24 hours (no artificial 8/12 limit).
        """
        now_ts = time.time()
        cutoff_24h = now_ts - 24 * 3600

        state = self.load_scraper_state()
        seen_links = set(state.get("seen_links", []))
        feed_list = HINDU_FEED_URLS if source_type == "hindu" else PRAJAVANI_FEED_URLS

        logger.info(f"Scraping 24h news for {source_type.upper()} across {len(feed_list)} feeds...")
        scraped_candidates = []

        for name, url in feed_list:
            try:
                feed = feedparser.parse(url)
                if not feed.entries:
                    continue

                for entry in feed.entries:
                    link = entry.get("link", "").strip()
                    title = entry.get("title", "").strip()
                    if not link or not title:
                        continue

                    title = BeautifulSoup(title, "html.parser").get_text().strip()

                    # Check 24-hour timestamp
                    pub_parsed = entry.get("published_parsed") or entry.get("updated_parsed")
                    pub_ts = time.mktime(pub_parsed) if pub_parsed else now_ts

                    if pub_ts < cutoff_24h:
                        continue

                    summary = entry.get("summary", "")
                    if summary:
                        summary = BeautifulSoup(summary, "html.parser").get_text().strip()

                    if not self.is_exam_relevant(title, summary):
                        continue

                    # Strict deduplication against 14-day history and today's active selections
                    is_dup, dup_reason = self.dedup.is_duplicate(title, link)
                    if is_dup:
                        logger.debug(f"Skipping duplicate article: {dup_reason}")
                        continue

                    score = self.calculate_exam_score(title, summary)

                    scraped_candidates.append({
                        "title": title,
                        "link": link,
                        "summary": summary,
                        "source": name,
                        "published_ts": pub_ts,
                        "published_str": entry.get("published", ""),
                        "score": score
                    })
            except Exception as e:
                logger.warning(f"Error fetching {name} ({url}): {e}")

        # Remove duplicate titles
        unique_articles = []
        seen_titles = set()
        for a in scraped_candidates:
            norm_title = re.sub(r'[^a-zA-Z0-9\u0C80-\u0CFF]', '', a["title"].lower())[:45]
            if norm_title in seen_titles:
                continue
            seen_titles.add(norm_title)
            unique_articles.append(a)

        # Sort primarily by exam relevance score, secondarily by recency
        unique_articles.sort(key=lambda x: (x["score"], x["published_ts"]), reverse=True)

        if max_articles is not None:
            selected = [a for a in unique_articles if a["score"] > 0][:max_articles]
        else:
            # Strictly include only articles matching UPSC/KPSC exam keywords
            selected = [a for a in unique_articles if a["score"] > 0]

        # Ensure each selected article has rich multi-paragraph summary text
        for a in selected:
            if len(a["summary"].strip()) < 700:
                body = self.fetch_article_body(a["link"])
                if body and len(body.strip()) > len(a["summary"].strip()):
                    a["summary"] = body
            # Register in active deduplicator batch to prevent cross-source duplication
            self.dedup.record_selection(a)

        # Update state
        for a in selected:
            seen_links.add(a["link"])
        state["seen_links"] = list(seen_links)[-300:]
        state["last_search_time"] = self.get_ist_now().strftime("%Y-%m-%d %H:%M:%S")
        self.save_scraper_state(state)

        logger.info(f"Retrieved {len(selected)} unique 24-hour articles for {source_type.upper()}")
        return selected

    def _fetch_epaper_articles(self, source_key: str, max_articles: Optional[int] = None) -> List[Dict[str, Any]]:
        """Try fetching today's ePaper PDF articles from dailyepaper.in and deduplicate them."""
        try:
            from epaper_fetcher import EPaperFetcher
            ep_articles = EPaperFetcher().fetch_today_articles(source_key, max_articles=max_articles)
            filtered = []
            for art in ep_articles:
                raw_t = art.get("title", "")
                raw_s = art.get("summary", "")
                if self._is_garbled_kannada(raw_t) or self._is_garbled_kannada(raw_s):
                    logger.debug(f"Skipping garbled ePaper PDF block: {raw_t[:40]}")
                    continue
                t = self._clean_kannada_text(raw_t)
                s = self._clean_kannada_text(raw_s)
                art["title"] = t
                art["summary"] = s
                is_dup, _ = self.dedup.is_duplicate(t, art.get("link", ""))
                is_relevant = self.is_exam_relevant(t, s)
                # AI-curated items have score >= 10; fallback blocks must match exam keywords
                has_exam_signal = art.get("score", 0) >= 10 or self.calculate_exam_score(t, s) > 0
                if not is_dup and is_relevant and has_exam_signal:
                    self.dedup.record_selection(art)
                    filtered.append(art)
            return filtered
        except Exception as e:
            logger.warning(f"ePaper fetch failed for {source_key}: {e}")
            return []

    def _crisp_headline(self, title: str, max_words: int = 13) -> str:
        """Return a crisp exam headline without trailing ellipses."""
        if not title:
            return ""
        cleaned = re.sub(r'\s+', ' ', title).strip().rstrip('.')
        words = cleaned.split()
        if len(words) <= max_words:
            return cleaned
        # If there's a colon/pipe subtitle, keep up to max_words cleanly
        return " ".join(words[:max_words]).rstrip(',;:-')

    def _build_gs_counts(self, cards: List[Dict[str, Any]], is_kannada: bool = False) -> List[Dict[str, Any]]:
        """Compute story counts per GS paper for the Page 1 dashboard chart."""
        counts = {"GS-I": 0, "GS-II": 0, "GS-III": 0}
        for c in cards:
            grp = c.get("gs_group", "")
            if grp.startswith("GS-III"):
                counts["GS-III"] += 1
            elif grp.startswith("GS-II"):
                counts["GS-II"] += 1
            else:
                counts["GS-I"] += 1
        total = max(1, sum(counts.values()))
        labels = {
            "GS-I": ("GS-I · History & Society", "ಸಾಮಾನ್ಯ ಅಧ್ಯಯನ-1 · ಇತಿಹಾಸ/ಸಮಾಜ", "#C2593F"),
            "GS-II": ("GS-II · Polity, IR & Health", "ಸಾಮಾನ್ಯ ಅಧ್ಯಯನ-2 · ರಾಜ್ಯಶಾಸ್ತ್ರ/ಆಡಳಿತ", "#1F2A56"),
            "GS-III": ("GS-III · Economy, Env & Tech", "ಸಾಮಾನ್ಯ ಅಧ್ಯಯನ-3 · ಆರ್ಥಿಕತೆ/ವಿಜ್ಞಾನ", "#0F8B8D"),
        }
        out = []
        for k in ("GS-I", "GS-II", "GS-III"):
            en_lbl, kn_lbl, color = labels[k]
            cnt = counts[k]
            out.append({
                "key": k,
                "label": kn_lbl if is_kannada else en_lbl,
                "count": cnt,
                "pct": int((cnt / total) * 100),
                "color": color,
            })
        return out

    def _gs_paper_code(self, gs_group: str) -> str:
        if gs_group.startswith("GS-III"):
            return "gs3"
        if gs_group.startswith("GS-II"):
            return "gs2"
        return "gs1"

    def _deduplicate_by_overlap(self, articles: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Merge/remove near-duplicate articles (e.g. same event reported twice like US NDAA)."""
        kept: List[Dict[str, Any]] = []
        kept_kws: List[set] = []
        for art in articles:
            kws = self.dedup._extract_keywords(art.get("title", ""))
            is_near_dup = any(self.dedup._has_keyword_overlap(kws, prev_kw) for prev_kw in kept_kws)
            if not is_near_dup:
                kept.append(art)
                kept_kws.append(kws)
        return kept

    def _fetch_hindu_editorials(self, max_items: int = 2) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """Fetch today's The Hindu Editorials and structure them with Stance, Pros/Cons, and Mains Conclusion."""
        en_eds: List[Dict[str, Any]] = []
        kn_eds: List[Dict[str, Any]] = []
        try:
            feed = feedparser.parse(HINDU_EDITORIAL_URL)
            for entry in (feed.entries or [])[:max_items]:
                title = BeautifulSoup(entry.get("title", ""), "html.parser").get_text().strip()
                link = entry.get("link", "").strip()
                raw_sum = BeautifulSoup(entry.get("summary", ""), "html.parser").get_text().strip()
                if len(raw_sum) < 400 and link:
                    body = self.fetch_article_body(link)
                    if len(body) > len(raw_sum):
                        raw_sum = body
                clean_sum = self._trim_cleanly(raw_sum, 650)
                bullets = self._split_into_bullets(clean_sum, max_bullets=3)
                stance = bullets[0] if bullets else clean_sum
                arg_for = bullets[1] if len(bullets) > 1 else "Strengthens institutional accountability and long-term policy clarity."
                arg_against = bullets[2] if len(bullets) > 2 else "Implementation bottlenecks, fiscal constraints, and federal coordination challenges need safeguards."
                conclusion = "Way Forward: Adopt a calibrated, transparent framework balancing efficiency with constitutional safeguards."

                en_eds.append({
                    "title": title,
                    "stance": self._bold_key_terms(stance),
                    "arg_for": self._bold_key_terms(arg_for),
                    "arg_against": self._bold_key_terms(arg_against),
                    "conclusion": conclusion,
                })
                kn_eds.append({
                    "title": self._translate_to_kannada(title),
                    "stance": self._translate_to_kannada(stance),
                    "arg_for": self._translate_to_kannada(arg_for),
                    "arg_against": self._translate_to_kannada(arg_against),
                    "conclusion": self._translate_to_kannada(conclusion),
                })
        except Exception as e:
            logger.warning(f"Failed to fetch Hindu editorials: {e}")
        return en_eds, kn_eds

    def _build_daily_mains_question(self, top_card: Optional[Dict[str, Any]], is_kannada: bool = False) -> Dict[str, Any]:
        """Build a 150-word Daily Mains Practice Question & Model Answer Outline from the #1 topic."""
        if not top_card:
            return {}
        title = top_card.get("title", "Current Policy Issue")
        gs_group = top_card.get("gs_group", "GS-II: Governance")
        if is_kannada:
            return {
                "gs": gs_group,
                "question": f"'{title}' ಹಿನ್ನೆಲೆಯಲ್ಲಿ, ಸಂಬಂಧಿತ ಸಾಂವಿಧಾನಿಕ/ಶಾಸನಬದ್ಧ ಚೌಕಟ್ಟು, ಪ್ರಮುಖ ಸವಾಲುಗಳು ಮತ್ತು ಮುಂದಿನ ದಾರಿಯನ್ನು 150 ಪದಗಳಲ್ಲಿ ವಿಶ್ಲೇಷಿಸಿ.",
                "outline": [
                    "<b>ಪೀಠಿಕೆ:</b> ಪ್ರಸ್ತುತ ಸುದ್ದಿ ಸಂದರ್ಭ ಮತ್ತು ಸಂಬಂಧಿತ ವಿಧಿ/ಕಾಯ್ದೆಯನ್ನು ಉಲ್ಲೇಖಿಸಿ.",
                    "<b>ಮುಖ್ಯ ಭಾಗ:</b> ನೀತಿಯ ಉದ್ದೇಶಗಳು, ಸಾಂಸ್ಥಿಕ ಪಾತ್ರ ಮತ್ತು ಅನುಷ್ಠಾನದ ಅಡೆತಡೆಗಳನ್ನು ಚರ್ಚಿಸಿ.",
                    "<b>ಉಪಸಂಹಾರ:</b> ಪಾರದರ್ಶಕತೆ, ಒಕ್ಕೂಟ ಸಮನ್ವಯ ಮತ್ತು ಸುಧಾರಣಾ ಕ್ರಮಗಳೊಂದಿಗೆ ಸಮತೋಲಿತ ಸಲಹೆ ನೀಡಿ."
                ]
            }
        return {
            "gs": gs_group,
            "question": f"In the context of '{title}', examine the relevant constitutional/statutory framework, key implementation challenges, and way forward. (150 words)",
            "outline": [
                "<b>Introduction:</b> Briefly state the current trigger and cite the exact constitutional Article, Act, or institutional body.",
                "<b>Body:</b> Present key data/facts, institutional mandate, and federal, fiscal, or regulatory bottlenecks.",
                "<b>Way Forward:</b> Suggest balanced reforms grounded in transparency, accountability, and judicial/committee recommendations."
            ]
        }

    def synthesize_the_hindu_content(self, date_str: str) -> Dict[str, Any]:
        """
        Dynamically synthesizes 'The Hindu' Nordic Amber bilingual digest
        from today's dailyepaper.in PDF (if available) + all exam-relevant 24h RSS news.
        """
        articles = self._fetch_epaper_articles("the_hindu_analysis", max_articles=None)
        rss_articles = self.fetch_24h_news(source_type="hindu", max_articles=None)
        articles.extend(rss_articles)

        # Fallback to general feeds if fewer than 4 articles found
        if len(articles) < 4:
            logger.warning("Fewer than 4 articles found in 24h window; expanding search...")
            for _, url in RSS_FEEDS.items():
                try:
                    f = feedparser.parse(url)
                    for e in f.entries[:5]:
                        t = BeautifulSoup(e.get("title", ""), "html.parser").get_text().strip()
                        s = BeautifulSoup(e.get("summary", ""), "html.parser").get_text().strip()
                        if t and self.is_exam_relevant(t, s):
                            is_dup, _ = self.dedup.is_duplicate(t, e.get("link", ""))
                            if not is_dup:
                                articles.append({"title": t, "link": e.get("link", ""), "summary": s, "source": "National Feeds", "score": 1})
                        if len(articles) >= 8:
                            break
                    if len(articles) >= 8:
                        break
                except Exception:
                    pass

        # Deduplicate across epaper + RSS and rank by exam score & recency
        seen_norm = set()
        ranked_articles = []
        for art in articles:
            norm = re.sub(r'[^a-zA-Z0-9\u0C80-\u0CFF]', '', art.get("title", "").lower())[:45]
            if not norm or norm in seen_norm:
                continue
            seen_norm.add(norm)
            if "score" not in art:
                art["score"] = self.calculate_exam_score(art.get("title", ""), art.get("summary", ""))
            gs_group, gs_tag_en, gs_tag_kn, gs_order = self._classify_gs_paper(art.get("title", ""), art.get("summary", ""))
            art["gs_group"] = gs_group
            art["gs_tag_en"] = gs_tag_en
            art["gs_tag_kn"] = gs_tag_kn
            art["gs_order"] = gs_order
            ranked_articles.append(art)

        ranked_articles = self._deduplicate_by_overlap(ranked_articles)
        ranked_articles.sort(key=lambda x: (x.get("score", 0), x.get("published_ts", 0)), reverse=True)

        # Tiered Selection: Top 18 for Deep-Dive Cards, next 20 for Quick Prelims Bites
        deep_dive_pool = ranked_articles[:TOP_DEEP_DIVE_LIMIT]
        prelims_bites_pool = ranked_articles[TOP_DEEP_DIVE_LIMIT:TOP_DEEP_DIVE_LIMIT + PRELIMS_BITES_LIMIT]

        # Identify Top 10 highest-yield topics before GS grouping
        top10_titles = {a["title"] for a in deep_dive_pool[:TOP_INDEX_LIMIT]}

        # Group Deep-Dive articles by GS Paper (preserving score order within each GS Paper)
        deep_dive_pool.sort(key=lambda x: (x.get("gs_order", 99), -x.get("score", 0), -x.get("published_ts", 0)))

        en_articles = []
        kn_articles = []
        en_top10_index = []
        kn_top10_index = []
        short_date = self.get_ist_now().strftime("%d %b %Y").lstrip("0")

        for idx, art in enumerate(deep_dive_pool, 1):
            art["topic_num"] = idx
            title = art["title"]
            summary = art.get("summary", "")
            is_high_yield = title in top10_titles
            gs_code = self._gs_paper_code(art["gs_group"])

            study_item = self._synthesize_article_for_exam(title, summary, is_kannada=False, gs_group=art["gs_group"])
            kn_item = self._synthesize_article_for_exam(title, summary, is_kannada=True, gs_group=art["gs_group"])

            for card, tag in ((study_item, art["gs_tag_en"]), (kn_item, art["gs_tag_kn"])):
                card["topic_num"] = idx
                card["gs_group"] = art["gs_group"]
                card["gs_tag"] = tag
                card["gs_code"] = gs_code
                card["is_high_yield"] = is_high_yield
                card["source_name"] = art.get("source", "The Hindu")
                card["source_url"] = art.get("link", "")
                card["pub_date"] = short_date

            en_articles.append(study_item)
            kn_articles.append(kn_item)

            en_top10_index.append({
                "topic_num": idx,
                "gs_tag": art["gs_tag_en"],
                "gs_code": gs_code,
                "title": self._crisp_headline(study_item.get("title", title), 13),
                "is_high_yield": is_high_yield,
            })
            kn_top10_index.append({
                "topic_num": idx,
                "gs_tag": art["gs_tag_kn"],
                "gs_code": gs_code,
                "title": self._crisp_headline(kn_item.get("title", title), 13),
                "is_high_yield": is_high_yield,
            })

        en_must_reads = [x for x in en_top10_index if x["is_high_yield"]][:3] or en_top10_index[:3]
        kn_must_reads = [x for x in kn_top10_index if x["is_high_yield"]][:3] or kn_top10_index[:3]
        en_gs_counts = self._build_gs_counts(en_articles, is_kannada=False)
        kn_gs_counts = self._build_gs_counts(kn_articles, is_kannada=True)

        # Build concise 1-page Quick Prelims Bites for remaining relevant articles
        en_prelims_bites = []
        kn_prelims_bites = []
        for art in prelims_bites_pool:
            t = art["title"]
            s = self._trim_cleanly(art.get("summary", ""), 200) or "Relevant current affairs update."
            en_prelims_bites.append({
                "gs_tag": art["gs_tag_en"],
                "gs_code": self._gs_paper_code(art["gs_group"]),
                "title": self._crisp_headline(t, 12),
                "fact": self._bold_key_terms(s),
            })
            kn_prelims_bites.append({
                "gs_tag": art["gs_tag_kn"],
                "gs_code": self._gs_paper_code(art["gs_group"]),
                "title": self._crisp_headline(self._translate_to_kannada(t), 12),
                "fact": self._translate_to_kannada(s),
            })

        en_mcqs, kn_mcqs = self._generate_mcqs_for_articles(deep_dive_pool)
        en_editorials, kn_editorials = self._fetch_hindu_editorials(max_items=2)
        en_mains_q = self._build_daily_mains_question(en_articles[0] if en_articles else None, is_kannada=False)
        kn_mains_q = self._build_daily_mains_question(kn_articles[0] if kn_articles else None, is_kannada=True)

        # Commit published articles to 14-day history
        today_date = self.get_ist_now().strftime("%Y-%m-%d")
        self.dedup.commit_published(deep_dive_pool + prelims_bites_pool, "the_hindu", today_date)

        return {
            "date_str": date_str,
            "short_date": short_date,
            "en_gs_counts": en_gs_counts,
            "en_must_reads": en_must_reads,
            "en_top10_index": en_top10_index,
            "en_articles": en_articles,
            "en_prelims_bites": en_prelims_bites,
            "en_editorials": en_editorials,
            "en_mains_q": en_mains_q,
            "en_mcqs": en_mcqs,
            "kn_gs_counts": kn_gs_counts,
            "kn_must_reads": kn_must_reads,
            "kn_top10_index": kn_top10_index,
            "kn_articles": kn_articles,
            "kn_prelims_bites": kn_prelims_bites,
            "kn_editorials": kn_editorials,
            "kn_mains_q": kn_mains_q,
            "kn_mcqs": kn_mcqs,
        }

    def synthesize_prajavani_content(self, date_str: str) -> Dict[str, Any]:
        """
        Dynamically synthesizes 'Prajavani' KPSC Royal Crimson bilingual digest
        with Top-10 Index, GS grouping, tiered Deep-Dive + Prelims Bites, and linked MCQs.
        """
        articles = self._fetch_epaper_articles("prajavani", max_articles=None)
        rss_articles = self.fetch_24h_news(source_type="prajavani", max_articles=None)
        articles.extend(rss_articles)

        seen_norm = set()
        ranked_articles = []
        for art in articles:
            norm = re.sub(r'[^a-zA-Z0-9\u0C80-\u0CFF]', '', art.get("title", "").lower())[:45]
            if not norm or norm in seen_norm:
                continue
            seen_norm.add(norm)
            if "score" not in art:
                art["score"] = self.calculate_exam_score(art.get("title", ""), art.get("summary", ""))
            gs_group, gs_tag_en, gs_tag_kn, gs_order = self._classify_gs_paper(art.get("title", ""), art.get("summary", ""))
            art["gs_group"] = gs_group
            art["gs_tag_en"] = gs_tag_en
            art["gs_tag_kn"] = gs_tag_kn
            art["gs_order"] = gs_order
            ranked_articles.append(art)

        ranked_articles = self._deduplicate_by_overlap(ranked_articles)
        ranked_articles.sort(key=lambda x: (x.get("score", 0), x.get("published_ts", 0)), reverse=True)

        deep_dive_pool = ranked_articles[:TOP_DEEP_DIVE_LIMIT]
        prelims_bites_pool = ranked_articles[TOP_DEEP_DIVE_LIMIT:TOP_DEEP_DIVE_LIMIT + PRELIMS_BITES_LIMIT]
        top10_titles = {a["title"] for a in deep_dive_pool[:TOP_INDEX_LIMIT]}

        deep_dive_pool.sort(key=lambda x: (x.get("gs_order", 99), -x.get("score", 0), -x.get("published_ts", 0)))

        en_topics = []
        kn_topics = []
        en_top10_index = []
        kn_top10_index = []
        short_date = self.get_ist_now().strftime("%d %b %Y").lstrip("0")

        for idx, art in enumerate(deep_dive_pool, 1):
            art["topic_num"] = idx
            title = art["title"]
            summary = art.get("summary", "")
            is_high_yield = title in top10_titles
            gs_code = self._gs_paper_code(art["gs_group"])

            topic_en = self._synthesize_prajavani_topic(
                title, summary, is_kannada=False, source=art.get("source", "Prajavani"), gs_group=art["gs_group"]
            )
            topic_kn = self._synthesize_prajavani_topic(
                title, summary, is_kannada=True, source=art.get("source", "ಪ್ರಜಾವಾಣಿ"), gs_group=art["gs_group"]
            )

            for card, tag in ((topic_en, art["gs_tag_en"]), (topic_kn, art["gs_tag_kn"])):
                card["topic_num"] = idx
                card["gs_group"] = art["gs_group"]
                card["gs_tag"] = tag
                card["gs_code"] = gs_code
                card["is_high_yield"] = is_high_yield
                card["source_name"] = art.get("source", "Prajavani")
                card["source_url"] = art.get("link", "")
                card["pub_date"] = short_date

            en_topics.append(topic_en)
            kn_topics.append(topic_kn)

            en_top10_index.append({
                "topic_num": idx,
                "gs_tag": art["gs_tag_en"],
                "gs_code": gs_code,
                "title": self._crisp_headline(topic_en.get("title", title), 13),
                "is_high_yield": is_high_yield,
            })
            kn_top10_index.append({
                "topic_num": idx,
                "gs_tag": art["gs_tag_kn"],
                "gs_code": gs_code,
                "title": self._crisp_headline(topic_kn.get("title", title), 13),
                "is_high_yield": is_high_yield,
            })

        en_must_reads = [x for x in en_top10_index if x["is_high_yield"]][:3] or en_top10_index[:3]
        kn_must_reads = [x for x in kn_top10_index if x["is_high_yield"]][:3] or kn_top10_index[:3]
        en_gs_counts = self._build_gs_counts(en_topics, is_kannada=False)
        kn_gs_counts = self._build_gs_counts(kn_topics, is_kannada=True)

        en_prelims_bites = []
        kn_prelims_bites = []
        for art in prelims_bites_pool:
            t = art["title"]
            s = self._trim_cleanly(art.get("summary", ""), 200) or "Relevant Karnataka & National update."
            en_t = self._translate_to_english(t)
            en_s = self._translate_to_english(s)
            en_prelims_bites.append({
                "gs_tag": art["gs_tag_en"],
                "gs_code": self._gs_paper_code(art["gs_group"]),
                "title": self._crisp_headline(en_t, 12),
                "fact": self._bold_key_terms(en_s),
            })
            kn_prelims_bites.append({
                "gs_tag": art["gs_tag_kn"],
                "gs_code": self._gs_paper_code(art["gs_group"]),
                "title": self._crisp_headline(self._translate_to_kannada(t), 12),
                "fact": self._translate_to_kannada(s),
            })

        en_mcqs, kn_mcqs = self._generate_kpsc_mcqs(deep_dive_pool)
        en_mains_q = self._build_daily_mains_question(en_topics[0] if en_topics else None, is_kannada=False)
        kn_mains_q = self._build_daily_mains_question(kn_topics[0] if kn_topics else None, is_kannada=True)

        # Commit published articles to 14-day history
        today_date = self.get_ist_now().strftime("%Y-%m-%d")
        self.dedup.commit_published(deep_dive_pool + prelims_bites_pool, "prajavani", today_date)

        return {
            "date_str": date_str,
            "short_date": short_date,
            "en_gs_counts": en_gs_counts,
            "en_must_reads": en_must_reads,
            "en_top10_index": en_top10_index,
            "en_topics": en_topics,
            "en_prelims_bites": en_prelims_bites,
            "en_mains_q": en_mains_q,
            "en_mcqs": en_mcqs,
            "kn_gs_counts": kn_gs_counts,
            "kn_must_reads": kn_must_reads,
            "kn_top10_index": kn_top10_index,
            "kn_topics": kn_topics,
            "kn_prelims_bites": kn_prelims_bites,
            "kn_mains_q": kn_mains_q,
            "kn_mcqs": kn_mcqs,
        }

    def _synthesize_article_for_exam(
        self, title: str, summary: str, is_kannada: bool = False, gs_group: str = "General Studies"
    ) -> Dict[str, Any]:
        """Synthesizes an exam card with What Happened, Exam Angle, Relevant Static Link, and Prelims Trap."""
        lang_str = "Kannada (ಕನ್ನಡ) — keep key English acronyms like (RBI), (PMLA), (SC) in brackets" if is_kannada else "English"
        prompt = f"""You are a senior UPSC and KPSC (KAS) civil services exam educator.
Synthesize this real daily news article into a clear, easy-to-understand exam study card in {lang_str}.
GS Category: {gs_group}

NEWS ARTICLE:
Title: {title}
Summary: {summary}

Rules:
- Use simple, direct language so beginners understand immediately.
- Never force unrelated constitutional articles or committees. If there is no direct static link, return an empty list [] for static_framework.
- Replace generic filler with a concrete Prelims/Mains exam angle in pyq_link.
- Only include trap if there is a genuine Prelims confusion/exception; otherwise return "".

Respond ONLY in valid JSON matching this schema:
{{
  "title": "{'ಕನ್ನಡ ಶೀರ್ಷಿಕೆ (ಪ್ರಮುಖ ಇಂಗ್ಲಿಷ್ ಪದಗಳನ್ನು ಆವರಣದಲ್ಲಿ ನೀಡಿ)' if is_kannada else 'Clear Exam Heading'}",
  "in_news": "2-3 crisp, complete sentences explaining what happened, who is involved, and key numbers/dates ({'in Kannada' if is_kannada else 'in English'}).",
  "in_news_bullets": [
    "Fact bullet 1 (complete sentence, key term in <b>bold</b>)",
    "Fact bullet 2 (complete sentence, key term in <b>bold</b>)"
  ],
  "static_framework": [
    "<b>Relevant Provision/Body:</b> Only if directly connected to this news."
  ],
  "pyq_link": "{'ಪರೀಕ್ಷಾ ದೃಷ್ಟಿಕೋನ (Prelims/Mains): ...' if is_kannada else 'Exam Angle (Prelims & Mains): Specific question angle or policy implication.'}",
  "trap": "{'ಪ್ರಿಲಿಮ್ಸ್ ಎಚ್ಚರಿಕೆ: ...' if is_kannada else 'Prelims Trap: Common misconception to avoid (or empty string if none).'}"
}}"""

        response = self.ai.query_cached(prompt, temperature=0.2, max_tokens=1100)
        if response:
            try:
                data = self.ai.extract_json(response)
                if data and "title" in data and "in_news" in data:
                    data["in_news"] = self._trim_cleanly(data.get("in_news", ""), 750)
                    bullets = data.get("in_news_bullets")
                    if not isinstance(bullets, list) or not bullets:
                        bullets = self._split_into_bullets(data["in_news"], max_bullets=5)
                    data["in_news_bullets"] = [self._bold_key_terms(b) if not is_kannada else b for b in bullets[:5]]
                    if not isinstance(data.get("static_framework"), list):
                        data["static_framework"] = []
                    data.setdefault("pyq_link", "")
                    data.setdefault("trap", "")
                    return data
            except Exception as e:
                logger.warning(f"Error parsing AI response: {e}")

        return self._rule_based_fallback(title, summary, is_kannada, gs_group=gs_group)

    def _synthesize_prajavani_topic(
        self, title: str, summary: str, is_kannada: bool = False, source: str = "Prajavani", gs_group: str = "General Studies"
    ) -> Dict[str, Any]:
        """Synthesizes Prajavani / Karnataka topic card in 4-block teaching format."""
        lang_str = "Kannada (ಕನ್ನಡ) — keep key English acronyms like (KPSC), (BMRCL), (RBI) in brackets" if is_kannada else "English"
        prompt = f"""You are an expert KPSC (KAS/PSI) & UPSC exam faculty.
Synthesize this news for Karnataka competitive exam aspirants in {lang_str}.
GS Category: {gs_group}

NEWS ARTICLE:
Title: {title}
Summary: {summary}

Rules:
- Keep language simple and exam-focused.
- Only include static_points if directly relevant to this news; otherwise return [].
- Only include trap if there is a genuine Prelims confusion; otherwise return "".
- Only include state_angle if there is a real Karnataka angle; otherwise return "".

Respond ONLY in valid JSON:
{{
  "title": "{'ಕನ್ನಡ ಶೀರ್ಷಿಕೆ' if is_kannada else 'Clear Exam Heading'}",
  "why_in_news": "2-3 crisp complete sentences explaining what happened ({'in Kannada' if is_kannada else 'in English'}).",
  "why_in_news_bullets": [
    "Fact bullet 1 (complete sentence)",
    "Fact bullet 2 (complete sentence)"
  ],
  "static_points": [
    "<b>Relevant Provision/Body:</b> Only if directly connected to this news."
  ],
  "exam_angle": "{'ಪರೀಕ್ಷಾ ದೃಷ್ಟಿಕೋನ (KPSC/UPSC): ...' if is_kannada else 'Exam Angle (KPSC & UPSC): Specific question focus.'}",
  "trap": "{'ಪ್ರಿಲಿಮ್ಸ್ ಎಚ್ಚರಿಕೆ: ...' if is_kannada else 'Prelims Trap: Common misconception (or empty string if none).'}",
  "state_angle": "{'ಕರ್ನಾಟಕದ ಆಯಾಮ: ...' if is_kannada else 'Karnataka Perspective: Direct state impact (or empty string if national/global only).'}",
  "source": "{source}"
}}"""

        response = self.ai.query_cached(prompt, temperature=0.2, max_tokens=1100)
        if response:
            try:
                data = self.ai.extract_json(response)
                if data and "title" in data and "why_in_news" in data:
                    data["source"] = source
                    data["why_in_news"] = self._trim_cleanly(data.get("why_in_news", ""), 750)
                    bullets = data.get("why_in_news_bullets")
                    if not isinstance(bullets, list) or not bullets:
                        bullets = self._split_into_bullets(data["why_in_news"], max_bullets=5)
                    data["why_in_news_bullets"] = [self._bold_key_terms(b) if not is_kannada else b for b in bullets[:5]]
                    if not isinstance(data.get("static_points"), list):
                        data["static_points"] = []
                    data.setdefault("exam_angle", "")
                    data.setdefault("trap", "")
                    data.setdefault("state_angle", "")
                    return data
            except Exception:
                pass

        return self._prajavani_fallback(title, summary, is_kannada, source, gs_group=gs_group)

    def _build_news_linked_mcqs(self, articles: List[Dict[str, Any]], max_q: int = 5) -> List[Dict[str, Any]]:
        """Build deterministic news-linked MCQs directly from today's top articles when AI is offline."""
        linked: List[Dict[str, Any]] = []
        answer_cycle = ["b", "c", "a", "d", "c"]
        for i, art in enumerate(articles[:max_q]):
            t = self._translate_to_english(art.get("title", "Current Affairs"))
            t_short = self._trim_cleanly(t, 95)
            gs = art.get("gs_tag_en", "Current Affairs")
            tnum = art.get("topic_num", i + 1)
            ans = answer_cycle[i % len(answer_cycle)]
            if ans == "a":
                s1 = f"The development '{t_short}' falls primarily under {gs} in civil services syllabus."
                s2 = "All decisions reported in this context are exclusively administered by the Finance Commission."
                expl = "Statement 1 is correct based on today's report. Statement 2 is incorrect because Finance Commission (Art 280) deals only with Centre-State fiscal transfers."
            elif ans == "b":
                s1 = f"The issue '{t_short}' has no statutory, constitutional, or policy linkage."
                s2 = f"In the current news context, '{t_short}' carries direct relevance for {gs}."
                expl = "Statement 1 is incorrect as the topic involves active governance/policy scrutiny. Statement 2 is correct."
            elif ans == "c":
                s1 = f"With reference to '{t_short}', institutional accountability and statutory compliance are key policy themes."
                s2 = f"This development is mapped to {gs} for UPSC/KPSC examination analysis."
                expl = "Both statements 1 and 2 are correct based on today's news synthesis."
            else:
                s1 = f"The subject '{t_short}' is governed solely by municipal bye-laws without any Union or State role."
                s2 = "The matter is excluded from judicial review under the Basic Structure doctrine."
                expl = "Both statements are incorrect: neither is the subject purely municipal nor is judicial review excluded."
            linked.append({
                "topic": t_short,
                "source_ref": f"Based on Topic #{tnum}",
                "statements": [s1, s2],
                "options": "(a) 1 only  (b) 2 only  (c) Both 1 and 2  (d) Neither 1 nor 2",
                "answer": ans,
                "explanation": expl,
            })
        return linked

    def _generate_mcqs_for_articles(self, articles: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """Generates 15 high-yield statement MCQs linked to today's topics, with full Kannada translation."""
        topics_summary = "\n".join([
            f"- Topic {a.get('topic_num', i + 1)} ({a.get('gs_tag_en', 'GS')}): {a['title']}"
            for i, a in enumerate(articles[:15])
        ])

        prompt_en = f"""Create 15 UPSC/KPSC Prelims standard multi-statement MCQs directly based on these topics:
{topics_summary}

Respond ONLY in valid JSON array of 15 items:
[
  {{
    "topic": "Topic Name",
    "source_ref": "Based on Topic #1",
    "statements": [
      "Statement 1 with constitutional or factual premise",
      "Statement 2 with tricky trap condition"
    ],
    "options": "(a) 1 only  (b) 2 only  (c) Both 1 and 2  (d) Neither 1 nor 2",
    "answer": "(b)",
    "explanation": "Clear explanation stating why the correct statement is true AND why the wrong statement is incorrect."
  }}
]"""

        en_mcqs = []
        response_en = self.ai.query_cached(prompt_en, temperature=0.2, max_tokens=3400)
        if response_en:
            try:
                data = self.ai.extract_json(response_en)
                if isinstance(data, list) and len(data) > 0:
                    en_mcqs = data[:15]
            except Exception:
                pass

        if len(en_mcqs) < 5:
            en_mcqs.extend(self._build_news_linked_mcqs(articles, max_q=5 - len(en_mcqs)))

        fallback_bank = [
            {
                "topic": "Constitutional Safeguards & Writs (Art 32 vs Art 226)",
                "statements": [
                    "The Supreme Court under Article 32 can issue writs only for the enforcement of Fundamental Rights.",
                    "High Courts under Article 226 have pan-India territorial jurisdiction across all States."
                ],
                "options": "(a) 1 only  (b) 2 only  (c) Both 1 and 2  (d) Neither 1 nor 2",
                "answer": "a",
                "explanation": "Statement 1 is correct. Statement 2 is incorrect: High Courts are territorially restricted to their State/UT, though wider in subject matter ('any other purpose')."
            },
            {
                "topic": "Flexible Inflation Targeting (FIT)",
                "statements": [
                    "The Monetary Policy Committee (MPC) is a statutory body constituted under the RBI Act, 1934.",
                    "The Governor of the RBI has a casting vote in case of a tie in MPC decisions."
                ],
                "options": "(a) 1 only  (b) 2 only  (c) Both 1 and 2  (d) Neither 1 nor 2",
                "answer": "c",
                "explanation": "Both statements are correct under Section 45ZB of the RBI Act, 1934."
            },
            {
                "topic": "Constitutional Amendments (Article 368)",
                "statements": [
                    "Every Constitutional Amendment Bill requires ratification by at least half of the State Legislatures.",
                    "A Constitutional Amendment Bill can be introduced in either House of Parliament without prior presidential recommendation."
                ],
                "options": "(a) 1 only  (b) 2 only  (c) Both 1 and 2  (d) Neither 1 nor 2",
                "answer": "b",
                "explanation": "Statement 1 is incorrect: only federal provisions in the Art 368(2) proviso require State ratification. Statement 2 is correct."
            },
            {
                "topic": "Fifth and Sixth Schedules",
                "statements": [
                    "The Fifth Schedule deals with Scheduled Areas across ten States, while the Sixth Schedule applies to Assam, Meghalaya, Tripura, and Mizoram.",
                    "Autonomous District Councils under the Sixth Schedule possess no legislative or judicial powers."
                ],
                "options": "(a) 1 only  (b) 2 only  (c) Both 1 and 2  (d) Neither 1 nor 2",
                "answer": "a",
                "explanation": "Statement 1 is correct. Statement 2 is incorrect: ADCs under the Sixth Schedule enjoy legislative, executive, and judicial powers."
            },
            {
                "topic": "Governor's Assent to State Bills (Art 200)",
                "statements": [
                    "Under Article 200, if a non-Money Bill is returned by the Governor and repassed by the Legislature, the Governor must give assent.",
                    "In 2025, the Supreme Court's timelines ruling and subsequent Presidential Reference (Art 143) brought focus to reasonable timelines under Art 200."
                ],
                "options": "(a) 1 only  (b) 2 only  (c) Both 1 and 2  (d) Neither 1 nor 2",
                "answer": "c",
                "explanation": "Both statements are correct: repassed non-Money Bills require assent, and Art 200 timelines were central to the 2025 SC ruling and Art 143 Reference."
            },
        ]

        if len(en_mcqs) < 10:
            existing_topics = {q.get("topic", "").lower() for q in en_mcqs}
            for item in fallback_bank:
                if len(en_mcqs) >= 10:
                    break
                if item["topic"].lower() not in existing_topics:
                    en_mcqs.append(item)

        for q in en_mcqs:
            q["answer"] = str(q.get("answer", "a")).strip("() ").lower()

        kn_mcqs = []
        for q in en_mcqs[:10]:
            source_ref_en = q.get("source_ref", "")
            source_ref_kn = source_ref_en.replace("Based on Topic", "ವಿಷಯ ಆಧಾರಿತ") if source_ref_en else ""
            kn_mcqs.append({
                "topic": self._to_kannada_topic(q["topic"]),
                "source_ref": source_ref_kn,
                "statements": [
                    self._translate_to_kannada(s) for s in q.get("statements", [])
                ],
                "options": "(A) 1 ಮಾತ್ರ  (B) 2 ಮಾತ್ರ  (C) 1 ಮತ್ತು 2 ಎರಡೂ  (D) ಯಾವುದೂ ಅಲ್ಲ",
                "answer": q.get("answer", "a").upper(),
                "explanation": self._translate_to_kannada(q.get("explanation", ""))
            })

        return en_mcqs[:10], kn_mcqs[:10]

    def _generate_kpsc_mcqs(self, articles: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """Generates 15 KPSC format MCQs linked to today's news + KPSC bank, with full Kannada translation."""
        topics_summary = "\n".join([
            f"- Topic {a.get('topic_num', i + 1)} ({a.get('gs_tag_en', 'GS')}): {a['title']}"
            for i, a in enumerate(articles[:15])
        ])
        prompt_en = f"""Create 15 KPSC (KAS/PSI/FDA) exam standard MCQs directly based on these topics:
{topics_summary}

Respond ONLY in valid JSON array of 15 items:
[
  {{
    "question": "Clear question stem",
    "source_ref": "Based on Topic #1",
    "statements": ["Statement 1", "Statement 2"],
    "opt_a": "1 only",
    "opt_b": "2 only",
    "opt_c": "Both 1 and 2",
    "opt_d": "Neither 1 nor 2",
    "answer": "C",
    "explanation": "Clear explanation stating why the correct option is right and why the wrong option is incorrect."
  }}
]"""
        ai_en_mcqs = []
        response_en = self.ai.query_cached(prompt_en, temperature=0.2, max_tokens=3400)
        if response_en:
            try:
                data = self.ai.extract_json(response_en)
                if isinstance(data, list) and len(data) > 0:
                    ai_en_mcqs = data[:15]
            except Exception:
                pass
        if len(ai_en_mcqs) < 5:
            for item in self._build_news_linked_mcqs(articles, max_q=5 - len(ai_en_mcqs)):
                ai_en_mcqs.append({
                    "question": f"With reference to {item['topic']}, consider the following statements:",
                    "source_ref": item["source_ref"],
                    "statements": item["statements"],
                    "opt_a": "1 only",
                    "opt_b": "2 only",
                    "opt_c": "Both 1 and 2",
                    "opt_d": "Neither 1 nor 2",
                    "answer": item["answer"].upper(),
                    "explanation": item["explanation"],
                })
        en_mcqs = list(ai_en_mcqs)

        en_fallback = [
            {
                "question": "With reference to the Karnataka Lokayukta (a statutory anti-corruption institution under the 1984 Act), consider the following statements:",
                "statements": [
                    "The Lokayukta is a retired Judge of the Supreme Court or a retired Chief Justice of a High Court.",
                    "Lokayukta has exclusive power to directly dismiss IAS/KAS officers without referring to the State Government."
                ],
                "opt_a": "1 only",
                "opt_b": "2 only",
                "opt_c": "Both 1 and 2",
                "opt_d": "Neither 1 nor 2",
                "answer": "A",
                "explanation": "Statement 1 is correct. Statement 2 is incorrect: Lokayukta submits inquiry reports/recommendations to the competent authority rather than directly dismissing officers."
            },
            {
                "question": "With reference to the Karnataka State Public Service Commission (KPSC), consider the following statements:",
                "statements": [
                    "Under Article 316, the Chairman and Members of KPSC are appointed by the Governor of Karnataka.",
                    "Under Article 317, they can be removed from office only by the President of India on the prescribed constitutional grounds."
                ],
                "opt_a": "1 only",
                "opt_b": "2 only",
                "opt_c": "Both 1 and 2",
                "opt_d": "Neither 1 nor 2",
                "answer": "C",
                "explanation": "Both statements are correct: appointment is by the Governor under Art 316, whereas removal is solely by the President under Art 317."
            },
            {
                "question": "Where was India's first Primary Agricultural Credit Cooperative Society established in 1905 in Karnataka?",
                "statements": [],
                "opt_a": "Betageri",
                "opt_b": "Hulakoti",
                "opt_c": "Kanaginahal (Gadag)",
                "opt_d": "Gangapura",
                "answer": "C",
                "explanation": "Established at Kanaginahal in Gadag district under the leadership of Siddanagouda Patil."
            },
            {
                "question": "With reference to the Halmidi Inscription (c. 450 CE), consider the following:",
                "statements": [
                    "It is the oldest known Kannada-language inscription.",
                    "It belongs to the reign of the Kadamba ruler Kakusthavarma."
                ],
                "opt_a": "1 only",
                "opt_b": "2 only",
                "opt_c": "Both 1 and 2",
                "opt_d": "Neither 1 nor 2",
                "answer": "C",
                "explanation": "Both statements are correct. The Halmidi inscription was found in Belur taluk of Hassan district."
            },
            {
                "question": "Under Article 371J of the Constitution of India, special provisions were granted for which region of Karnataka?",
                "statements": [],
                "opt_a": "Coastal Karnataka",
                "opt_b": "Old Mysuru Region",
                "opt_c": "Kalyana-Karnataka (Hyderabad-Karnataka)",
                "opt_d": "Malnad Region",
                "answer": "C",
                "explanation": "Article 371J (98th Amendment, 2012) provides special status and development board provisions for the Kalyana-Karnataka region."
            }
        ]

        kn_fallback = [
            {
                "question": "ಕರ್ನಾಟಕ ಲೋಕಾಯುಕ್ತ ಕಾಯ್ದೆ 1984ರ ಅಡಿಯಲ್ಲಿ ಸಾರ್ವಜನಿಕ ಸೇವಕರ ವಿರುದ್ಧದ ಭ್ರಷ್ಟಾಚಾರ ತನಿಖೆಗೆ ಸಂಬಂಧಿಸಿದಂತೆ ಕೆಳಗಿನ ಹೇಳಿಕೆಗಳನ್ನು ಪರಿಗಣಿಸಿ:",
                "statements": [
                    "ಲೋಕಾಯುಕ್ತರ ಹುದ್ದೆಗೆ ಸುಪ್ರೀಂ ಕೋರ್ಟ್ ನಿವೃತ್ತ ನ್ಯಾಯಾಧೀಶರು ಅಥವಾ ಹೈಕೋರ್ಟ್ ನಿವೃತ್ತ ಮುಖ್ಯ ನ್ಯಾಯಮೂರ್ತಿಗಳನ್ನು ನೇಮಿಸಲಾಗುತ್ತದೆ.",
                    "ಲೋಕಾಯುಕ್ತರು ನೀಡುವ ತನಿಖಾ ಶಿಫಾರಸುಗಳು ಸಕ್ಷಮ ಪ್ರಾಧಿಕಾರಕ್ಕೆ ಸಲಹಾ ಸ್ವರೂಪದ್ದಾಗಿರುತ್ತವೆ."
                ],
                "opt_a": "1 ಮಾತ್ರ",
                "opt_b": "2 ಮಾತ್ರ",
                "opt_c": "1 ಮತ್ತು 2 ಎರಡೂ",
                "opt_d": "ಯಾವುದೂ ಅಲ್ಲ",
                "answer": "C",
                "explanation": "ಎರಡೂ ಹೇಳಿಕೆಗಳು ಸರಿಯಾಗಿವೆ. ಕರ್ನಾಟಕ ಲೋಕಾಯುಕ್ತ ಕಾಯ್ದೆ 1984ರ ನಿಯಮಗಳನ್ವಯ ನೇಮಕಾತಿ ಮತ್ತು ಅಧಿಕಾರ ವ್ಯಾಪ್ತಿ ನಿಗದಿಯಾಗಿದೆ."
            },
            {
                "question": "ಕಾನೂನುಬಾಹಿರ ಚಟುವಟಿಕೆಗಳ ತಡೆ ಕಾಯ್ದೆ (UAPA) ಅಡಿಯಲ್ಲಿ ವ್ಯಕ್ತಿಗಳನ್ನು ಭಯೋತ್ಪಾದಕರೆಂದು ಘೋಷಿಸುವ ಶಾಸನಬದ್ಧ ಅಧಿಕಾರ ಯಾರಿಗೆ ಇದೆ?",
                "statements": [],
                "opt_a": "2019ರ ತಿದ್ದುಪಡಿಯಡಿ ಕೇಂದ್ರ ಸರ್ಕಾರಕ್ಕೆ",
                "opt_b": "ರಾಜ್ಯಪಾಲರಿಗೆ",
                "opt_c": "ರಾಷ್ಟ್ರೀಯ ತನಿಖಾ ಸಂಸ್ಥೆ (NIA) ಮಹಾನಿರ್ದೇಶಕರಿಗೆ",
                "opt_d": "ಹೈಕೋರ್ಟ್ ಮುಖ್ಯ ನ್ಯಾಯಮೂರ್ತಿಗಳಿಗೆ",
                "answer": "A",
                "explanation": "2019ರ UAPA ಕಾಯ್ದೆಯ ತಿದ್ದುಪಡಿಯ ಸೆಕ್ಷನ್ 35ರ ಅಡಿ ಕೇಂದ್ರ ಸರ್ಕಾರಕ್ಕೆ ಯಾವುದೇ ವ್ಯಕ್ತಿಯನ್ನು ಭಯೋತ್ಪಾದಕನೆಂದು ಘೋಷಿಸುವ ಅಧಿಕಾರವಿದೆ."
            },
            {
                "question": "ಕರ್ನಾಟಕ ಲೋಕಸೇವಾ ಆಯೋಗದ (KPSC) ಕುರಿತು ಕೆಳಗಿನ ಹೇಳಿಕೆಗಳನ್ನು ಪರಿಗಣಿಸಿ:",
                "statements": [
                    "ಕೆಪಿಎಸ್‌ಸಿ ಅಧ್ಯಕ್ಷರು ಮತ್ತು ಸದಸ್ಯರನ್ನು ಕರ್ನಾಟಕದ ರಾಜ್ಯಪಾಲರು ನೇಮಿಸುತ್ತಾರೆ.",
                    "ದುರ್ನಡತೆ ಆಧಾರದ ಮೇಲೆ ರಾಜ್ಯಪಾಲರು ಅವರನ್ನು ಹುದ್ದೆಯಿಂದ ವಜಾಗೊಳಿಸಬಹುದು."
                ],
                "opt_a": "1 ಮಾತ್ರ",
                "opt_b": "2 ಮಾತ್ರ",
                "opt_c": "1 ಮತ್ತು 2 ಎರಡೂ",
                "opt_d": "ಯಾವುದೂ ಅಲ್ಲ",
                "answer": "A",
                "explanation": "2ನೇ ಹೇಳಿಕೆ ತಪ್ಪು: ವಿಧಿ 317ರ ಅಡಿ ರಾಜ್ಯಪಾಲರು ನೇಮಿಸಿದರೂ, ವಜಾಗೊಳಿಸುವ ಅಧಿಕಾರ ರಾಷ್ಟ್ರಪತಿಗಳಿಗೆ ಮಾತ್ರವಿದೆ."
            },
            {
                "question": "ಮೇಕೆದಾಟು ಸಮತೋಲನ ಜಲಾಶಯ ಯೋಜನೆಯ ಕುರಿತು ಕೆಳಗಿನ ಹೇಳಿಕೆಗಳನ್ನು ಪರಿಗಣಿಸಿ:",
                "statements": [
                    "ಇದು ಕಾವೇರಿ ಮತ್ತು ಅರ್ಕಾವತಿ ನದಿಗಳ ಸಂಗಮ ಸ್ಥಳದ ಬಳಿ ಪ್ರಸ್ತಾಪಿಸಲಾಗಿದೆ.",
                    "ಬೆಂಗಳೂರಿಗೆ ಕುಡಿಯುವ ನೀರು ಮತ್ತು ಜಲವಿದ್ಯುತ್ ಉತ್ಪಾದನೆ ಇದರ ಪ್ರಮುಖ ಉದ್ದೇಶಗಳಾಗಿವೆ."
                ],
                "opt_a": "1 ಮಾತ್ರ",
                "opt_b": "2 ಮಾತ್ರ",
                "opt_c": "1 ಮತ್ತು 2 ಎರಡೂ",
                "opt_d": "ಯಾವುದೂ ಅಲ್ಲ",
                "answer": "C",
                "explanation": "ಎರಡೂ ಹೇಳಿಕೆಗಳು ಸರಿಯಾಗಿವೆ. ಕನಕಪುರ ಬಳಿ ಕಾವೇರಿ-ಅರ್ಕಾವತಿ ಸಂಗಮದಲ್ಲಿ ಈ ಯೋಜನೆ ಪ್ರಸ್ತಾಪಿಸಲಾಗಿದೆ."
            },
            {
                "question": "ಕರ್ನಾಟಕದ 5 ಹುಲಿ ಸಂರಕ್ಷಿತ ಪ್ರದೇಶಗಳಲ್ಲಿ ಈ ಕೆಳಗಿನವು ಯಾವುವು ಸೇರಿವೆ?",
                "statements": [
                    "ಬಂಡೀಪುರ ಮತ್ತು ನಾಗರಹೊಳೆ",
                    "ಕಾಳಿ (ಅಂಶಿ-ದಾಂಡೇಲಿ) ಮತ್ತು ಭದ್ರಾ"
                ],
                "opt_a": "1 ಮಾತ್ರ",
                "opt_b": "2 ಮಾತ್ರ",
                "opt_c": "1 ಮತ್ತು 2 ಎರಡೂ",
                "opt_d": "ಯಾವುದೂ ಅಲ್ಲ",
                "answer": "C",
                "explanation": "ಕರ್ನಾಟಕದಲ್ಲಿ 5 ಹುಲಿ ಪ್ರದೇಶಗಳಿವೆ: ಬಂಡೀಪುರ, ನಾಗರಹೊಳೆ, ಭದ್ರಾ, ಕಾಳಿ ಮತ್ತು ಬಿಆರ್‌ಟಿ."
            },
            {
                "question": "POSH ಕಾಯ್ದೆ 2013ರ ಅಡಿಯಲ್ಲಿ ಕನಿಷ್ಠ ಎಷ್ಟು ಉದ್ಯೋಗಿಗಳಿರುವ ಕಚೇರಿಯಲ್ಲಿ ಆಂತರಿಕ ಸಮಿತಿ (IC) ರಚಿಸುವುದು ಕಡ್ಡಾಯವಾಗಿದೆ?",
                "statements": [],
                "opt_a": "5 ಉದ್ಯೋಗಿಗಳು",
                "opt_b": "10 ಉದ್ಯೋಗಿಗಳು",
                "opt_c": "25 ಉದ್ಯೋಗಿಗಳು",
                "opt_d": "50 ಉದ್ಯೋಗಿಗಳು",
                "answer": "B",
                "explanation": "POSH ಕಾಯ್ದೆ 2013ರ ಸೆಕ್ಷನ್ 4ರ ಅಡಿ 10 ಅಥವಾ ಅದಕ್ಕಿಂತ ಹೆಚ್ಚು ಉದ್ಯೋಗಿಗಳಿರುವ ಸಂಸ್ಥೆಗಳಲ್ಲಿ ಆಂತರಿಕ ಸಮಿತಿ ಕಡ್ಡಾಯ."
            },
            {
                "question": "ಭಾರತದ ಮೊದಲ ಪ್ರಾಥಮಿಕ ಕೃಷಿ ಪತ್ತಿನ ಸಹಕಾರ ಸಂಘವು 1905ರಲ್ಲಿ ಕರ್ನಾಟಕದ ಯಾವ ಗ್ರಾಮದಲ್ಲಿ ಸ್ಥಾಪನೆಯಾಯಿತು?",
                "statements": [],
                "opt_a": "ಬೆಟಗೇರಿ",
                "opt_b": "ಹುಲಕೋಟಿ",
                "opt_c": "ಕಣಗಿನಹಾಳ (ಗದಗ)",
                "opt_d": "ಗಂಗಾಪುರ",
                "answer": "C",
                "explanation": "ಗದಗ ಜಿಲ್ಲೆಯ ಕಣಗಿನಹಾಳದಲ್ಲಿ ಸಿದ್ದನಗೌಡ ಪಾಟೀಲರ ನೇತೃತ್ವದಲ್ಲಿ ಸ್ಥಾಪನೆಯಾಯಿತು."
            },
            {
                "question": "ಹಲ್ಮಿಡಿ ಶಾಸನದ (ಕ್ರಿ.ಶ. 450) ಕುರಿತು ಕೆಳಗಿನ ಹೇಳಿಕೆಗಳನ್ನು ಪರಿಗಣಿಸಿ:",
                "statements": [
                    "ಇದು ಕನ್ನಡದ ಅತ್ಯಂತ ಪ್ರಾಚೀನ ಶಾಸನವಾಗಿದೆ.",
                    "ಇದು ಕದಂಬ ದೊರೆ ಕಾಕುಸ್ಥವರ್ಮನ ಕಾಲಕ್ಕೆ ಸೇರಿದೆ."
                ],
                "opt_a": "1 ಮಾತ್ರ",
                "opt_b": "2 ಮಾತ್ರ",
                "opt_c": "1 ಮತ್ತು 2 ಎರಡೂ",
                "opt_d": "ಯಾವುದೂ ಅಲ್ಲ",
                "answer": "C",
                "explanation": "ಎರಡೂ ಹೇಳಿಕೆಗಳು ಸರಿಯಾಗಿವೆ. ಹಾಸನ ಜಿಲ್ಲೆಯ ಬೇಲೂರು ತಾಲೂಕಿನ ಹಲ್ಮಿಡಿಯಲ್ಲಿ ಇದು ದೊರೆತಿದೆ."
            },
            {
                "question": "97ನೇ ಸಂವಿಧಾನ ತಿದ್ದುಪಡಿ ಕಾಯ್ದೆಯ ಕುರಿತು ಕೆಳಗಿನ ಹೇಳಿಕೆಗಳನ್ನು ಪರಿಗಣಿಸಿ:",
                "statements": [
                    "ಇದು ರಾಜ್ಯ ನೀತಿ ನಿರ್ದೇಶಕ ತತ್ವಗಳಲ್ಲಿ ವಿಧಿ 43B ಅನ್ನು ಸೇರಿಸಿತು.",
                    "2021ರ ತೀರ್ಪಿನಲ್ಲಿ ಸುಪ್ರೀಂ ಕೋರ್ಟ್ ಭಾಗ IX-B ಅನ್ನು ಸಂಪೂರ್ಣವಾಗಿ ರದ್ದುಗೊಳಿಸಿತು."
                ],
                "opt_a": "1 ಮಾತ್ರ",
                "opt_b": "2 ಮಾತ್ರ",
                "opt_c": "1 ಮತ್ತು 2 ಎರಡೂ",
                "opt_d": "ಯಾವುದೂ ಅಲ್ಲ",
                "answer": "A",
                "explanation": "2ನೇ ಹೇಳಿಕೆ ತಪ್ಪು: ಸುಪ್ರೀಂ ಕೋರ್ಟ್ ಕೇವಲ ರಾಜ್ಯ ಸಹಕಾರ ಸಂಘಗಳಿಗೆ ಮಾತ್ರ ಭಾಗ IX-B ಅಸಿಂಧುಗೊಳಿಸಿತು."
            },
            {
                "question": "ಭಾರತ ಸಂವಿಧಾನದ ಯಾವ ವಿಧಿಯ ಅಡಿಯಲ್ಲಿ ಅಂತರರಾಜ್ಯ ನದಿ ನೀರು ವಿವಾದಗಳನ್ನು ಇತ್ಯರ್ಥಪಡಿಸಲಾಗುತ್ತದೆ?",
                "statements": [],
                "opt_a": "ವಿಧಿ 260",
                "opt_b": "ವಿಧಿ 262",
                "opt_c": "ವಿಧಿ 263",
                "opt_d": "ವಿಧಿ 280",
                "answer": "B",
                "explanation": "ವಿಧಿ 262 ಅಂತರರಾಜ್ಯ ನದಿ ನೀರು ವಿವಾದಗಳ ನ್ಯಾಯನಿರ್ಣಯಕ್ಕೆ ಸಂಸತ್ತಿಗೆ ಅಧಿಕಾರ ನೀಡುತ್ತದೆ."
            },
            {
                "question": "ನಮ್ಮ ಮೆಟ್ರೋ (BMRCL) ಕುರಿತು ಕೆಳಗಿನ ಹೇಳಿಕೆಗಳನ್ನು ಪರಿಗಣಿಸಿ:",
                "statements": [
                    "ಬಿಎಂಆರ್‌ಸಿಎಲ್ ಕೇಂದ್ರ ಮತ್ತು ಕರ್ನಾಟಕ ಸರ್ಕಾರದ 50:50 ಜಂಟಿ ಉದ್ಯಮವಾಗಿದೆ.",
                    "ಮೆಟ್ರೋ ಸುರಕ್ಷತಾ ಪ್ರಮಾಣೀಕರಣವನ್ನು ರೈಲ್ವೆ ಸಚಿವಾಲಯದ ಅಡಿಯ CMRS ನೀಡುತ್ತದೆ."
                ],
                "opt_a": "1 ಮಾತ್ರ",
                "opt_b": "2 ಮಾತ್ರ",
                "opt_c": "1 ಮತ್ತು 2 ಎರಡೂ",
                "opt_d": "ಯಾವುದೂ ಅಲ್ಲ",
                "answer": "A",
                "explanation": "2ನೇ ಹೇಳಿಕೆ ತಪ್ಪು: CMRS ನಾಗರಿಕ ವಿಮಾನಯಾನ ಸಚಿವಾಲಯದ ಅಡಿಯಲ್ಲಿ ಕಾರ್ಯನಿರ್ವಹಿಸುತ್ತದೆ."
            },
            {
                "question": "ಅಂತರರಾಜ್ಯ ಮಂಡಳಿಯ (Inter-State Council) ಸ್ಥಾಪನೆಗೆ ಸಂಬಂಧಿಸಿದ ಸಂವಿಧಾನದ ವಿಧಿ ಯಾವುದು?",
                "statements": [],
                "opt_a": "ವಿಧಿ 262",
                "opt_b": "ವಿಧಿ 263",
                "opt_c": "ವಿಧಿ 275",
                "opt_d": "ವಿಧಿ 282",
                "answer": "B",
                "explanation": "ವಿಧಿ 263ರ ಅಡಿಯಲ್ಲಿ ರಾಷ್ಟ್ರಪತಿಗಳು ಅಂತರರಾಜ್ಯ ಮಂಡಳಿಯನ್ನು ಸ್ಥಾಪಿಸಬಹುದು."
            },
            {
                "question": "ಜಿಎಸ್‌ಟಿ (GST) ಮಂಡಳಿಯ ಕುರಿತು ಕೆಳಗಿನ ಹೇಳಿಕೆಗಳನ್ನು ಪರಿಗಣಿಸಿ:",
                "statements": [
                    "ಇದು ವಿಧಿ 279A ಅಡಿಯಲ್ಲಿ ಸ್ಥಾಪಿತವಾದ ಸಾಂವಿಧಾನಿಕ ಸಂಸ್ಥೆಯಾಗಿದೆ.",
                    "ಕೇಂದ್ರ ಹಣಕಾಸು ಸಚಿವರು ಜಿಎಸ್‌ಟಿ ಮಂಡಳಿಯ ಅಧ್ಯಕ್ಷರಾಗಿರುತ್ತಾರೆ."
                ],
                "opt_a": "1 ಮಾತ್ರ",
                "opt_b": "2 ಮಾತ್ರ",
                "opt_c": "1 ಮತ್ತು 2 ಎರಡೂ",
                "opt_d": "ಯಾವುದೂ ಅಲ್ಲ",
                "answer": "C",
                "explanation": "ಎರಡೂ ಹೇಳಿಕೆಗಳು ಸರಿಯಾಗಿವೆ. 101ನೇ ತಿದ್ದುಪಡಿಯ ಮೂಲಕ ವಿಧಿ 279A ಸೇರಿಸಲಾಯಿತು."
            },
            {
                "question": "ಭಾರತದಲ್ಲಿ ಮೂರು ಹಂತದ ಪಂಚಾಯತ್ ರಾಜ್ ವ್ಯವಸ್ಥೆಯನ್ನು ಯಾವ ಸಮಿತಿಯು ಶಿಫಾರಸು ಮಾಡಿತು?",
                "statements": [],
                "opt_a": "ಬಲವಂತ್ ರಾಯ್ ಮೆಹ್ತಾ ಸಮಿತಿ",
                "opt_b": "ಅಶೋಕ್ ಮೆಹ್ತಾ ಸಮಿತಿ",
                "opt_c": "ಜಿ.ವಿ.ಕೆ. ರಾವ್ ಸಮಿತಿ",
                "opt_d": "ಎಲ್.ಎಂ. ಸಿಂಘ್ವಿ ಸಮಿತಿ",
                "answer": "A",
                "explanation": "1957ರ ಬಲವಂತ್ ರಾಯ್ ಮೆಹ್ತಾ ಸಮಿತಿಯು ಮೂರು ಹಂತದ ಪಂಚಾಯತ್ ರಾಜ್ ವ್ಯವಸ್ಥೆಯನ್ನು ಶಿಫಾರಸು ಮಾಡಿತು."
            },
            {
                "question": "ಭಾರತ ಸಂವಿಧಾನದ ವಿಧಿ 371J ಕರ್ನಾಟಕದ ಯಾವ ಪ್ರದೇಶಕ್ಕೆ ವಿಶೇಷ ಸ್ಥಾನಮಾನ ನೀಡುತ್ತದೆ?",
                "statements": [],
                "opt_a": "ಕರಾವಳಿ ಕರ್ನಾಟಕ",
                "opt_b": "ಹಳೆ ಮೈಸೂರು ಪ್ರದೇಶ",
                "opt_c": "ಕಲ್ಯಾಣ-ಕರ್ನಾಟಕ (ಹೈದರಾಬಾದ್-ಕರ್ನಾಟಕ)",
                "opt_d": "ಮಲೆನಾಡು ಪ್ರದೇಶ",
                "answer": "C",
                "explanation": "98ನೇ ತಿದ್ದುಪಡಿ (2012) ಮೂಲಕ ಸೇರಿಸಲಾದ ವಿಧಿ 371J ಕಲ್ಯಾಣ-ಕರ್ನಾಟಕ ಪ್ರದೇಶಕ್ಕೆ ವಿಶೇಷ ಸ್ಥಾನಮಾನ ನೀಡುತ್ತದೆ."
            }
        ]

        if len(en_mcqs) < 15:
            existing_qs = {q.get("question", "").lower() for q in en_mcqs}
            for item in en_fallback:
                if len(en_mcqs) >= 15:
                    break
                if item["question"].lower() not in existing_qs:
                    en_mcqs.append(item)

        kn_mcqs = []
        for q in ai_en_mcqs:
            source_ref_en = q.get("source_ref", "")
            source_ref_kn = source_ref_en.replace("Based on Topic", "ವಿಷಯ ಆಧಾರಿತ") if source_ref_en else ""
            kn_mcqs.append({
                "question": self._translate_to_kannada(q.get("question", "")),
                "source_ref": source_ref_kn,
                "statements": [self._translate_to_kannada(s) for s in q.get("statements", [])],
                "opt_a": self._translate_to_kannada(q.get("opt_a", "")),
                "opt_b": self._translate_to_kannada(q.get("opt_b", "")),
                "opt_c": self._translate_to_kannada(q.get("opt_c", "")),
                "opt_d": self._translate_to_kannada(q.get("opt_d", "")),
                "answer": q.get("answer", "A"),
                "explanation": self._translate_to_kannada(q.get("explanation", "")),
            })

        if len(kn_mcqs) < 15:
            existing_kn = {q.get("question", "") for q in kn_mcqs}
            for item in kn_fallback:
                if len(kn_mcqs) >= 15:
                    break
                if item["question"] not in existing_kn:
                    kn_mcqs.append(item)

        return en_mcqs[:15], kn_mcqs[:15]

    def _rule_based_fallback(
        self, title: str, summary: str, is_kannada: bool, gs_group: str = "General Studies"
    ) -> Dict[str, Any]:
        """Provides an accurate, topic-matched syllabus card when AI is offline (no recycled mismatches)."""
        combined = f"{title} {summary}".lower()
        has = self._has_any_word

        static: List[str] = []
        trap = ""
        exam_angle_en = ""
        exam_angle_kn = ""

        if has(combined, ["132nd", "delimitation", "ratification", "constitutional amendment", "330a", "332a"]):
            subject = "Constitutional Amendments & Delimitation" if not is_kannada else "ಸಂವಿಧಾನ ತಿದ್ದುಪಡಿ ಮತ್ತು ಕ್ಷೇತ್ರ ಪುನರ್ವಿಂಗಡಣೆ"
            static = [
                "<b>Article 368(2) Proviso:</b> Amendments affecting federal features (e.g., Parliament/State representation) require ratification by at least half the State Legislatures." if not is_kannada else "<b>ವಿಧಿ 368(2) ಪರಂತುಕ:</b> ಒಕ್ಕೂಟ ವ್ಯವಸ್ಥೆಗೆ ಸಂಬಂಧಿಸಿದ ತಿದ್ದುಪಡಿಗಳಿಗೆ ಕನಿಷ್ಠ ಅರ್ಧದಷ್ಟು ರಾಜ್ಯ ವಿಧಾನಸಭೆಗಳ ಅನುಮೋದನೆ ಅಗತ್ಯ.",
                "<b>Articles 81, 82, 330A & 332A:</b> Govern Lok Sabha seat allocation, post-census readjustment, and women's reservation provisions." if not is_kannada else "<b>ವಿಧಿ 81, 82, 330A ಮತ್ತು 332A:</b> ಲೋಕಸಭಾ ಸ್ಥಾನಗಳ ಹಂಚಿಕೆ, ಕ್ಷೇತ್ರ ಪುನರ್ವಿಂಗಡಣೆ ಮತ್ತು ಮಹಿಳಾ ಮೀಸಲಾತಿ ನಿಯಮಗಳು.",
                "<b>Delimitation Commission:</b> Statutory body whose orders have the force of law and cannot be challenged in any court (Art 329)." if not is_kannada else "<b>ಕ್ಷೇತ್ರ ಪುನರ್ವಿಂಗಡಣಾ ಆಯೋಗ:</b> ಇದರ ಆದೇಶಗಳಿಗೆ ಕಾನೂನಿನ ಬಲವಿದ್ದು, ನ್ಯಾಯಾಲಯದಲ್ಲಿ ಪ್ರಶ್ನಿಸಲಾಗದು (ವಿಧಿ 329)."
            ]
            trap = "Only federal provisions in the Art 368(2) proviso need State ratification; simple-majority or special-majority-only amendments do not." if not is_kannada else "ವಿಧಿ 368(2)ರ ಪರಂತುಕದ ಅಡಿಯ ಒಕ್ಕೂಟ ವಿಷಯಗಳಿಗೆ ಮಾತ್ರ ರಾಜ್ಯಗಳ ಅನುಮೋದನೆ ಅಗತ್ಯ; ಉಳಿದ ತಿದ್ದುಪಡಿಗಳಿಗೆ ಅಲ್ಲ."
            exam_angle_en = "Prelims: Art 368(2) ratification list & Art 82 freeze. Mains (GS-II): Federal consensus in delimitation. Keywords: Art 368(2), Art 82, Delimitation Commission."
            exam_angle_kn = "ಪ್ರಿಲಿಮ್ಸ್: ವಿಧಿ 368(2) ಅನುಮೋದನೆ ಪಟ್ಟಿ ಮತ್ತು ವಿಧಿ 82. ಮೇನ್ಸ್ (GS-II): ಕ್ಷೇತ್ರ ಪುನರ್ವಿಂಗಡಣೆಯಲ್ಲಿ ಒಕ್ಕೂಟ ಸಮತೋಲನ."
        elif has(combined, ["gba", "bncc", "municipal bond", "municipal", "corporation", "civic poll", "ward", "bbmp"]):
            subject = "Urban Local Governance & Municipal Finance" if not is_kannada else "ನಗರ ಸ್ಥಳೀಯ ಆಡಳಿತ ಮತ್ತು ನಗರ ಹಣಕಾಸು"
            static = [
                "<b>Articles 243K & 243ZA:</b> State Election Commissions (SECs) conduct municipal polls using SEC/ECI rolls as prescribed by State law." if not is_kannada else "<b>ವಿಧಿ 243K ಮತ್ತು 243ZA:</b> ನಗರ ಸ್ಥಳೀಯ ಸಂಸ್ಥೆಗಳ ಚುನಾವಣೆಯನ್ನು ರಾಜ್ಯ ಚುನಾವಣಾ ಆಯೋಗ (SEC) ನಡೆಸುತ್ತದೆ.",
                "<b>Article 243W & 12th Schedule:</b> Assign 18 urban functions (planning, water, sanitation) to municipalities." if not is_kannada else "<b>ವಿಧಿ 243W ಮತ್ತು 12ನೇ ಅನುಸೂಚಿ:</b> ನಗರಸಭೆಗಳಿಗೆ 18 ಆಡಳಿತಾತ್ಮಕ ಕಾರ್ಯಗಳನ್ನು ವಹಿಸುತ್ತದೆ.",
                "<b>GBA Act 2024 & SEBI Municipal Debt Rules:</b> Greater Bengaluru Governance framework (five corporations) and SEBI-regulated municipal bonds for urban capex." if not is_kannada else "<b>ಜಿಬಿಎ ಕಾಯ್ದೆ 2024 ಮತ್ತು SEBI ನಗರ ಬಾಂಡ್ ನಿಯಮಗಳು:</b> ಗ್ರೇಟರ್ ಬೆಂಗಳೂರು ಐದು ಪಾಲಿಕೆಗಳ ಚೌಕಟ್ಟು ಮತ್ತು ಮೂಲಸೌಕರ್ಯ ಬಾಂಡ್‌ಗಳು."
            ]
            trap = "Municipal elections are conducted by the State Election Commission (Art 243ZA), NOT the Election Commission of India (Art 324)." if not is_kannada else "ನಗರಸಭೆ ಚುನಾವಣೆಗಳನ್ನು ಭಾರತೀಯ ಚುನಾವಣಾ ಆಯೋಗ (ECI) ಅಲ್ಲ, ರಾಜ್ಯ ಚುನಾವಣಾ ಆಯೋಗ (SEC) ನಡೆಸುತ್ತದೆ."
            exam_angle_en = "Prelims: SEC vs ECI rolls & SEBI municipal bond norms. Mains (GS-II/III): Financial devolution to ULBs under 74th Amendment. Keywords: Art 243ZA, 243W, GBA Act 2024."
            exam_angle_kn = "ಪ್ರಿಲಿಮ್ಸ್: SEC vs ECI ಮತದಾರರ ಪಟ್ಟಿ ಮತ್ತು SEBI ಬಾಂಡ್‌ಗಳು. ಮೇನ್ಸ್ (GS-II): ನಗರ ಸ್ಥಳೀಯ ಸಂಸ್ಥೆಗಳ ಆರ್ಥಿಕ ಸ್ವಾವಲಂಬನೆ."
        elif has(combined, ["liability", "liabilities", "fiscal", "mid-term review", "cag", "accounts", "deficit", "frbm"]):
            subject = "Fiscal Federalism & Public Accounts" if not is_kannada else "ವಿತ್ತೀಯ ಒಕ್ಕೂಟ ವ್ಯವಸ್ಥೆ ಮತ್ತು ಸಾರ್ವಜನಿಕ ಲೆಕ್ಕಪತ್ರಗಳು"
            static = [
                "<b>Article 293:</b> Governs State Government borrowing powers; States need Centre's consent to borrow if any Central loan is outstanding." if not is_kannada else "<b>ವಿಧಿ 293:</b> ರಾಜ್ಯ ಸರ್ಕಾರಗಳ ಸಾಲ ಪಡೆಯುವ ಅಧಿಕಾರ; ಕೇಂದ್ರದ ಸಾಲ ಬಾಕಿ ಇದ್ದರೆ ಕೇಂದ್ರದ ಅನುಮತಿ ಅಗತ್ಯ.",
                "<b>Karnataka Fiscal Responsibility Act 2002 & FRBM Act 2003:</b> Mandate fiscal deficit ceilings (typically 3% of GSDP) and medium-term fiscal statements." if not is_kannada else "<b>ಕರ್ನಾಟಕ ವಿತ್ತೀಯ ಹೊಣೆಗಾರಿಕೆ ಕಾಯ್ದೆ 2002 & FRBM 2003:</b> ವಿತ್ತೀಯ ಕೊರತೆಯನ್ನು (GSDP ಯ 3%) ನಿಯಂತ್ರಿಸುವ ಶಾಸನಬದ್ಧ ಮಿತಿಗಳು.",
                "<b>Article 149–151 (CAG):</b> Accountant General (A&E) prepares State accounts, while the CAG audits and certifies them for the Legislature." if not is_kannada else "<b>ವಿಧಿ 149–151 (CAG):</b> ಅಕೌಂಟೆಂಟ್ ಜನರಲ್ (A&E) ರಾಜ್ಯದ ಲೆಕ್ಕಪತ್ರ ಸಿದ್ಧಪಡಿಸಿದರೆ, CAG ಅದನ್ನು ಲೆಕ್ಕಪರಿಶೋಧಿಸಿ ಪ್ರಮಾಣೀಕರಿಸುತ್ತದೆ."
            ]
            trap = "The CAG audits and certifies State accounts; day-to-day compilation/preparation of State accounts is done by the Accountant General (A&E)." if not is_kannada else "ರಾಜ್ಯದ ಲೆಕ್ಕಪತ್ರಗಳನ್ನು CAG ನೇರವಾಗಿ ಸಿದ್ಧಪಡಿಸುವುದಿಲ್ಲ; ಅಕೌಂಟೆಂಟ್ ಜನರಲ್ (A&E) ಸಿದ್ಧಪಡಿಸಿದ ಲೆಕ್ಕವನ್ನು CAG ಪ್ರಮಾಣೀಕರಿಸುತ್ತದೆ."
            exam_angle_en = "Prelims: Art 293 borrowing limits & AG vs CAG role. Mains (GS-III): Managing revenue deficits vs capital expenditure. Keywords: Art 293, KFRA 2002, FRBM, CAG."
            exam_angle_kn = "ಪ್ರಿಲಿಮ್ಸ್: ವಿಧಿ 293 ಮತ್ತು AG vs CAG ಪಾತ್ರ. ಮೇನ್ಸ್ (GS-III): ಕಂದಾಯ ಕೊರತೆ ಮತ್ತು ಬಂಡವಾಳ ವೆಚ್ಚ ನಿರ್ವಹಣೆ."
        elif has(combined, ["societies registration", "association", "ngo registration"]):
            subject = "Freedom of Association & Civil Society" if not is_kannada else "ಸಂಘ-ಸಂಸ್ಥೆಗಳ ಸ್ವಾತಂತ್ರ್ಯ ಮತ್ತು ಕಾನೂನು"
            static = [
                "<b>Article 19(1)(c) & 19(4):</b> Guarantees citizens the Fundamental Right to form associations/unions, subject to reasonable restrictions (sovereignty, public order, morality)." if not is_kannada else "<b>ವಿಧಿ 19(1)(c) ಮತ್ತು 19(4):</b> ಸಂಘ-ಸಂಸ್ಥೆಗಳನ್ನು ರಚಿಸುವ ಮೂಲಭೂತ ಹಕ್ಕು ಮತ್ತು ಸಮಂಜಸ ನಿರ್ಬಂಧಗಳು.",
                "<b>Societies Registration Act, 1860:</b> Governs registration, governance, and compliance of literary, scientific, and charitable societies." if not is_kannada else "<b>ಸಂಘಗಳ ನೋಂದಣಿ ಕಾಯ್ದೆ, 1860:</b> ಸಾರ್ವಜನಿಕ, ಶೈಕ್ಷಣಿಕ ಮತ್ತು ದತ್ತಿ ಸಂಸ್ಥೆಗಳ ನೋಂದಣಿ ಮತ್ತು ನಿಯಂತ್ರಣ."
            ]
            trap = "Article 19(1)(c) protects the right to form an association, NOT a guaranteed fundamental right to government recognition or funding." if not is_kannada else "ವಿಧಿ 19(1)(c) ಸಂಘ ರಚಿಸುವ ಹಕ್ಕನ್ನು ನೀಡುತ್ತದೆಯೇ ಹೊರತು ಸರ್ಕಾರಿ ಮಾನ್ಯತೆ ಪಡೆಯುವ ಮೂಲಭೂತ ಹಕ್ಕನ್ನಲ್ಲ."
            exam_angle_en = "Prelims: Art 19(1)(c) vs Art 19(4) restrictions. Mains (GS-II): Balancing regulation of associations with fundamental freedoms. Keywords: Art 19(1)(c), Societies Act 1860."
            exam_angle_kn = "ಪ್ರಿಲಿಮ್ಸ್: ವಿಧಿ 19(1)(c) ಮತ್ತು 19(4). ಮೇನ್ಸ್ (GS-II): ಸಂಘ-ಸಂಸ್ಥೆಗಳ ನಿಯಂತ್ರಣ ಮತ್ತು ಮೂಲಭೂತ ಹಕ್ಕುಗಳು."
        elif has(combined, ["land acquisition", "compensation", "rehabilitation", "resettlement"]):
            subject = "Land Acquisition & Property Rights" if not is_kannada else "ಭೂಸ್ವಾಧೀನ ಮತ್ತು ಆಸ್ತಿ ಹಕ್ಕು"
            static = [
                "<b>Article 300A:</b> Right to property is a Constitutional/legal right—no person shall be deprived of property save by authority of law." if not is_kannada else "<b>ವಿಧಿ 300A:</b> ಆಸ್ತಿ ಹಕ್ಕು ಸಂವಿಧಾನಬದ್ಧ ಕಾನೂನು ಹಕ್ಕಾಗಿದ್ದು, ಕಾನೂನಿನ ಪ್ರಾಧಿಕಾರವಿಲ್ಲದೆ ಯಾರ ಆಸ್ತಿಯನ್ನೂ ಕಸಿದುಕೊಳ್ಳುವಂತಿಲ್ಲ.",
                "<b>RFCTLARR Act, 2013:</b> Mandates Social Impact Assessment (SIA), consent clauses, and fair market-linked compensation." if not is_kannada else "<b>ಭೂಸ್ವಾಧೀನ ಕಾಯ್ದೆ (RFCTLARR) 2013:</b> ಸಾಮಾಜಿಕ ಪರಿಣಾಮ ಮೌಲ್ಯಮಾಪನ (SIA) ಮತ್ತು ನ್ಯಾಯಸಮ್ಮತ ಪರಿಹಾರ ಕಡ್ಡಾಯ."
            ]
            trap = "The Right to Property was moved from Fundamental Rights (Art 31) to a Constitutional Right (Art 300A) by the 44th Amendment (1978)." if not is_kannada else "44ನೇ ತಿದ್ದುಪಡಿ (1978) ಮೂಲಕ ಆಸ್ತಿ ಹಕ್ಕನ್ನು ಮೂಲಭೂತ ಹಕ್ಕಿನಿಂದ ವಿಧಿ 300A ಅಡಿಯ ಸಂವಿಧಾನಬದ್ಧ ಹಕ್ಕಾಗಿ ಬದಲಾಯಿಸಲಾಯಿತು."
            exam_angle_en = "Prelims: Art 300A & 44th Amendment; SIA under 2013 Act. Mains (GS-III): Land acquisition bottlenecks for strategic/space projects. Keywords: Art 300A, RFCTLARR 2013."
            exam_angle_kn = "ಪ್ರಿಲಿಮ್ಸ್: ವಿಧಿ 300A ಮತ್ತು 2013ರ ಭೂಸ್ವಾಧೀನ ಕಾಯ್ದೆ. ಮೇನ್ಸ್ (GS-III): ಯೋಜನೆಗಳಿಗೆ ಭೂಸ್ವಾಧೀನ ಸವಾಲುಗಳು."
        elif has(combined, ["ab-ark", "ayushman", "nipah", "health insurance", "hospital", "vaccine", "epidemic", "public health"]):
            subject = "Public Health & Biosecurity" if not is_kannada else "ಸಾರ್ವಜನಿಕ ಆರೋಗ್ಯ ಮತ್ತು ಜೈವಿಕ ಸುರಕ್ಷತೆ"
            static = [
                "<b>Ayushman Bharat (AB-PMJAY / AB-ArK):</b> Cashless secondary/tertiary hospitalisation cover with national portability across empanelled hospitals." if not is_kannada else "<b>ಆಯುಷ್ಮಾನ್ ಭಾರತ್ (AB-ArK):</b> ನೋಂದಾಯಿತ ಆಸ್ಪತ್ರೆಗಳಲ್ಲಿ ದೇಶವ್ಯಾಪಿ ನಗದು ರಹಿತ ಚಿಕಿತ್ಸಾ ಸೌಲಭ್ಯ.",
                "<b>Integrated Disease Surveillance Programme (IDSP) & ICMR:</b> Nodal disease surveillance and biosafety (BSL-3/4) containment protocols for zoonotic outbreaks." if not is_kannada else "<b>IDSP ಮತ್ತು ICMR:</b> ಸಾಂಕ್ರಾಮಿಕ ರೋಗಗಳ ಕಣ್ಗಾವಲು ಮತ್ತು ಜೈವಿಕ ಸುರಕ್ಷತಾ ನಿಯಂತ್ರಣ ವ್ಯವಸ್ಥೆ."
            ]
            trap = "AB-PMJAY/AB-ArK is a cashless health insurance/assurance scheme, NOT an unconditional direct cash transfer (DBT)." if not is_kannada else "AB-ArK ನಗದು ರಹಿತ ಆರೋಗ್ಯ ವಿಮಾ ಯೋಜನೆಯಾಗಿದ್ದು, ನೇರ ನಗದು ವರ್ಗಾವಣೆ (DBT) ಯೋಜನೆಯಲ್ಲ."
            exam_angle_en = "Prelims: Portability under AB-PMJAY & Nipah virus (fruit bat reservoir/BSL-4). Mains (GS-II): Universal Health Coverage & One Health approach. Keywords: AB-ArK, IDSP, One Health."
            exam_angle_kn = "ಪ್ರಿಲಿಮ್ಸ್: ಆಯುಷ್ಮಾನ್ ಭಾರತ್ ಪೋರ್ಟಬಿಲಿಟಿ ಮತ್ತು ನಿಪಾ ವೈರಸ್. ಮೇನ್ಸ್ (GS-II): ಸಾರ್ವತ್ರಿಕ ಆರೋಗ್ಯ ರಕ್ಷಣೆ."
        elif has(combined, ["sagarmala", "udan", "aviation", "bmtc", "metro", "port", "shipping", "urban transport"]):
            subject = "Infrastructure, Ports & Urban Mobility" if not is_kannada else "ಮೂಲಸೌಕರ್ಯ, ಬಂದರು ಮತ್ತು ನಗರ ಸಾರಿಗೆ"
            static = [
                "<b>Sagarmala 2.0 & Major Ports Authorities Act 2021:</b> Port-led development, coastal shipping, and inland waterways modernization." if not is_kannada else "<b>ಸಾಗರಮಾಲಾ 2.0 ಮತ್ತು ಪ್ರಮುಖ ಬಂದರು ಪ್ರಾಧಿಕಾರ ಕಾಯ್ದೆ 2021:</b> ಬಂದರು ಆಧಾರಿತ ಅಭಿವೃದ್ಧಿ ಮತ್ತು ಕರಾವಳಿ ಸಾಗಣೆ ಆಧುನೀಕರಣ.",
                "<b>UDAN-RCS & National Urban Transport Policy:</b> Regional air connectivity viability gap funding and public bus/metro fleet electrification." if not is_kannada else "<b>ಉಡಾನ್ (UDAN) ಮತ್ತು ರಾಷ್ಟ್ರೀಯ ನಗರ ಸಾರಿಗೆ ನೀತಿ:</b> ಪ್ರಾದೇಶಿಕ ವಿಮಾನ ಸಂಪರ್ಕ ಮತ್ತು ಸಾರ್ವಜನಿಕ ಸಾರಿಗೆ ವಿದ್ಯುದ್ದೀಕರಣ."
            ]
            exam_angle_en = "Prelims: Port-led vs coastal economic zones; UDAN viability gap funding (VGF). Mains (GS-III): Reducing logistics costs (PM Gati Shakti). Keywords: Sagarmala, VGF, Urban Mobility."
            exam_angle_kn = "ಪ್ರಿಲಿಮ್ಸ್: ಸಾಗರಮಾಲಾ ಮತ್ತು ಉಡಾನ್ (VGF). ಮೇನ್ಸ್ (GS-III): ಲಾಜಿಸ್ಟಿಕ್ಸ್ ವೆಚ್ಚ ಕಡಿತ ಮತ್ತು ಸಾರ್ವಜನಿಕ ಸಾರಿಗೆ."
        elif has(combined, ["digital arrest", "cyber", "deepfake", "it act", "data protection", "online scam"]):
            subject = "Cyber Security & Digital Governance" if not is_kannada else "ಸೈಬರ್ ಭದ್ರತೆ ಮತ್ತು ಡಿಜಿಟಲ್ ಆಡಳಿತ"
            static = [
                "<b>IT Act 2000 (Sec 66C/66D):</b> Punishes identity theft and cheating by personation using computer resources." if not is_kannada else "<b>ಐಟಿ ಕಾಯ್ದೆ 2000 (ಸೆಕ್ಷನ್ 66C/66D):</b> ಡಿಜಿಟಲ್ ಗುರುತಿನ ಕಳ್ಳತನ ಮತ್ತು ಆನ್‌ಲೈನ್ ವಂಚನೆಗೆ ಶಿಕ್ಷಾರ್ಹ ನಿಯಮಗಳು.",
                "<b>I4C (MHA) & CERT-In:</b> Coordinate national action against cyber frauds (helpline 1930) and critical infrastructure incidents." if not is_kannada else "<b>I4C (ಗೃಹ ಸಚಿವಾಲಯ) & CERT-In:</b> ಸೈಬರ್ ವಂಚನೆ ತಡೆಗಟ್ಟಲು ರಾಷ್ಟ್ರೀಯ ಸಮನ್ವಯ ಕೇಂದ್ರ ಮತ್ತು 1930 ಸಹಾಯವಾಣಿ."
            ]
            trap = "Indian law has NO provision for 'digital arrest' over video calls; investigative agencies never conduct arrests online." if not is_kannada else "ಭಾರತೀಯ ಕಾನೂನಿನಲ್ಲಿ ವೀಡಿಯೊ ಕರೆ ಮೂಲಕ 'ಡಿಜಿಟಲ್ ಅರೆಸ್ಟ್' ಮಾಡುವ ಯಾವುದೇ ನಿಯಮವಿಲ್ಲ."
            exam_angle_en = "Prelims: I4C, CERT-In, and IT Act Section 66D. Mains (GS-III): Curbing transnational cyber fraud. Keywords: IT Act 66D, I4C, CERT-In."
            exam_angle_kn = "ಪ್ರಿಲಿಮ್ಸ್: I4C, CERT-In ಮತ್ತು ಐಟಿ ಕಾಯ್ದೆ ಸೆಕ್ಷನ್ 66D. ಮೇನ್ಸ್ (GS-III): ಸೈಬರ್ ವಂಚನೆ ನಿಯಂತ್ರಣ."
        elif has(combined, ["uapa", "terror", "nia", "insurgency", "naxal"]):
            subject = "Internal Security & Anti-Terror Laws" if not is_kannada else "ಆಂತರಿಕ ಭದ್ರತೆ ಮತ್ತು ಭಯೋತ್ಪಾದನಾ ವಿರೋಧಿ ಕಾನೂನುಗಳು"
            static = [
                "<b>UAPA Act 1967 (2019 Amendment):</b> Section 35 empowers the Central Government to designate individuals as terrorists." if not is_kannada else "<b>ಯುಎಪಿಎ ಕಾಯ್ದೆ 1967 (2019 ತಿದ್ದುಪಡಿ):</b> ಸೆಕ್ಷನ್ 35ರ ಅಡಿ ವ್ಯಕ್ತಿಗಳನ್ನು ಭಯೋತ್ಪಾದಕರೆಂದು ಘೋಷಿಸುವ ಅಧಿಕಾರ ಕೇಂದ್ರಕ್ಕಿದೆ.",
                "<b>Section 43D(5):</b> Imposes stringent bail conditions if accusations appear prima facie true." if not is_kannada else "<b>ಸೆಕ್ಷನ್ 43D(5):</b> ಆರೋಪಗಳು ಮೇಲ್ನೋಟಕ್ಕೆ ನಿಜವೆಂದು ಕಂಡುಬಂದರೆ ಜಾಮೀನಿಗೆ ಕಠಿಣ ನಿರ್ಬಂಧ."
            ]
            trap = "NIA has concurrent nationwide jurisdiction for scheduled offences and does not require prior State Government consent." if not is_kannada else "ಎನ್‌ಐಎ (NIA) ತನಿಖೆಗೆ ರಾಜ್ಯ ಸರ್ಕಾರಗಳ ಪೂರ್ವಾನುಮತಿ ಅಗತ್ಯವಿಲ್ಲ."
            exam_angle_en = "Prelims: UAPA 2019 amendment & NIA jurisdiction. Mains (GS-III): Balancing national security with civil liberties. Keywords: UAPA Sec 35, Sec 43D(5), NIA."
            exam_angle_kn = "ಪ್ರಿಲಿಮ್ಸ್: UAPA 2019 ತಿದ್ದುಪಡಿ ಮತ್ತು NIA ಅಧಿಕಾರ ವ್ಯಾಪ್ತಿ. ಮೇನ್ಸ್ (GS-III): ರಾಷ್ಟ್ರೀಯ ಭದ್ರತೆ ಮತ್ತು ನಾಗರಿಕ ಸ್ವಾತಂತ್ರ್ಯ."
        elif has(combined, ["isro", "space", "satellite", "chandrayaan", "gaganyaan", "lupex", "nasa", "telescope"]):
            subject = "Space Science & Technology" if not is_kannada else "ಬಾಹ್ಯಾಕಾಶ ವಿಜ್ಞಾನ ಮತ್ತು ತಂತ್ರಜ್ಞಾನ"
            static = [
                "<b>ISRO & DoS:</b> Department of Space operates under the direct supervision of the Prime Minister." if not is_kannada else "<b>ಇಸ್ರೋ (ISRO):</b> ಪ್ರಧಾನಮಂತ್ರಿ ಕಾರ್ಯಾಲಯದ ನೇರ ಉಸ್ತುವಾರಿಯಲ್ಲಿರುವ ಬಾಹ್ಯಾಕಾಶ ಇಲಾಖೆ.",
                "<b>Launch Vehicles:</b> PSLV (polar/sun-synchronous) and LVM3 (heavy geosynchronous & Gaganyaan human-rated missions)." if not is_kannada else "<b>ಉಡಾವಣಾ ವಾಹನಗಳು:</b> ಪಿಎಸ್‌ಎಲ್‌ವಿ (PSLV) ಮತ್ತು ಎಲ್‌ವಿಎಂ-3 (LVM3) ರಾಕೆಟ್‌ಗಳು."
            ]
            trap = "Cryogenic stages use liquid hydrogen (fuel) and liquid oxygen (oxidizer) stored at ultra-low temperatures." if not is_kannada else "ಕ್ರಯೋಜೆನಿಕ್ ಎಂಜಿನ್‌ನಲ್ಲಿ ದ್ರವ ಹೈಡ್ರೋಜನ್ ಇಂಧನ ಮತ್ತು ದ್ರವ ಆಮ್ಲಜನಕವನ್ನು ಬಳಸಲಾಗುತ್ತದೆ."
            exam_angle_en = "Prelims: Mission objectives, orbit types (LEO/GEO/Lagrange), and partner agencies (ISRO-JAXA-NASA). Keywords: LVM3, Gaganyaan, LUPEX."
            exam_angle_kn = "ಪ್ರಿಲಿಮ್ಸ್: ಬಾಹ್ಯಾಕಾಶ ಯೋಜನೆಗಳ ಉದ್ದೇಶ, ಕಕ್ಷೆಗಳು (LEO/GEO) ಮತ್ತು ಅಂತರರಾಷ್ಟ್ರೀಯ ಸಹಯೋಗ."
        elif has(combined, ["rbi", "liquidity", "inflation", "cpi", "gdp", "repo", "gst", "sebi", "npa", "moody", "federal reserve", "fed", "tariff", "tax"]):
            subject = "Macroeconomics & Monetary Policy" if not is_kannada else "ಆರ್ಥಿಕತೆ ಮತ್ತು ವಿತ್ತೀಯ ನೀತಿ"
            static = [
                "<b>Section 45ZA (RBI Act 1934):</b> Flexible inflation target of 4% (±2% tolerance band) set by the Centre in consultation with RBI." if not is_kannada else "<b>ಸೆಕ್ಷನ್ 45ZA (ಆರ್ಬಿಐ ಕಾಯ್ದೆ):</b> ±2% ಸಹನೀಯ ಮಿತಿಯೊಂದಿಗೆ ಶೇ. 4 ರ ಹಣದುಬ್ಬರ ಗುರಿ.",
                "<b>Monetary Policy Committee (MPC) & Liquidity Tools:</b> 6-member statutory committee deciding repo rate; RBI uses CRR/OMO/VRRR to manage systemic liquidity." if not is_kannada else "<b>ವಿತ್ತೀಯ ನೀತಿ ಸಮಿತಿ (MPC) & ದ್ರವ್ಯತೆ:</b> ರೆಪೋ ದರ ನಿರ್ಧರಿಸುವ 6 ಸದಸ್ಯರ ಸಮಿತಿ; CRR/OMO ಮೂಲಕ ದ್ರವ್ಯತೆ ನಿರ್ವಹಣೆ."
            ]
            trap = "The RBI Governor chairs the MPC and holds a casting vote (ನಿರ್ಣಾಯಕ ಮತ) in a tie, not an absolute veto." if not is_kannada else "ಎಂ‍ಪಿಸಿ ಸಭೆಯಲ್ಲಿ ಸಮಾನ ಮತಗಳು ಬಂದಾಗ ಆರ್ಬಿಐ ಗವರ್ನರ್‌ಗೆ ನಿರ್ಣಾಯಕ ಮತದ ಹಕ್ಕಿದೆ, ವಿಟೋ ಅಧಿಕಾರವಿಲ್ಲ."
            exam_angle_en = "Prelims: CPI vs WPI, repo/CRR liquidity impact, and US Fed spillover on FPIs. Mains (GS-III): Balancing growth with inflation targeting. Keywords: MPC, Sec 45ZA, CRR/OMO."
            exam_angle_kn = "ಪ್ರಿಲಿಮ್ಸ್: CPI vs WPI, ರೆಪೋ/CRR ದ್ರವ್ಯತೆ ಮತ್ತು ಅಮೆರಿಕ ಫೆಡ್ ಬಡ್ಡಿದರ ಪರಿಣಾಮ. ಮೇನ್ಸ್ (GS-III): ಬೆಳವಣಿಗೆ ಮತ್ತು ಹಣದುಬ್ಬರ ಸಮತೋಲನ."
        elif has(combined, ["supreme court", "high court", "constitution", "writ", "judicial review", "fundamental rights", "bail"]):
            subject = "Judiciary & Constitutional Law" if not is_kannada else "ನ್ಯಾಯಾಂಗ ಮತ್ತು ಸಾಂವಿಧಾನಿಕ ಕಾನೂನು"
            static = [
                "<b>Articles 32 & 226:</b> Writ jurisdiction of the Supreme Court (Fundamental Rights) and High Courts (FRs + 'any other purpose')." if not is_kannada else "<b>ವಿಧಿ 32 ಮತ್ತು 226:</b> ಸುಪ್ರೀಂ ಕೋರ್ಟ್ ಮತ್ತು ಹೈಕೋರ್ಟ್‌ಗಳ ರಿಟ್ ಅಧಿಕಾರ ವ್ಯಾಪ್ತಿ.",
                "<b>Article 141:</b> Law declared by the Supreme Court is binding on all courts within India." if not is_kannada else "<b>ವಿಧಿ 141:</b> ಸುಪ್ರೀಂ ಕೋರ್ಟ್ ಘೋಷಿಸಿದ ಕಾನೂನು ದೇಶದ ಎಲ್ಲಾ ನ್ಯಾಯಾಲಯಗಳಿಗೆ ಬದ್ಧವಾಗಿದೆ."
            ]
            trap = "Art 226 gives High Courts wider subject-matter jurisdiction (FRs + any legal right), whereas territorially the SC is pan-India while an HC is limited to its State." if not is_kannada else "ವಿಧಿ 226 ವಿಷಯವ್ಯಾಪ್ತಿಯಲ್ಲಿ ವಿಶಾಲವಾಗಿದೆ (ಮೂಲಭೂತ + ಕಾನೂನು ಹಕ್ಕುಗಳು), ಆದರೆ ಪ್ರಾದೇಶಿಕ ವ್ಯಾಪ್ತಿಯಲ್ಲಿ ಸುಪ್ರೀಂ ಕೋರ್ಟ್ ದೇಶವ್ಯಾಪಿಯಾಗಿದೆ."
            exam_angle_en = "Prelims: Art 32 vs Art 226 (subject-matter vs territorial reach). Mains (GS-II): Judicial accountability & Constitution Bench timelines. Keywords: Art 32, Art 226, Art 141."
            exam_angle_kn = "ಪ್ರಿಲಿಮ್ಸ್: ವಿಧಿ 32 ಮತ್ತು 226ರ ಹೋಲಿಕೆ. ಮೇನ್ಸ್ (GS-II): ನ್ಯಾಯಾಂಗ ಪ್ರಕ್ರಿಯೆ ಮತ್ತು ಹೊಣೆಗಾರಿಕೆ."
        elif has(combined, ["kittur", "balappa", "museum", "yuge yugeen", "inscription", "heritage"]):
            subject = "History, Art & Culture" if not is_kannada else "ಇತಿಹಾಸ, ಕಲೆ ಮತ್ತು ಸಂಸ್ಕೃತಿ"
            static = [
                "<b>Karnataka Freedom Struggle (Kittur 1824):</b> Rani Chennamma and Sangolli Rayanna led early armed resistance against the British Doctrine of Lapse." if not is_kannada else "<b>ಕಿತ್ತೂರು ದಂಗೆ (1824):</b> ರಾಣಿ ಚೆನ್ನಮ್ಮ ಮತ್ತು ಸಂಗೊಳ್ಳಿ ರಾಯಣ್ಣ ಬ್ರಿಟಿಷರ ವಿರುದ್ಧ ಮೊದಲ ಸಶಸ್ತ್ರ ಹೋರಾಟ ನಡೆಸಿದರು.",
                "<b>Museum & Heritage Conservation:</b> Yuge Yugeen Bharat National Museum and ASI/State Archaeology preserve epigraphic and cultural heritage." if not is_kannada else "<b>ವಸ್ತುಸಂಗ್ರಹಾಲಯ ಮತ್ತು ಪರಂಪರೆ ಸಂರಕ್ಷಣೆ:</b> ಯುಗೇ ಯುಗೀನ್ ಭಾರತ್ ರಾಷ್ಟ್ರೀಯ ವಸ್ತುಸಂಗ್ರಹಾಲಯ ಮತ್ತು ASI ಸಂರಕ್ಷಣಾ ಕಾರ್ಯ."
            ]
            exam_angle_en = "Prelims: Chronology of 1824 Kittur uprising, leaders, and museum location/theme. Mains (GS-I): Preserving regional freedom movement memory. Keywords: Kittur 1824, Heritage."
            exam_angle_kn = "ಪ್ರಿಲಿಮ್ಸ್: 1824ರ ಕಿತ್ತೂರು ಹೋರಾಟದ ಕಾಲಾನುಕ್ರಮ ಮತ್ತು ನಾಯಕರು. ಮೇನ್ಸ್ (GS-I): ಪ್ರಾದೇಶಿಕ ಸ್ವಾತಂತ್ರ್ಯ ಹೋರಾಟದ ಪರಂಪರೆ."
        elif has(combined, ["kpsc", "upsc", "pmla", "money laundering", "enforcement directorate"]):
            subject = "Public Service Commissions & PMLA" if not is_kannada else "ಲೋಕಸೇವಾ ಆಯೋಗ ಮತ್ತು PMLA"
            static = [
                "<b>Articles 315–323:</b> Constitutional provisions for UPSC and State PSCs (Art 316 appointment, Art 317 removal)." if not is_kannada else "<b>ವಿಧಿ 315–323:</b> ಯುಪಿಎಸ್‌ಸಿ ಮತ್ತು ರಾಜ್ಯ ಲೋಕಸೇವಾ ಆಯೋಗಗಳ ಸಾಂವಿಧಾನಿಕ ನಿಯಮಗಳು (ವಿಧಿ 316 ನೇಮಕಾತಿ, ವಿಧಿ 317 ವಜಾ).",
                "<b>PMLA 2002:</b> Empowers the Enforcement Directorate (ED) to attach proceeds of crime." if not is_kannada else "<b>PMLA ಕಾಯ್ದೆ 2002:</b> ಅಕ್ರಮ ಆಸ್ತಿ ಮುಟ್ಟುಗೋಲು ಹಾಕಿಕೊಳ್ಳಲು ಜಾರಿ ನಿರ್ದೇಶನಾಲಯಕ್ಕೆ (ED) ಅಧಿಕಾರ."
            ]
            trap = "State PSC Chairpersons/Members are appointed by the Governor (Art 316), but can ONLY be removed by the President (Art 317)." if not is_kannada else "ರಾಜ್ಯ ಲೋಕಸೇವಾ ಆಯೋಗದ ಸದಸ್ಯರನ್ನು ರಾಜ್ಯಪಾಲರು ನೇಮಿಸಿದರೂ (ವಿಧಿ 316), ವಜಾಗೊಳಿಸುವ ಅಧಿಕಾರ ರಾಷ್ಟ್ರಪತಿಗಳಿಗೆ ಮಾತ್ರ (ವಿಧಿ 317)."
            exam_angle_en = "Prelims: Art 316 (appointment) vs Art 317 (removal); PMLA Sec 45 twin bail conditions. Keywords: Art 316, Art 317, PMLA."
            exam_angle_kn = "ಪ್ರಿಲಿಮ್ಸ್: ವಿಧಿ 316 (ನೇಮಕಾತಿ) ಮತ್ತು ವಿಧಿ 317 (ವಜಾ ಅಧಿಕಾರ)."
        elif has(combined, ["israel", "gaza", "ukraine", "russia", "china", "ndaa", "bilateral", "summit", "treaty", "mea", "united nations", "wto", "imf", "pakistan", "diplomacy", "foreign"]):
            subject = "International Relations & Diplomacy" if not is_kannada else "ಅಂತರರಾಷ್ಟ್ರೀಯ ಸಂಬಂಧಗಳು ಮತ್ತು ರಾಜತಾಂತ್ರಿಕತೆ"
            static = [
                "<b>India’s Foreign Policy:</b> Guided by strategic autonomy, neighbourhood-first outreach, and multilateral engagement." if not is_kannada else "<b>ಭಾರತದ ವಿದೇಶಾಂಗ ನೀತಿ:</b> ಕಾರ್ಯತಂತ್ರದ ಸ್ವಾಯತ್ತತೆ ಮತ್ತು ಬಹುಪಕ್ಷೀಯ ಸಹಕಾರ.",
                "<b>Strategic & Defence Partnerships:</b> Bilateral defence frameworks (e.g., US NDAA waivers/QUAD) and West Asia energy/diaspora security." if not is_kannada else "<b>ಕಾರ್ಯತಂತ್ರ ಮತ್ತು ರಕ್ಷಣಾ ಸಹಭಾಗಿತ್ವ:</b> ದ್ವಿಪಕ್ಷೀಯ ರಕ್ಷಣಾ ಒಪ್ಪಂದಗಳು ಮತ್ತು ಪಶ್ಚಿಮ ಏಷ್ಯಾ ಇಂಧನ ಭದ್ರತೆ."
            ]
            exam_angle_en = "Prelims: Map locations, straits, and bilateral groupings (QUAD/I2U2/BRICS). Mains (GS-II): Impact on India's strategic & energy interests. Keywords: Strategic Autonomy, NDAA, West Asia."
            exam_angle_kn = "ಪ್ರಿಲಿಮ್ಸ್: ಸುದ್ದಿಯಲ್ಲಿರುವ ದೇಶಗಳು ಮತ್ತು ಭೌಗೋಳಿಕ ಸ್ಥಳಗಳು. ಮೇನ್ಸ್ (GS-II): ಭಾರತದ ಕಾರ್ಯತಂತ್ರದ ಹಿತಾಸಕ್ತಿ."
        else:
            subject = gs_group
            exam_angle_en = f"Prelims & Mains ({gs_group}): Track the core policy decision, implementing authority, and measurable outcome."
            exam_angle_kn = f"ಪರೀಕ್ಷಾ ದೃಷ್ಟಿಕೋನ ({gs_group}): ಪ್ರಮುಖ ನೀತಿ ನಿರ್ಧಾರ, ಜಾರಿ ಸಂಸ್ಥೆ ಮತ್ತು ಫಲಿತಾಂಶದ ಮೇಲೆ ಗಮನಹರಿಸಿ."

        raw_summary = self._trim_cleanly(summary, 950) if summary else f"Key current affairs development under {subject}."

        if is_kannada:
            kn_title = self._translate_to_kannada(title)
            kn_summary = self._translate_to_kannada(raw_summary)
            kn_bullets = self._split_into_bullets(kn_summary, max_bullets=5)
            return {
                "title": kn_title,
                "in_news": kn_summary,
                "in_news_bullets": kn_bullets,
                "static_framework": static,
                "pyq_link": exam_angle_kn,
                "trap": trap,
            }

        en_title = self._translate_to_english(title)
        en_summary = self._translate_to_english(raw_summary)
        bullets_en = self._split_into_bullets(en_summary, max_bullets=5)
        return {
            "title": en_title,
            "in_news": en_summary,
            "in_news_bullets": [self._bold_key_terms(b) for b in bullets_en],
            "static_framework": static,
            "pyq_link": exam_angle_en,
            "trap": trap,
        }

    def _prajavani_fallback(
        self, title: str, summary: str, is_kannada: bool, source: str, gs_group: str = "General Studies"
    ) -> Dict[str, Any]:
        """Rule-based fallback for Prajavani Karnataka cards with 4-block teaching structure."""
        card = self._rule_based_fallback(title, summary, is_kannada, gs_group=gs_group)
        has_karnataka_angle = self._has_any_word(
            f"{title} {summary}",
            ["karnataka", "bengaluru", "bangalore", "kpsc", "cauvery", "kaveri", "mysuru", "kalaburagi",
             "belagavi", "hubballi", "dharwad", "mangaluru", "udupi", "namma metro", "bmrcl", "lokayukta",
             "ಕರ್ನಾಟಕ", "ಬೆಂಗಳೂರು", "ಮೈಸೂರು", "ಕಾವೇರಿ", "ಲೋಕಾಯುಕ್ತ", "ಕೆಪಿಎಸ್‌ಸಿ"]
        )
        state_angle = ""
        if has_karnataka_angle:
            state_angle = (
                "Relevant to Karnataka State Administration, local governance, and state-level KPSC/KAS questions."
                if not is_kannada
                else "ಕರ್ನಾಟಕ ರಾಜ್ಯ ಆಡಳಿತ, ಸ್ಥಳೀಯ ಸಂಸ್ಥೆಗಳು ಮತ್ತು ಕೆಪಿಎಸ್‌ಸಿ (KPSC/KAS) ಪರೀಕ್ಷೆಗಳಿಗೆ ನೇರವಾಗಿ ಸಂಬಂಧಿಸಿದೆ."
            )

        return {
            "title": card["title"],
            "why_in_news": card["in_news"],
            "why_in_news_bullets": card.get("in_news_bullets", []),
            "static_points": card["static_framework"],
            "exam_angle": card["pyq_link"],
            "trap": card["trap"],
            "state_angle": state_angle,
            "source": source
        }

    def _to_kannada_topic(self, topic: str) -> str:
        translations = {
            "Constitutional Safeguards & Law": "ಸಾಂವಿಧಾನಿಕ ರಕ್ಷಣೆಗಳು ಮತ್ತು ಕಾನೂನು",
            "Inter-State Water Dispute Adjudication": "ಅಂತರರಾಜ್ಯ ಜಲ ವಿವಾದಗಳ ಇತ್ಯರ್ಥ",
            "Internal Security & Anti-Terror Laws": "ಆಂತರಿಕ ಭದ್ರತೆ ಮತ್ತು ಭಯೋತ್ಪಾದನಾ ವಿರೋಧಿ ಕಾನೂನುಗಳು",
            "Electoral Reforms": "ಚುನಾವಣಾ ಸುಧಾರಣೆಗಳು",
            "Anti-Corruption & Administrative Ethics": "ಭ್ರಷ್ಟಾಚಾರ ವಿರೋಧಿ ಆಡಳಿತ ಮತ್ತು ನೈತಿಕತೆ"
        }
        return translations.get(topic) or self._translate_to_kannada(topic)
