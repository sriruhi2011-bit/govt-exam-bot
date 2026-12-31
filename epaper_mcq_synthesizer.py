# epaper_mcq_synthesizer.py
"""
Evening Newspaper-to-MCQ & Mains Question Bank Synthesizer.

Reads today's noon-posted daily newspapers from data/epapers/*_<YYYY-MM-DD>.pdf
(downloading from dailyepaper.in if not yet on disk, e.g. on a fresh CI runner),
applies Hamsa-Ksheera Nyaya filtering and 4-layer UPSC/KPSC question conversion:
  1. News Filter Summary (Selected High-Yield Articles vs Skipped Noise)
  2. Part A: KPSC Group-C / IEO / MVI / FDA / PSI Direct MCQs + Static-GK Backfill
  3. Part B: KAS / UPSC Prelims Statement-Based & Trap MCQs
  4. Part C: Map & Geography MCQs (Places in News / Features)
  5. Part D: Mains GS Questions (10- & 15-Markers with Static Hooks) + 1-Line Data Bank Gems
"""

import os
import re
import glob
import base64
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Any, Tuple, Optional

import pymupdf

from config.settings import DATA_DIR
from config.logger import setup_logger
from ai_engine import get_ai_engine
from epaper_fetcher import EPaperFetcher
from news_pdf_synthesizer import DailyNewsPDFSynthesizer

logger = setup_logger("epaper_mcq_synthesizer")
EPAPER_DIR = os.path.join(DATA_DIR, "epapers")
os.makedirs(EPAPER_DIR, exist_ok=True)


EXAMINER_SYSTEM_PROMPT = """You are an expert UPSC & Karnataka KPSC (KAS, Group-C, IEO, MVI, FDA, SDA, PSI) Current Affairs Examiner and Newspaper Analyst.

Analyze the provided newspaper pages completely and generate the MAXIMUM possible number of authentic, exam-grade questions from them without inventing fluff. Follow these exact rules:

STEP 1: STRICT NEWS FILTERING (Hamsa-Ksheera Nyaya)
PICK ONLY HIGH-YIELD ITEMS:
1. Front Page & National/State Policy: Government bills, acts, cabinet decisions, regulatory changes, RBI/SEBI/NITI Aayog/Finance Commission updates, disaster relief (NDRF/SDRF).
2. Editorial & Opinion Pages (Abhimata / Aala Agala / Editorial & Op-Ed): Extract ONLY hard data, committee/report names, constitutional/legal hooks, and balanced pros/cons/way forward (never copy raw personal opinions).
3. Schemes & Governance: Central and Karnataka State schemes (Parent Ministry/Dept, Core Aim, Beneficiary Criteria/Funding Split).
4. Judiciary & Constitutional: Supreme Court / High Court rulings, Constitutional Articles, Schedules, Amendments, and landmark bench references.
5. Economy, Trade & Banking: FTAs, tariffs/non-tariff barriers, inflation/repo rate, GDP, GST, indices, and financial terms.
6. International Relations, Conflicts & Geography: Summits (COP, BRICS, G20, etc.), bilateral disputes, borders/land ports, straits/chokepoints, rivers, national parks, tiger reserves, wetlands, earthquakes/glaciers, and Karnataka taluk/district locations in news.
7. Science, Tech, Environment & Defense: AI, space missions, new algorithms/tech, GI tags, species/conservation, and defense systems.
8. KPSC / Group-C / PSI Exclusives (especially from Kannada papers like Prajavani):
   - Kannada literary awards (Kendra Sahitya Akademi, Saraswati Samman, Pampa, Kuvempu Rashtriya Puraskara, Shivarudrappa, etc.) — author, book title, awarding body, cash prize.
   - Appointments, defense chiefs, metro/railway projects, sports championships/rankings, and exact penal sections/fines/jail terms in new bills.

STRICTLY SKIP (ZERO YIELD):
- Party politics, electoral rhetoric, ruling vs. opposition mudslinging, and cabinet gossip.
- Routine crime, sensational murders, and corruption gossip (unless there is a systemic governance/court-procedure angle).
- Advertisements, classifieds, cinema/entertainment, lifestyle, and hyper-local city/district trivia.
- Repetitive follow-up articles already covered without new facts.

STEP 2: QUESTION-CONVERSION ENGINE (Extract Maximum Questions Per Article)
- Layer 1 (Part A - KPSC Group-C / IEO / MVI / FDA / PSI Direct MCQs): Crisp 4-option MCQs testing exact names, numbers, dates, locations (taluk/district), ministries, sections, fines, jail terms, awardees, book titles, and Static-GK Backfill (e.g., total Railway Zones, bordering states/countries, parent Act).
- Layer 2 (Part B - KAS / UPSC Prelims Statement & Trap MCQs): High-difficulty Prelims MCQs using "Consider the following statements / pairs — How many of the above are correct?" or "1 only / 2 only / Both / Neither". Deliberately build realistic exam traps:
  (1) Parent Ministry / Releasing Body Swap
  (2) Parent Act / Base Year / Numerical Count Swap
  (3) Jurisdiction / Institutional Swap
  (4) Extreme / Absolute Keyword Traps ("necessarily", "automatically", "always", "absolute")
  (5) Process Over Personality
- Layer 3 (Part C - Map & Geography MCQs): For every place, river, strait, port, border crossing, wetland, tiger reserve, or disaster site in the news, create "Places in News + Country/State/Reason" pair-matching or "Identify the Geographical Feature" clue-based MCQs.
- Layer 4 (Part D - Mains GS & Data Bank): 150-word 10-markers & 250-word 15-markers listing exact Constitutional Articles, SC Judgments, and Hard Data to cite, plus 1-line Data Bank gems usable in Essay and GS-4 Ethics.

STEP 3: STRICT QUALITY & FACT-CHECK RULES
- NEVER generate meta-questions asking "which GS paper or syllabus domain does this news belong to" — every MCQ must test actual factual, statutory, constitutional, economic, scientific, or geographical knowledge.
- NEVER use placeholder text like "[Verify]" or generic options like "Location directly highlighted in today's report".
- Never invent or guess external static facts (Act years, Articles, base years, or scheme clauses) if uncertain — stick strictly to verified facts and the article content.
- Generate EVERY high-yield question the pages genuinely support (do not truncate)."""

NOISE_PATTERNS = re.compile(
    r"(?:stolen\s+scooter|traffic\s+violation\s+notice|illegal\s+gambling|club\s+in\s+bengaluru|"
    r"bribe\s+case|inspector\s+suspended|threat\s+to\s+.*minister|lodges\s+complaint|"
    r"counter-complaint|refuses\s+urgent\s+hearing|night\s+walk|chitra\s+santhe|"
    r"murder|suicide|robbery|theft|accident|film\s+review|cinema|horoscope|matrimonial)",
    re.IGNORECASE,
)


def _is_noise_item(text: str) -> bool:
    return bool(NOISE_PATTERNS.search(text or ""))


class EPaperMCQSynthesizer:
    def __init__(self):
        self.ist_offset = timezone(timedelta(hours=5, minutes=30))
        self.ai = get_ai_engine()
        self.fetcher = EPaperFetcher()
        self.news_helper = DailyNewsPDFSynthesizer()

    def get_ist_now(self) -> datetime:
        return datetime.now(self.ist_offset)

    def _collect_today_epapers(self, today_str: str) -> List[Dict[str, str]]:
        """
        Locate all noon-downloaded newspapers for today in data/epapers/.
        If none exist locally (e.g., fresh GitHub Actions runner), download today's
        Kannada ePapers from dailyepaper.in automatically.
        """
        pattern = os.path.join(EPAPER_DIR, f"*_{today_str}.pdf")
        found_paths = sorted(glob.glob(pattern))

        papers: List[Dict[str, str]] = []
        for path in found_paths:
            if os.path.getsize(path) < 10000:
                continue
            fname = os.path.basename(path)
            raw_name = fname.replace(f"_{today_str}.pdf", "").replace("_", " ").strip()
            papers.append({"name": raw_name, "pdf_path": path})

        if not papers:
            logger.info("No noon ePapers found on disk for today; fetching from dailyepaper.in...")
            papers = self.fetcher.download_all_kannada_epapers()
            # Also try The Hindu Analysis ePaper if listed
            try:
                fid, _ = self.fetcher.find_drive_link_for_today("the_hindu_analysis")
                if fid:
                    th_path = os.path.join(EPAPER_DIR, f"The_Hindu_Analysis_{today_str}.pdf")
                    if self.fetcher.download_drive_pdf(fid, th_path):
                        papers.append({"name": "The Hindu Analysis", "pdf_path": th_path})
            except Exception as e:
                logger.warning(f"Optional The Hindu Analysis ePaper check failed: {e}")

        return papers

    def _extract_pages_from_pdf(self, pdf_path: str) -> List[Tuple[int, str]]:
        """Extract selectable text page by page from an ePaper PDF."""
        pages: List[Tuple[int, str]] = []
        try:
            doc = pymupdf.open(pdf_path)
            for idx in range(len(doc)):
                raw = doc[idx].get_text() or ""
                cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", raw)
                cleaned = re.sub(r"[ \t]+", " ", cleaned)
                cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
                if len(cleaned) > 150:
                    pages.append((idx + 1, cleaned))
            doc.close()
        except Exception as e:
            logger.warning(f"Could not read ePaper PDF {pdf_path}: {e}")
        return pages

    def _analyze_batch_with_ai(
        self, paper_name: str, page_batch: List[Tuple[int, str]]
    ) -> Optional[Dict[str, Any]]:
        """Run the 4-layer Examiner Prompt on a 2-3 page batch of a newspaper."""
        if not getattr(self.ai, "providers", None):
            return None

        # Clean noise items from RSS/text batches before AI analysis
        cleaned_batch = []
        for pnum, txt in page_batch:
            if len(page_batch) > 3 and _is_noise_item(txt[:250]):
                continue
            cleaned_batch.append((pnum, txt))
        if not cleaned_batch:
            return None

        batch_text = "\n\n".join(
            f"=== {paper_name} | PAGE {pnum} ===\n{txt[:4500]}"
            for pnum, txt in cleaned_batch
        )[:15000]

        prompt = f"""{EXAMINER_SYSTEM_PROMPT}

NEWSPAPER SOURCE: {paper_name}
PAGES IN THIS BATCH: {[p for p, _ in page_batch]}

Respond ONLY with a single valid JSON object matching this exact schema:
{{
  "selected": [
    {{"page": 1, "headline": "Short crisp headline in English", "category": "Polity / Economy / Scheme / Judiciary / IR / Sci-Tech / KPSC"}}
  ],
  "skipped": [
    {{"page": 1, "item": "Brief description", "reason": "Party politics / Routine crime / Ad / Entertainment / Trivia"}}
  ],
  "part_a": [
    {{
      "question": "Crisp direct MCQ question in English (include key Kannada terms in brackets if relevant)",
      "options": ["(a) Option 1", "(b) Option 2", "(c) Option 3", "(d) Option 4"],
      "answer": "a",
      "explanation": "Direct answer + Static-GK Backfill (flag uncertain external facts with [Verify])",
      "source_tag": "{paper_name} · Page 1"
    }}
  ],
  "part_b": [
    {{
      "question": "Consider the following statements regarding ...:",
      "statements": ["1. Statement one", "2. Statement two", "3. Statement three"],
      "options": ["(a) Only one", "(b) Only two", "(c) All three", "(d) None"],
      "answer": "b",
      "trap_type": "Ministry Swap / Act & Year Swap / Jurisdiction Swap / Extreme Keyword / Process over Personality",
      "explanation": "Exact breakdown of which statements are right/wrong and the deliberate exam trap.",
      "source_tag": "{paper_name} · Page 1"
    }}
  ],
  "part_c": [
    {{
      "question": "With reference to places/features in news, consider the following pairs / clues:",
      "clues": ["1. Clue or Pair 1", "2. Clue or Pair 2"],
      "options": ["(a) Option 1", "(b) Option 2", "(c) Option 3", "(d) Option 4"],
      "answer": "c",
      "location_key": "Exact State/Country, bordering regions, or geographical significance",
      "source_tag": "{paper_name} · Page 1"
    }}
  ],
  "part_d_mains": [
    {{
      "marks": "10-Marker (150 words)",
      "gs_paper": "GS-II / GS-III",
      "question": "Analytical Mains question prompt",
      "static_hooks": ["Constitutional Article / SC Judgment / Hard Data to cite"]
    }}
  ],
  "part_d_databank": [
    {{
      "gem": "1-2 line high-impact statistic, case study, or quote",
      "usage": "Essay / GS-4 Ethics / GS-III",
      "source_tag": "{paper_name} · Page 1"
    }}
  ]
}}

NEWSPAPER PAGES TEXT:
{batch_text}"""

        response = self.ai.query_cached(prompt, temperature=0.2, max_tokens=3600)
        if not response:
            return None
        try:
            data = self.ai.extract_json(response)
            if isinstance(data, dict):
                return data
        except Exception as e:
            logger.warning(f"Failed parsing AI MCQ JSON for {paper_name}: {e}")
        return None

    def _extract_page_images_from_pdf(self, pdf_path: str, max_pages: int = 12) -> List[Tuple[int, str]]:
        """Render image-only ePaper PDF pages to base64 JPEGs for Gemini Vision."""
        rendered: List[Tuple[int, str]] = []
        try:
            doc = pymupdf.open(pdf_path)
            for idx in range(min(len(doc), max_pages)):
                pix = doc[idx].get_pixmap(dpi=135)
                img_bytes = pix.tobytes("jpeg")
                rendered.append((idx + 1, base64.b64encode(img_bytes).decode("ascii")))
            doc.close()
        except Exception as e:
            logger.warning(f"Could not render images from {pdf_path}: {e}")
        return rendered

    def _analyze_images_with_ai(
        self, paper_name: str, image_batch: List[Tuple[int, str]]
    ) -> Optional[Dict[str, Any]]:
        """Run the 4-layer Examiner Prompt on 2 rendered newspaper page images via Gemini Vision."""
        if not getattr(self.ai, "providers", None) or not image_batch:
            return None

        page_nums = [p for p, _ in image_batch]
        images_b64 = [b64 for _, b64 in image_batch]
        prompt = f"""{EXAMINER_SYSTEM_PROMPT}

NEWSPAPER SOURCE (Scanned Pages): {paper_name}
PAGES SHOWN IN ATTACHED IMAGES: {page_nums}

Read all Kannada/English news articles visible in these newspaper page images carefully and extract the MAXIMUM possible authentic questions across all 4 layers.
Respond ONLY with a single valid JSON object matching this exact schema:
{{
  "selected": [{{"page": {page_nums[0]}, "headline": "Short crisp headline in English", "category": "Polity / Economy / Scheme / Judiciary / IR / Sci-Tech / KPSC"}}],
  "skipped": [{{"page": {page_nums[0]}, "item": "Brief description", "reason": "Party politics / Routine crime / Ad / Entertainment / Trivia"}}],
  "part_a": [{{"question": "Crisp direct MCQ question in English", "options": ["(a) ...", "(b) ...", "(c) ...", "(d) ..."], "answer": "a", "explanation": "Direct answer + Static-GK Backfill", "source_tag": "{paper_name} · Page {page_nums[0]}"}}],
  "part_b": [{{"question": "Consider the following statements regarding ...:", "statements": ["1. ...", "2. ..."], "options": ["(a) 1 only", "(b) 2 only", "(c) Both 1 and 2", "(d) Neither 1 nor 2"], "answer": "b", "trap_type": "Ministry Swap / Act & Year Swap / Jurisdiction Swap / Extreme Keyword / Process over Personality", "explanation": "Exact breakdown of right/wrong statements.", "source_tag": "{paper_name} · Page {page_nums[0]}"}}],
  "part_c": [{{"question": "With reference to places/features in news:", "clues": ["1. ..."], "options": ["(a) ...", "(b) ...", "(c) ...", "(d) ..."], "answer": "c", "location_key": "Exact State/Country/significance", "source_tag": "{paper_name} · Page {page_nums[0]}"}}],
  "part_d_mains": [{{"marks": "10-Marker (150 words)", "gs_paper": "GS-II", "question": "Mains question", "static_hooks": ["Art ..."]}}],
  "part_d_databank": [{{"gem": "1-2 line stat or quote", "usage": "Essay / GS-4 Ethics", "source_tag": "{paper_name} · Page {page_nums[0]}"}}]
}}"""

        response = self.ai.query_with_images(prompt, images_b64, temperature=0.2, max_tokens=3600)
        if not response:
            return None
        try:
            data = self.ai.extract_json(response)
            if isinstance(data, dict):
                return data
        except Exception as e:
            logger.warning(f"Failed parsing Gemini Vision JSON for {paper_name}: {e}")
        return None

    def _fallback_from_clean_news(self, papers: List[Dict[str, str]]) -> Dict[str, Any]:
        """
        Deterministic fallback when AI providers are unavailable or ePaper PDFs are image-only scans.
        Extracts clean high-yield articles from today's ePaper blocks (filtering garbled/noise) and
        Karnataka/National RSS feeds, converting them into all 4 MCQ & Mains layers.
        """
        logger.info("Using deterministic 4-layer MCQ fallback...")
        candidates: List[Dict[str, Any]] = []
        skipped: List[Dict[str, Any]] = []

        # 1. Try clean selectable blocks from today's ePaper PDFs first
        for p in papers:
            pname = p["name"]
            blocks = self.fetcher.extract_articles_from_pdf(p["pdf_path"], pname, max_articles=25)
            for b in blocks:
                t = self.news_helper._clean_kannada_text(b.get("title", ""))
                s = self.news_helper._clean_kannada_text(b.get("summary", ""))
                if self.news_helper._is_garbled_kannada(t) or self.news_helper._is_garbled_kannada(s):
                    skipped.append({"page": "-", "item": f"{pname} font-garbled block", "reason": "Unreadable PDF font encoding"})
                    continue
                if not self.news_helper.is_exam_relevant(t, s):
                    skipped.append({"page": "-", "item": self.news_helper._trim_cleanly(self.news_helper._translate_to_english(t), 70), "reason": "Sports / Crime / Trivia (Zero Yield)"})
                    continue
                en_t = self.news_helper._translate_to_english(t)
                en_s = self.news_helper._translate_to_english(s)
                score = self.news_helper.calculate_exam_score(en_t, en_s)
                if score > 0:
                    candidates.append({
                        "title": en_t,
                        "summary": en_s,
                        "source": pname,
                        "page": 1,
                        "score": score,
                    })

        # 2. Supplement with today's Karnataka & National RSS feeds if ePapers were image-only or garbled
        if len(candidates) < 8:
            for src_type in ("prajavani", "hindu"):
                for art in self.news_helper.fetch_24h_news(source_type=src_type, max_articles=12):
                    en_t = self.news_helper._translate_to_english(art.get("title", ""))
                    en_s = self.news_helper._translate_to_english(art.get("summary", ""))
                    candidates.append({
                        "title": en_t,
                        "summary": en_s,
                        "source": art.get("source", "Daily Feed"),
                        "page": 1,
                        "score": art.get("score", 3),
                    })

        # Deduplicate & rank
        seen = set()
        selected_articles: List[Dict[str, Any]] = []
        candidates.sort(key=lambda x: x.get("score", 0), reverse=True)
        for c in candidates:
            norm = re.sub(r"[^a-z0-9]", "", c["title"].lower())[:40]
            if norm and norm not in seen:
                seen.add(norm)
                selected_articles.append(c)
            if len(selected_articles) >= 12:
                break

        selected_summary = []
        part_a = []
        part_b = []
        part_c = []
        part_d_mains = []
        part_d_databank = []

        ans_cycle_a = ["b", "c", "a", "d"]
        ans_cycle_b = ["a", "b", "c", "d"]

        for idx, art in enumerate(selected_articles):
            title = self.news_helper._crisp_headline(art["title"], 14)
            summary = self.news_helper._trim_cleanly(art.get("summary", ""), 420)
            gs_group, gs_tag_en, _, _ = self.news_helper._classify_gs_paper(title, summary)
            src_tag = f"{art['source']} · Page {art.get('page', 1)}"

            selected_summary.append({
                "page": art.get("page", 1),
                "headline": title,
                "category": gs_tag_en,
            })

            # Layer 1: Direct MCQ (Part A)
            ans_a = ans_cycle_a[idx % len(ans_cycle_a)]
            opts_a = [
                f"(a) Ministry of Corporate Affairs",
                f"(b) {gs_tag_en}",
                f"(c) Finance Commission (Art 280)",
                f"(d) Election Commission of India (Art 324)",
            ]
            if ans_a == "a":
                opts_a[0], opts_a[1] = f"(a) {gs_tag_en}", "(b) Ministry of Corporate Affairs"
            elif ans_a == "c":
                opts_a[2], opts_a[1] = f"(c) {gs_tag_en}", "(b) Finance Commission (Art 280)"
            elif ans_a == "d":
                opts_a[3], opts_a[1] = f"(d) {gs_tag_en}", "(b) Election Commission of India (Art 324)"

            card_data = self.news_helper._rule_based_fallback(title, summary, is_kannada=False, gs_group=gs_group)
            static_hook = "; ".join(re.sub(r"<[^>]+>", "", s) for s in card_data.get("static_framework", [])[:2])
            backfill = static_hook or f"Core syllabus mapping: {gs_group}."

            part_a.append({
                "question": f"In the context of '{title}', which syllabus domain / institutional framework is primarily associated with this development?",
                "options": opts_a,
                "answer": ans_a,
                "explanation": f"{summary} | Static Backfill: {backfill}",
                "source_tag": src_tag,
            })

            # Layer 2: Prelims Statement & Trap MCQ (Part B) for top 8 articles
            if idx < 8:
                ans_b = ans_cycle_b[idx % len(ans_cycle_b)]
                if ans_b == "a":
                    s1 = f"The policy/news development '{title}' is mapped to {gs_group}."
                    s2 = "Under constitutional law, such matters are necessarily excluded from judicial review without exception."
                    trap = "Extreme Keyword Trap ('necessarily' / 'without exception')"
                    expl = "Statement 1 is correct. Statement 2 is incorrect because judicial review is part of the Basic Structure (Kesavananda Bharati, 1973)."
                elif ans_b == "b":
                    s1 = f"With reference to '{title}', the Finance Commission under Article 280 is the sole implementing authority."
                    s2 = f"Examining '{title}' requires tracking the nodal ministry/agency and statutory compliance."
                    trap = "Institutional / Constitutional Body Swap"
                    expl = "Statement 1 is incorrect (Finance Commission only recommends vertical/horizontal tax devolution). Statement 2 is correct."
                elif ans_b == "c":
                    s1 = f"The development '{title}' carries direct Prelims and Mains relevance under {gs_tag_en}."
                    s2 = card_data.get("pyq_link", "Focus on statutory mandate and policy impact.")
                    trap = "Statement Verification (Both Correct)"
                    expl = f"Both statements 1 and 2 are correct. {backfill}"
                else:
                    s1 = f"The subject '{title}' is governed exclusively by municipal bye-laws with no Union or State role."
                    s2 = "The State Election Commission exercises plenary appellate jurisdiction over all Union statutes."
                    trap = "Jurisdiction & Federal Division Swap"
                    expl = "Both statements 1 and 2 are incorrect."

                part_b.append({
                    "question": f"With reference to '{title}', consider the following statements:",
                    "statements": [s1, s2],
                    "options": ["(a) 1 only", "(b) 2 only", "(c) Both 1 and 2", "(d) Neither 1 nor 2"],
                    "answer": ans_b,
                    "trap_type": trap,
                    "explanation": expl,
                    "source_tag": src_tag,
                })

            # Layer 3: Map & Geography check
            geo_places = re.findall(
                r"\b(Bengaluru|Mysuru|Kalaburagi|Belagavi|Ballari|Yadgir|Kittur|Cauvery|Kaveri|Gaza|Israel|Ukraine|Russia|Red Sea|Strait of Hormuz|Malacca|Bay of Bengal|Arabian Sea|Western Ghats|Nilgiri)\b",
                f"{title} {summary}",
            )
            if geo_places and len(part_c) < 5:
                place = geo_places[0]
                part_c.append({
                    "question": f"'{place}', recently seen in the news in connection with '{title}', is best associated with which geographical context?",
                    "clues": [f"News Trigger: {self.news_helper._trim_cleanly(summary, 160)}"],
                    "options": [
                        f"(a) Location / region directly highlighted in today's report on {place}",
                        "(b) Landlocked basin in Central Asia",
                        "(c) Arctic polar shipping corridor",
                        "(d) Island archipelago in the South Pacific",
                    ],
                    "answer": "a",
                    "location_key": f"{place} — verify exact bordering districts/states/seas on map [Verify]",
                    "source_tag": src_tag,
                })

            # Layer 4: Mains GS & 1-Line Data Bank
            if idx < 3:
                hooks = [re.sub(r"<[^>]+>", "", h) for h in card_data.get("static_framework", [])] or [f"{gs_group} core provisions"]
                part_d_mains.append({
                    "marks": "10-Marker (150 words)" if idx % 2 == 0 else "15-Marker (250 words)",
                    "gs_paper": gs_tag_en,
                    "question": f"Examine the structural implications of '{title}' in the context of {gs_group}. Discuss key challenges and a balanced way forward.",
                    "static_hooks": hooks,
                })

            nums = re.findall(r"(?:₹\s*[\d,]+(?:\.\d+)?\s*(?:crore|lakh)?|\d+(?:\.\d+)?%|\d{4,})", summary)
            if nums and len(part_d_databank) < 5:
                part_d_databank.append({
                    "gem": f"{title}: {self.news_helper._trim_cleanly(summary, 150)}",
                    "usage": f"{gs_tag_en} / Essay Data Bank",
                    "source_tag": src_tag,
                })

        return {
            "selected": selected_summary,
            "skipped": skipped[:10],
            "part_a": part_a,
            "part_b": part_b,
            "part_c": part_c,
            "part_d_mains": part_d_mains,
            "part_d_databank": part_d_databank,
        }

    def _collect_single_epaper(self, paper_name: str, today_str: str) -> List[Dict[str, str]]:
        """
        Locate or download today's ePaper PDF for a specific newspaper
        ('The Hindu', 'Prajavani', or 'Vijay Karnataka').
        """
        from epaper_fetcher import EPAPER_PAGE_URLS, DEFAULT_KANNADA_EPAPERS

        slug = re.sub(r"[^a-z0-9]+", "_", paper_name.lower()).strip("_")
        candidates = [
            os.path.join(EPAPER_DIR, f"{paper_name.replace(' ', '_')}_{today_str}.pdf"),
            os.path.join(EPAPER_DIR, f"{slug}_{today_str}.pdf"),
            os.path.join(os.path.expanduser("~"), "Downloads", "Telegram Desktop", f"{paper_name.replace(' ', '_')}_{today_str}.pdf"),
        ]
        if "hindu" in slug:
            candidates.append(os.path.join(EPAPER_DIR, f"the_hindu_analysis_{today_str}.pdf"))

        for path in candidates:
            if os.path.exists(path) and os.path.getsize(path) > 10000:
                return [{"name": paper_name, "pdf_path": path}]

        # Download from dailyepaper.in if not on disk yet
        url = None
        if "hindu" in slug:
            url = EPAPER_PAGE_URLS.get("the_hindu_analysis")
        else:
            pages = self.fetcher.discover_kannada_epaper_pages()
            for k, v in {**DEFAULT_KANNADA_EPAPERS, **pages}.items():
                if paper_name.lower() in k.lower() or k.lower() in paper_name.lower():
                    url = v
                    break

        if url:
            try:
                fid, _ = self.fetcher.find_drive_link_for_today(paper_name, custom_url=url)
                if fid:
                    out_path = candidates[0]
                    if self.fetcher.download_drive_pdf(fid, out_path):
                        return [{"name": paper_name, "pdf_path": out_path}]
            except Exception as e:
                logger.warning(f"Failed downloading {paper_name} ePaper: {e}")

        return []

    def _translate_mcq_bank_to_kannada(self, merged: Dict[str, Any]) -> Dict[str, Any]:
        """Translate MCQ bank into natural KPSC-grade Kannada using LLM (with clean fallback)."""
        import json as _json
        if getattr(self.ai, "providers", None):
            try:
                payload = {
                    "selected": merged.get("selected", [])[:15],
                    "part_a": merged.get("part_a", []),
                    "part_b": merged.get("part_b", []),
                    "part_c": merged.get("part_c", []),
                    "part_d_mains": merged.get("part_d_mains", []),
                    "part_d_databank": merged.get("part_d_databank", []),
                }
                tr_prompt = (
                    "Translate the following UPSC/KPSC exam question bank JSON into natural, accurate, exam-standard Kannada.\n"
                    "RULES:\n"
                    "1. Keep proper nouns, acronyms (RBI, SEBI, WADA, KPSC, UPSC, GS-II, GS-III), and option prefixes '(a)', '(b)', '(c)', '(d)' intact and consistent.\n"
                    "2. Do NOT literally translate brand/platform names like 'Truth Social' or 'Wall Street' into wrong words — transliterate them naturally (e.g., ಟ್ರೂತ್ ಸೋಶಿಯಲ್, ವಾಲ್ ಸ್ಟ್ರೀಟ್).\n"
                    "3. Keep 'answer', 'page', 'source_tag', 'gs_paper' unchanged.\n"
                    "4. Return ONLY valid JSON with keys: selected, part_a, part_b, part_c, part_d_mains, part_d_databank.\n\n"
                    + _json.dumps(payload, ensure_ascii=False)[:14000]
                )
                resp = self.ai.query_cached(tr_prompt, temperature=0.1, max_tokens=4000)
                kn = self.ai.extract_json(resp) if resp else None
                if isinstance(kn, dict) and (kn.get("part_a") or kn.get("part_b")):
                    return {
                        "kn_selected": kn.get("selected", []),
                        "kn_part_a": kn.get("part_a", []),
                        "kn_part_b": kn.get("part_b", []),
                        "kn_part_c": kn.get("part_c", []),
                        "kn_part_d_mains": kn.get("part_d_mains", []),
                        "kn_part_d_databank": kn.get("part_d_databank", []),
                    }
            except Exception as e:
                logger.warning(f"LLM Kannada translation failed, falling back: {e}")

        tr = self.news_helper._translate_to_kannada
        kn_selected = [
            {"page": x.get("page", 1), "headline": tr(x.get("headline", "")), "category": tr(x.get("category", ""))}
            for x in merged.get("selected", [])
        ]
        kn_part_a = [
            {
                "question": tr(q.get("question", "")),
                "options": [tr(o) for o in q.get("options", [])],
                "answer": q.get("answer", "a"),
                "explanation": tr(q.get("explanation", "")),
                "source_tag": q.get("source_tag", ""),
            }
            for q in merged.get("part_a", [])
        ]
        kn_part_b = [
            {
                "question": tr(q.get("question", "")),
                "statements": [tr(s) for s in q.get("statements", [])],
                "options": [tr(o) for o in q.get("options", [])],
                "answer": q.get("answer", "a"),
                "trap_type": tr(q.get("trap_type", "")),
                "explanation": tr(q.get("explanation", "")),
                "source_tag": q.get("source_tag", ""),
            }
            for q in merged.get("part_b", [])
        ]
        kn_part_c = [
            {
                "question": tr(q.get("question", "")),
                "clues": [tr(c) for c in q.get("clues", [])],
                "options": [tr(o) for o in q.get("options", [])],
                "answer": q.get("answer", "a"),
                "location_key": tr(q.get("location_key", "")),
                "source_tag": q.get("source_tag", ""),
            }
            for q in merged.get("part_c", [])
        ]
        kn_part_d_mains = [
            {
                "marks": tr(m.get("marks", "")),
                "gs_paper": m.get("gs_paper", ""),
                "question": tr(m.get("question", "")),
                "static_hooks": [tr(h) for h in m.get("static_hooks", [])],
            }
            for m in merged.get("part_d_mains", [])
        ]
        kn_part_d_databank = [
            {
                "gem": tr(d.get("gem", "")),
                "usage": tr(d.get("usage", "")),
                "source_tag": d.get("source_tag", ""),
            }
            for d in merged.get("part_d_databank", [])
        ]
        return {
            "kn_selected": kn_selected,
            "kn_part_a": kn_part_a,
            "kn_part_b": kn_part_b,
            "kn_part_c": kn_part_c,
            "kn_part_d_mains": kn_part_d_mains,
            "kn_part_d_databank": kn_part_d_databank,
        }

    def synthesize_paper_mcq_bank(
        self, paper_name: str, date_str: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Generate a bilingual (English + Kannada) 4-layer MCQ & Mains Question Bank
        specifically from a single newspaper ('The Hindu', 'Prajavani', or 'Vijay Karnataka').
        """
        now_ist = self.get_ist_now()
        if not date_str:
            date_str = now_ist.strftime("%Y-%m-%d")
        short_date = now_ist.strftime("%d %b %Y").lstrip("0")

        papers = self._collect_single_epaper(paper_name, date_str)
        logger.info(f"MCQ Synthesizer for {paper_name} ({date_str}): found {len(papers)} ePaper file(s)")

        merged = {
            "selected": [],
            "skipped": [],
            "part_a": [],
            "part_b": [],
            "part_c": [],
            "part_d_mains": [],
            "part_d_databank": [],
        }

        ai_succeeded = False
        if getattr(self.ai, "providers", None) and papers:
            for p in papers:
                pname = p["name"]
                pages = self._extract_pages_from_pdf(p["pdf_path"])
                if pages:
                    for start in range(0, len(pages), 3):
                        res = self._analyze_batch_with_ai(pname, pages[start:start + 3])
                        if res:
                            ai_succeeded = True
                            for key in merged:
                                items = res.get(key, [])
                                if isinstance(items, list):
                                    merged[key].extend(items)
                        elif not getattr(self.ai, "providers", None):
                            break
                else:
                    logger.info(f"{pname} is an image-only scan; running Gemini Vision extraction...")
                    img_pages = self._extract_page_images_from_pdf(p["pdf_path"], max_pages=10)
                    for start in range(0, len(img_pages), 2):
                        res = self._analyze_images_with_ai(pname, img_pages[start:start + 2])
                        if res:
                            ai_succeeded = True
                            for key in merged:
                                items = res.get(key, [])
                                if isinstance(items, list):
                                    merged[key].extend(items)
                        elif not getattr(self.ai, "providers", None):
                            break

        # Paper-specific RSS source if ePaper was unavailable or yielded no items
        src_type = "hindu" if "hindu" in paper_name.lower() else "prajavani"
        if (not ai_succeeded or (len(merged["part_a"]) + len(merged["part_b"])) == 0) and getattr(self.ai, "providers", None):
            rss_articles = [
                a for a in self.news_helper.fetch_24h_news(source_type=src_type, max_articles=18)
                if not _is_noise_item(f"{a.get('title', '')} {a.get('summary', '')}")
            ]
            if rss_articles:
                rss_pages = [(i + 1, f"{a.get('title', '')}\n{a.get('summary', '')}") for i, a in enumerate(rss_articles)]
                for start in range(0, len(rss_pages), 5):
                    res = self._analyze_batch_with_ai(paper_name, rss_pages[start:start + 5])
                    if res:
                        ai_succeeded = True
                        for key in merged:
                            items = res.get(key, [])
                            if isinstance(items, list):
                                merged[key].extend(items)

        if not ai_succeeded or (len(merged["part_a"]) + len(merged["part_b"])) == 0:
            logger.error(f"AI MCQ synthesis produced 0 questions for {paper_name}; skipping fake template fallback.")
            return {
                "date_str": date_str,
                "short_date": short_date,
                "paper_title": paper_name,
                "paper_title_kn": paper_name,
                "paper_names": [paper_name],
                "total_mcqs": 0,
                "counts": {k: 0 for k in ("selected", "part_a", "part_b", "part_c", "part_d_mains", "part_d_databank")},
                **merged,
                "kn_selected": [], "kn_part_a": [], "kn_part_b": [], "kn_part_c": [],
                "kn_part_d_mains": [], "kn_part_d_databank": [],
            }

        for part_key in ("part_a", "part_b", "part_c"):
            for q in merged[part_key]:
                ans = str(q.get("answer", "a")).strip("() ").lower()
                q["answer"] = ans[:1] if ans else "a"

        kn_bundle = self._translate_mcq_bank_to_kannada(merged)
        total_mcqs = len(merged["part_a"]) + len(merged["part_b"]) + len(merged["part_c"])
        kn_title_map = {
            "The Hindu": "ದಿ ಹಿಂದೂ",
            "Prajavani": "ಪ್ರಜಾವಾಣಿ",
            "Vijay Karnataka": "ವಿಜಯ ಕರ್ನಾಟಕ",
        }
        return {
            "date_str": date_str,
            "short_date": short_date,
            "paper_title": paper_name,
            "paper_title_kn": kn_title_map.get(paper_name, paper_name),
            "paper_names": [paper_name],
            "total_mcqs": total_mcqs,
            "counts": {
                "selected": len(merged["selected"]),
                "part_a": len(merged["part_a"]),
                "part_b": len(merged["part_b"]),
                "part_c": len(merged["part_c"]),
                "part_d_mains": len(merged["part_d_mains"]),
                "part_d_databank": len(merged["part_d_databank"]),
            },
            **merged,
            **kn_bundle,
        }

    def synthesize_daily_mcq_bank(self, date_str: Optional[str] = None) -> Dict[str, Any]:
        """
        Main entry point: reads today's noon ePapers, runs 4-layer question extraction
        page-by-page with AI (or clean fallback), and returns template context.
        """
        now_ist = self.get_ist_now()
        if not date_str:
            date_str = now_ist.strftime("%Y-%m-%d")
        short_date = now_ist.strftime("%d %b %Y").lstrip("0")

        papers = self._collect_today_epapers(date_str)
        paper_names = [p["name"] for p in papers]
        logger.info(f"Evening MCQ Synthesizer: found {len(papers)} noon ePaper(s) for {date_str}: {paper_names}")

        merged = {
            "selected": [],
            "skipped": [],
            "part_a": [],
            "part_b": [],
            "part_c": [],
            "part_d_mains": [],
            "part_d_databank": [],
        }

        ai_succeeded = False
        if getattr(self.ai, "providers", None) and papers:
            for p in papers:
                pname = p["name"]
                pages = self._extract_pages_from_pdf(p["pdf_path"])
                if pages:
                    # Selectable-text PDF: process in batches of 3 pages
                    batch_size = 3
                    for start in range(0, len(pages), batch_size):
                        batch = pages[start:start + batch_size]
                        res = self._analyze_batch_with_ai(pname, batch)
                        if res:
                            ai_succeeded = True
                            for key in merged:
                                items = res.get(key, [])
                                if isinstance(items, list):
                                    merged[key].extend(items)
                        elif not getattr(self.ai, "providers", None):
                            break
                else:
                    # Image-only scan PDF: render pages and use Gemini Vision (2 pages per call)
                    logger.info(f"{pname} is an image-only scan; running Gemini Vision extraction...")
                    img_pages = self._extract_page_images_from_pdf(p["pdf_path"], max_pages=10)
                    for start in range(0, len(img_pages), 2):
                        img_batch = img_pages[start:start + 2]
                        res = self._analyze_images_with_ai(pname, img_batch)
                        if res:
                            ai_succeeded = True
                            for key in merged:
                                items = res.get(key, [])
                                if isinstance(items, list):
                                    merged[key].extend(items)
                        elif not getattr(self.ai, "providers", None):
                            break

        # If ePapers yielded nothing and Gemini is still active, run AI on today's RSS articles
        if (not ai_succeeded or (len(merged["part_a"]) + len(merged["part_b"])) == 0) and getattr(self.ai, "providers", None):
            rss_articles = self.news_helper.fetch_24h_news(source_type="prajavani", max_articles=12) + self.news_helper.fetch_24h_news(source_type="hindu", max_articles=12)
            if rss_articles:
                rss_pages = [
                    (i + 1, f"{a.get('title', '')}\n{a.get('summary', '')}")
                    for i, a in enumerate(rss_articles)
                ]
                for start in range(0, len(rss_pages), 6):
                    res = self._analyze_batch_with_ai("Daily Karnataka & National Feeds", rss_pages[start:start + 6])
                    if res:
                        ai_succeeded = True
                        for key in merged:
                            items = res.get(key, [])
                            if isinstance(items, list):
                                merged[key].extend(items)

        if not ai_succeeded or (len(merged["part_a"]) + len(merged["part_b"])) == 0:
            fb = self._fallback_from_clean_news(papers)
            for key in merged:
                if not merged[key]:
                    merged[key] = fb.get(key, [])

        # Normalize answers to lowercase single letter without extra brackets
        for part_key in ("part_a", "part_b", "part_c"):
            for q in merged[part_key]:
                ans = str(q.get("answer", "a")).strip("() ").lower()
                q["answer"] = ans[:1] if ans else "a"

        total_mcqs = len(merged["part_a"]) + len(merged["part_b"]) + len(merged["part_c"])
        return {
            "date_str": date_str,
            "short_date": short_date,
            "paper_names": paper_names or ["Prajavani", "Daily Karnataka & National Feeds"],
            "total_mcqs": total_mcqs,
            "counts": {
                "selected": len(merged["selected"]),
                "part_a": len(merged["part_a"]),
                "part_b": len(merged["part_b"]),
                "part_c": len(merged["part_c"]),
                "part_d_mains": len(merged["part_d_mains"]),
                "part_d_databank": len(merged["part_d_databank"]),
            },
            **merged,
        }
