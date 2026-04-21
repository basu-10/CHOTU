"""
LangChain tools available to the research agent.

Available tools
---------------
web_search         — DuckDuckGo full-text web search with metadata
wiki_search        — Wikipedia single-article lookup
visit_url          — Fetch and parse a web page (text / markdown / json / html)
news_search        — DuckDuckGo news search (time-sensitive / trending topics)
youtube_transcript — Find YouTube videos and fetch their transcripts
arxiv_search       — Search arXiv for scientific papers (abstracts + links)
save_text          — Append research output to a local file
create_slides_ppt  — Build a .pptx slide deck from research findings
create_slides_images — Build PNG slide images from research findings
"""

from __future__ import annotations

import json
import os
import re
import threading
import unicodedata
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import arxiv
import httpx
from bs4 import BeautifulSoup
from duckduckgo_search import DDGS
from langchain_community.tools import WikipediaQueryRun, DuckDuckGoSearchRun
from langchain_community.utilities import WikipediaAPIWrapper
from langchain_core.tools import tool
from youtube_transcript_api import YouTubeTranscriptApi, TranscriptsDisabled, NoTranscriptFound

from app.core.config import get_save_dir, get_tool_settings
from app.core.logger import log as _log
from app.core.notifications import WARNING, notify as _notify


# ── Slide-structuring prompt (dynamic) ────────────────────────────────────────

def _get_slide_schema_prompt(min_slides: int = 5, max_slides: int = 10) -> str:
    content_min = max(1, min_slides - 1)
    content_max = max(1, max_slides - 1)
    return (
        "You are a presentation designer. Your ONLY job is to reorganise and reformat the "
        "provided research text into slides. "
        "DO NOT add any facts, figures, statistics, claims, or content that is not explicitly "
        "present in the research text below. If something was not discussed, leave it out.\n\n"
        "CRITICAL — COMPLETENESS OVER BREVITY:\n"
        "  • Your primary goal is to PRESERVE EVERY data point, fact, example, finding, "
        "statistic, comparison, and discussion point from the research text.\n"
        "  • Never discard information to reduce slide count. Use MORE slides if needed.\n"
        "  • If the content is large, produce more slides — the min/max range is a FLOOR, not a ceiling to rush towards.\n"
        "  • Each slide should be DENSE and DETAILED, not sparse.\n"
        "  • Each bullet may be as long as needed to preserve meaning — do NOT truncate.\n\n"
        "Return ONLY a valid JSON object (no markdown fences, no extra commentary) "
        "using this exact structure:\n\n"
        '{"slides": [\n'
        '  {"layout": "title", "title": "Deck Title", "subtitle": "Short tagline"},\n'
        '  {"layout": "content", "title": "Slide Title", "blocks": [\n'
        '    {"kind": "heading",  "text": "Sub-section label"},\n'
        '    {"kind": "bullet",   "text": "Full detailed point — include all relevant specifics", "level": 1, "bold": false, "italic": false},\n'
        '    {"kind": "bullet",   "text": "Sub-point with full detail preserved", "level": 2, "bold": false, "italic": false},\n'
        '    {"kind": "text",     "text": "Prose sentence or paragraph that preserves full context."},\n'
        '    {"kind": "code",     "text": "example_function()  # code goes here"},\n'
        '    {"kind": "table",    "headers": ["Col A", "Col B"], "rows": [["v1", "v2"]]}\n'
        '  ]}\n'
        ']}\n\n'
        "Layout guidelines:\n"
        "  • First slide MUST be layout 'title' (no blocks field); include a subtitle.\n"
        f"  • Produce at least {min_slides} and ideally up to {max_slides} slides; "
        f"use MORE if the content demands it — {content_min}–{content_max} content slides minimum.\n"
        "  • Group related points onto one slide under a clear title; split when a topic has many sub-points.\n"
        "  • 'heading' blocks label sub-sections within a slide — displayed without a bullet.\n"
        "  • 'bullet' level 1 = main point, level 2 = sub-point. Both may be multi-clause — do NOT strip detail.\n"
        "  • Every distinct data point, metric, example, or finding MUST appear as its own bullet block.\n"
        "  • 'text' blocks for prose context that doesn't naturally list.\n"
        "  • 'code' blocks for commands, code snippets, or technical syntax.\n"
        "  • 'table' blocks for comparisons, feature matrices, or tabular data.\n"
        "  • Set bold/italic where appropriate for emphasis.\n"
        "  • Slide titles ≤ 8 words.\n\n"
        "Research text:\n"
    )

# ── visit_url constants ───────────────────────────────────────────────────────
_URL_FETCH_TIMEOUT = 15
_URL_MAX_CHARS     = 8_000
_URL_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36"
    ),
    "Accept":          "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
}
_STRIP_TAGS = [
    "script", "style", "noscript", "nav", "footer",
    "aside", "iframe", "form",
]

# ── Thread-local session folder ───────────────────────────────────────────────
_tls = threading.local()


def set_session_folder(folder: Path) -> None:
    """Called by each worker thread before the agent run begins."""
    _tls.session_folder = folder


def _get_output_folder() -> Path:
    """Return the active session folder, or the default save dir."""
    folder = getattr(_tls, "session_folder", None)
    if folder:
        return folder
    save_dir = get_save_dir()
    save_dir.mkdir(parents=True, exist_ok=True)
    return save_dir


# ── Initialise shared clients once at import time ────────────────────────────
_search      = DuckDuckGoSearchRun()
_wiki_runner = WikipediaQueryRun(
    api_wrapper=WikipediaAPIWrapper(
        wiki_client=None, top_k_results=1, doc_content_chars_max=1000
    )
)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _format_search_results(query: str, results: list[dict]) -> str:
    if not results:
        return "No good DuckDuckGo Search Result was found."
    lines = [
        "--- DuckDuckGo Search Results ---",
        f"Query: {query}",
        f"Returned {len(results)} results:",
    ]
    for i, result in enumerate(results, start=1):
        lines.append(f"{i}. {result.get('title', '(no title)')}")
        if result.get("link"):
            lines.append(f"   link: {result['link']}")
        if result.get("snippet"):
            lines.append(f"   snippet: {result['snippet']}")
        lines.append("")
    return "\n".join(lines)


def _is_safe_url(url: str) -> bool:
    """Return True only for http/https URLs with a non-empty host."""
    try:
        p = urlparse(url)
        return p.scheme in ("http", "https") and bool(p.netloc)
    except Exception:
        return False


def _soup_from_response(html: str) -> BeautifulSoup:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(_STRIP_TAGS):
        tag.decompose()
    return soup


def _page_title(soup: BeautifulSoup) -> str:
    return soup.title.string.strip() if (soup.title and soup.title.string) else ""


def _page_description(soup: BeautifulSoup) -> str:
    meta = soup.find("meta", attrs={"name": "description"})
    return meta["content"].strip() if (meta and meta.get("content")) else ""  # type: ignore[index]


# ── Slide helpers ─────────────────────────────────────────────────────────────

# Characters that map cleanly to ASCII for fonts that don't carry full Unicode
_UNICODE_MAP: dict[str, str] = {
    "\u2018": "'", "\u2019": "'",           # curly single quotes
    "\u201c": '"', "\u201d": '"',           # curly double quotes
    "\u2010": "-",                          # hyphen (not hyphen-minus)
    "\u2011": "-",                          # non-breaking hyphen
    "\u2012": "-",                          # figure dash
    "\u2013": "-", "\u2014": "-",           # en-dash, em-dash
    "\u2015": "-",                          # horizontal bar
    "\u2e3a": "-", "\u2e3b": "-",          # two/three-em dash
    "\ufe58": "-", "\ufe63": "-",          # small/fullwidth hyphen-minus
    "\u2026": "...",                        # ellipsis
    "\u00a0": " ",                          # non-breaking space
    "\u200b": "",  "\u200c": "",            # zero-width chars
    "\u2192": "->", "\u2190": "<-",         # arrows
    "\u2194": "<->", "\u21d2": "=>",
    "\u03c0": "pi",                         # Greek pi (common in tech docs)
    "\u00b7": "*",                          # middle dot
    "\u2022": "*",                          # bullet (let renderer add its own)
    "\u25cf": "*",                          # filled circle
    "\u2713": "✓", "\u2717": "x",          # check / cross (✓ is in most fonts)
    "\u00d7": "x",                          # multiplication sign
    "\u2212": "-",                          # minus sign
}

def _clean_text(s: str) -> str:
    """
    Normalize Unicode for reliable PIL rendering.
    1. NFKC-normalise (handles ligatures, superscripts, width variants).
    2. Replace common problematic chars with ASCII equivalents.
    3. Drop any remaining non-ASCII chars that are not printable Latin.
    """
    s = unicodedata.normalize("NFKC", s)
    for bad, good in _UNICODE_MAP.items():
        s = s.replace(bad, good)
    # Strip chars with no visible glyph in common Latin fonts (keep printable ASCII + Latin-1)
    cleaned = []
    for ch in s:
        cp = ord(ch)
        if cp < 0x80 or (0xA0 <= cp <= 0xFF):   # ASCII + Latin-1 supplement
            cleaned.append(ch)
        elif unicodedata.category(ch) == "Pd":   # any remaining dash punctuation → hyphen
            cleaned.append("-")
        elif unicodedata.category(ch) in ("Pi", "Pf"):  # initial/final quotation marks
            cleaned.append('"')
        elif unicodedata.category(ch) not in ("Mn", "Cf", "Cs"):
            # Keep anything that is not a combining mark, format char, or surrogate
            cleaned.append(ch)
    return "".join(cleaned)


# Regex: detect text like "label: - item1 - item2" or plain "- item1 - item2"
_INLINE_LIST_RE = re.compile(
    r"(?:^|\s)(?:-\s+|\u2013\s+|\u2014\s+)"  # a dash-list separator
)

def _expand_inline_lists(blocks: list[dict]) -> list[dict]:
    """
    Split `text` blocks that contain multiple inline list items (separated by
    ' - ' or ' – ') into individual `bullet` blocks.
    E.g. "Core folders: - tools/ – exec  - dashboard/ – UI" becomes 3 bullets.
    """
    out: list[dict] = []
    for b in blocks:
        if b.get("kind") not in ("text",):
            out.append(b)
            continue
        text = b.get("text", "")
        # Split on ' - ' / ' – ' / ' — ' that appear mid-sentence
        parts = re.split(r"\s+[-\u2013\u2014]\s+", text)
        if len(parts) < 3:
            # Not enough splits to be a list — keep as-is
            out.append(b)
            continue
        # First part may be a label ("Core folders:") — keep as heading if it ends with ':'
        first = parts[0].strip()
        if first.endswith(":"):
            out.append({"kind": "heading", "text": first.rstrip(":"),
                        "level": 1, "bold": False, "italic": False})
            item_parts = parts[1:]
        else:
            item_parts = parts   # treat all as bullets

        for item in item_parts:
            item = item.strip()
            if item:
                out.append({"kind": "bullet", "text": item,
                            "level": 1, "bold": False, "italic": False})
    return out


def _detect_code_fences(blocks: list[dict]) -> list[dict]:
    """
    Convert `text` blocks whose content starts with ``` into `code` blocks.
    Strips the opening/closing fence and the language tag.
    """
    out: list[dict] = []
    for b in blocks:
        if b.get("kind") != "text":
            out.append(b)
            continue
        text = b.get("text", "").strip()
        if text.startswith("```"):
            # Strip opening fence (```python / ```bash / ``` etc.)
            text = re.sub(r"^```[a-z]*\s*", "", text)
            text = re.sub(r"\s*```$", "", text).strip()
            out.append({"kind": "code", "text": text,
                        "level": 1, "bold": False, "italic": False})
        else:
            out.append(b)
    return out


def _reformat_for_slides(raw_text: str, slide_prompt: str | None = None,
                         model_override: str = "") -> str:
    """
    Pass *raw_text* through the summarizer model to produce a JSON slide schema.

    Tries all configured summarizer models in priority order (primary →
    fallback → agent model).  Only returns raw text if every model fails, so
    the Markdown fallback path still works as a last resort.
    """
    prompt = slide_prompt or _get_slide_schema_prompt()
    try:
        from langchain_core.messages import HumanMessage, SystemMessage
        from app.agent.llm_factory import build_summary_llms, _resolve_profile, _local_llm, _openrouter_llm
        if model_override:
            # Build a one-entry chain using the override model with the active profile's provider
            profile = _resolve_profile()
            override_llms: list[tuple] = []
            if profile:
                s        = profile.get("settings", {})
                provider = profile.get("provider", "lm_studio")
                if provider == "openrouter":
                    api_key = s.get("api_key", "")
                    override_llms = [(_openrouter_llm(api_key, model_override), model_override)]
                elif provider in ("lm_studio", "ollama"):
                    default_base = (
                        "http://localhost:11434/v1" if provider == "ollama"
                        else "http://localhost:1234/v1"
                    )
                    api_base = s.get("api_base", default_base) or default_base
                    override_llms = [(_local_llm(api_base, model_override), model_override)]
            sum_llms = override_llms or build_summary_llms()
        else:
            sum_llms = build_summary_llms()
    except Exception as init_exc:
        _log.warning("create_slides: could not build summarizer list (%s), using raw text", init_exc)
        _notify(
            "Slide Structuring Failed — Using Raw Text",
            f"Could not initialise any summarizer model.\n"
            f"Error: {init_exc}\n\n"
            f"Slides will be rendered from raw Markdown (formatting may be unpolished).",
            level=WARNING,
            source="Slide Tool",
        )
        return raw_text

    last_exc: Exception | None = None
    _all_models = [m for _, m in sum_llms]
    for _idx, (llm, model_name) in enumerate(sum_llms):
        try:
            _log.info("create_slides: structuring via summarizer model '%s'", model_name)
            response = llm.invoke([
                SystemMessage(content=prompt),
                HumanMessage(content=raw_text),
            ])
            result = response.content if hasattr(response, "content") else str(response)
            if isinstance(result, list):
                result = " ".join(
                    part.get("text", "") if isinstance(part, dict) else str(part)
                    for part in result
                )
            _log.info("create_slides: summarizer '%s' returned %d chars", model_name, len(result))
            return result.strip()
        except Exception as exc:
            _next_label = _all_models[_idx + 1] if _idx + 1 < len(_all_models) else None
            if _next_label:
                _notify(
                    "Slide Structuring Model Failed — Trying Fallback",
                    f"Model \u2018{model_name}\u2019 failed to structure slides.\n"
                    f"Error: {str(exc)[:300]}\n\n"
                    f"Falling back to: {_next_label}",
                    level=WARNING,
                    source="Slide Tool",
                    debounce_key=f"slides_fallback:{model_name}",
                    debounce_secs=30.0,
                )
            _log.warning(
                "create_slides: summarizer '%s' failed (%s) — trying next model",
                model_name, exc,
            )
            last_exc = exc

    _notify(
        "Slide Structuring Failed — All Models Exhausted",
        f"All {len(_all_models)} configured summarizer model(s) failed.\n"
        f"Models tried: {', '.join(_all_models)}\n"
        f"Last error: {str(last_exc)[:300]}\n\n"
        f"Slides will be rendered from raw Markdown (formatting may be unpolished).",
        level=WARNING,
        source="Slide Tool",
    )
    _log.warning("create_slides: all summarizer models failed (last error: %s), using raw text", last_exc)
    return raw_text


def _build_md_slide(title: str, blocks: list[dict], is_title: bool) -> dict:
    """Assemble a slide dict from Markdown-parsed title + block list."""
    if is_title:
        subtitle = ""
        remaining: list[dict] = []
        for b in blocks:
            if not subtitle and b["kind"] in ("text", "bullet"):
                subtitle = b["text"]
            else:
                remaining.append(b)
        return {"layout": "title", "title": title, "subtitle": subtitle, "blocks": remaining}
    return {"layout": "content", "title": title, "subtitle": "", "blocks": blocks}


def _parse_slides(text: str) -> list[dict]:
    """
    Parse slide data from JSON (preferred) or Markdown (fallback).

    JSON schema — produced by _SLIDE_SCHEMA_PROMPT — supports rich blocks:
      heading / bullet (level 1-2, bold, italic) / text / code / table.
    Markdown fallback: # / ## headings mark slide boundaries; -, *, •  become
      bullet blocks (indented → level 2); plain lines become text blocks.

    Post-processors applied to every slide's blocks:
      • _detect_code_fences  — text blocks with ``` become code blocks
      • _expand_inline_lists — text blocks with embedded - lists become bullets
      • _clean_text          — normalise Unicode in all string fields
    """
    def _post(blocks: list[dict]) -> list[dict]:
        blocks = _detect_code_fences(blocks)
        blocks = _expand_inline_lists(blocks)
        # Clean Unicode on all text-carrying fields
        result = []
        for b in blocks:
            if b.get("kind") == "table":
                result.append({
                    **b,
                    "headers": [_clean_text(h) for h in b.get("headers", [])],
                    "rows": [[_clean_text(c) for c in row] for row in b.get("rows", [])],
                })
            else:
                result.append({**b, "text": _clean_text(b.get("text", ""))})
        return result

    # ── Try JSON first ────────────────────────────────────────────────────────
    stripped = text.strip()
    # Strip markdown code fences if present
    if stripped.startswith("```"):
        stripped = re.sub(r"^```[a-z]*\n?", "", stripped)
        stripped = re.sub(r"\n?```$", "", stripped.rstrip()).strip()
    if stripped.startswith("{"):
        try:
            data = json.loads(stripped)
            raw_slides = data.get("slides", [])
            if raw_slides:
                slides: list[dict] = []
                for s in raw_slides:
                    layout = s.get("layout", "content")
                    title  = _clean_text(str(s.get("title", "")).strip())
                    if layout == "title":
                        slides.append({
                            "layout":   "title",
                            "title":    title,
                            "subtitle": _clean_text(str(s.get("subtitle", "")).strip()),
                            "blocks":   [],
                        })
                    else:
                        blks: list[dict] = []
                        for b in s.get("blocks", []):
                            kind = b.get("kind", "bullet")
                            if kind == "table":
                                blks.append({
                                    "kind":    "table",
                                    "headers": [str(h) for h in b.get("headers", [])],
                                    "rows": [
                                        [str(c) for c in row]
                                        for row in b.get("rows", [])
                                    ],
                                })
                            else:
                                blks.append({
                                    "kind":   kind,
                                    "text":   str(b.get("text", "")).strip(),
                                    "level":  int(b.get("level", 1)),
                                    "bold":   bool(b.get("bold", False)),
                                    "italic": bool(b.get("italic", False)),
                                })
                        slides.append({
                            "layout":   "content",
                            "title":    title,
                            "subtitle": "",
                            "blocks":   _post(blks),
                        })
                if slides:
                    return slides
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            _log.warning("create_slides: JSON parse failed (%s), falling back to Markdown", exc)

    # ── Fallback: Markdown parsing ─────────────────────────────────────────────
    slides = []
    current_title:  str       = ""
    current_blocks: list[dict] = []
    is_first = True

    for line in text.splitlines():
        line = line.rstrip()
        m  = re.match(r"^#{1,3}\s+(.+)", line)
        if m:
            if current_title or current_blocks:
                slides.append(_build_md_slide(current_title, current_blocks, is_first))
                is_first = False
            current_title  = m.group(1).strip()
            current_blocks = []
        else:
            bullet = re.match(r"^(\s*)([-*•])\s+(.+)", line)
            if bullet:
                level = 2 if len(bullet.group(1)) >= 2 else 1
                current_blocks.append({
                    "kind": "bullet", "text": bullet.group(3).strip(),
                    "level": level, "bold": False, "italic": False,
                })
            elif line.strip():
                current_blocks.append({
                    "kind": "text", "text": line.strip(),
                    "level": 1, "bold": False, "italic": False,
                })

    if current_title or current_blocks:
        slides.append(_build_md_slide(current_title, current_blocks, is_first))

    if not slides:
        slides.append({
            "layout": "title", "title": "Research Summary", "subtitle": "",
            "blocks": [{"kind": "text", "text": _clean_text(text[:300]), "level": 1,
                        "bold": False, "italic": False}],
        })

    # Apply post-processors to Markdown-parsed slides too
    for sd in slides:
        if sd.get("blocks"):
            sd["blocks"] = _post(sd["blocks"])
        sd["title"]    = _clean_text(sd.get("title", ""))
        sd["subtitle"] = _clean_text(sd.get("subtitle", ""))

    return slides


def _find_font(bold: bool = False) -> str | None:
    """Locate a TTF font file on the host OS."""
    candidates = (
        [
            "C:/Windows/Fonts/arialbd.ttf",
            "C:/Windows/Fonts/calibrib.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ]
        if bold
        else [
            "C:/Windows/Fonts/arial.ttf",
            "C:/Windows/Fonts/calibri.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ]
    )
    return next((p for p in candidates if os.path.exists(p)), None)


def _find_font_mono() -> str | None:
    """Locate a monospace TTF font for code rendering."""
    candidates = [
        "C:/Windows/Fonts/cour.ttf",       # Courier New
        "C:/Windows/Fonts/consola.ttf",    # Consolas
        "C:/Windows/Fonts/lucon.ttf",      # Lucida Console
        "/System/Library/Fonts/Courier.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    ]
    return next((p for p in candidates if os.path.exists(p)), None)


def _wrap_lines(draw, text: str, font, max_width: int) -> list[str]:
    """Word-wrap *text* into lines that fit within *max_width* pixels."""
    words   = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        test = f"{current} {word}".strip()
        bbox = draw.textbbox((0, 0), test, font=font)
        if bbox[2] - bbox[0] <= max_width:
            current = test
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines or [""]


def _make_pptx(slides_data: list[dict], fpath: Path) -> None:
    from pptx import Presentation
    from pptx.util import Inches, Pt, Emu
    from pptx.dml.color import RGBColor
    from pptx.enum.text import PP_ALIGN

    SLIDE_W = Inches(13.33)
    SLIDE_H = Inches(7.5)
    C_BG       = RGBColor(0x1E, 0x2A, 0x3A)
    C_DARK     = RGBColor(0x12, 0x1C, 0x2A)
    C_TITLE    = RGBColor(0xFF, 0xFF, 0xFF)
    C_BODY     = RGBColor(0xBB, 0xCC, 0xDD)
    C_ACCENT   = RGBColor(0x42, 0xA5, 0xF5)
    C_SUBHEAD  = RGBColor(0xFF, 0xD5, 0x4F)   # amber for in-slide headings
    C_TBL_HDR  = RGBColor(0x1A, 0x4A, 0x7A)
    C_TBL_EVEN = RGBColor(0x12, 0x1C, 0x2A)
    C_TBL_ODD  = RGBColor(0x18, 0x28, 0x3A)
    C_TBL_TEXT = RGBColor(0xEE, 0xEE, 0xEE)

    prs = Presentation()
    prs.slide_width  = SLIDE_W
    prs.slide_height = SLIDE_H
    blank = prs.slide_layouts[6]  # blank layout

    def _bg(slide):
        fill = slide.background.fill
        fill.solid()
        fill.fore_color.rgb = C_BG

    def _rect(slide, left, top, w, h, color):
        shape = slide.shapes.add_shape(1, left, top, w, h)
        shape.fill.solid()
        shape.fill.fore_color.rgb = color
        shape.line.fill.background()

    def _new_tf(slide, left, top, w, h):
        shape = slide.shapes.add_textbox(left, top, w, h)
        tf = shape.text_frame
        tf.word_wrap = True
        return tf

    def _add_run(para, text, size, color, bold=False, italic=False, underline=False):
        run = para.add_run()
        run.text = text
        run.font.size      = Pt(size)
        run.font.color.rgb = color
        run.font.bold      = bold
        run.font.italic    = italic
        run.font.underline = underline

    def _render_table(slide, tb, left, top, w, h):
        headers = tb.get("headers", [])
        rows    = tb.get("rows",    [])
        n_cols  = max(len(headers), max((len(r) for r in rows), default=0))
        n_rows  = len(rows) + (1 if headers else 0)
        if n_cols == 0 or n_rows == 0:
            return
        tbl_h = min(h, Inches(0.42) * n_rows + Inches(0.1))
        try:
            tbl    = slide.shapes.add_table(n_rows, n_cols, left, top, w, tbl_h).table
            col_w  = w // n_cols
            for ci in range(n_cols):
                tbl.columns[ci].width = col_w
            row_off = 0
            if headers:
                for ci, hdr in enumerate(headers[:n_cols]):
                    cell = tbl.cell(0, ci)
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = C_TBL_HDR
                    tf2 = cell.text_frame
                    tf2.clear()
                    run = tf2.paragraphs[0].add_run()
                    run.text           = hdr
                    run.font.bold      = True
                    run.font.size      = Pt(13)
                    run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
                row_off = 1
            for ri, row_data in enumerate(rows):
                row_color = C_TBL_EVEN if ri % 2 == 0 else C_TBL_ODD
                for ci, cell_text in enumerate(row_data[:n_cols]):
                    cell = tbl.cell(ri + row_off, ci)
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = row_color
                    tf2 = cell.text_frame
                    tf2.clear()
                    run = tf2.paragraphs[0].add_run()
                    run.text           = str(cell_text)
                    run.font.size      = Pt(12)
                    run.font.color.rgb = C_TBL_TEXT
        except Exception as exc:
            _log.warning("create_slides: table rendering failed (%s)", exc)

    def _render_blocks(slide, blocks, left, top, w, h):
        non_table    = [b for b in blocks if b.get("kind") != "table"]
        table_blocks = [b for b in blocks if b.get("kind") == "table"]

        if non_table and table_blocks:
            txt_w    = w * 44 // 100
            tbl_left = left + txt_w + Inches(0.2)
            tbl_w    = w - txt_w - Inches(0.2)
        elif table_blocks:
            txt_w    = 0
            tbl_left = left
            tbl_w    = w
        else:
            txt_w    = w
            tbl_left = left
            tbl_w    = w

        if non_table:
            tf    = _new_tf(slide, left, top, txt_w or w, h)
            first = True
            for b in non_table:
                kind   = b.get("kind", "bullet")
                text   = b.get("text", "")
                bold   = b.get("bold",   False)
                italic = b.get("italic", False)
                level  = b.get("level",  1)
                p = tf.paragraphs[0] if first else tf.add_paragraph()
                first  = False
                if kind == "heading":
                    p.space_before = Pt(8)
                    p.space_after  = Pt(3)
                    _add_run(p, text, 19, C_SUBHEAD, bold=True)
                elif kind == "bullet":
                    if level == 2:
                        p.space_before = Pt(1)
                        p.space_after  = Pt(2)
                        _add_run(p, "      \u25e6  " + text, 15, C_BODY,
                                 bold=bold, italic=italic)
                    else:
                        p.space_before = Pt(3)
                        p.space_after  = Pt(3)
                        _add_run(p, "\u2022  " + text, 17, C_BODY,
                                 bold=bold, italic=italic)
                elif kind == "code":
                    p.space_before = Pt(4)
                    p.space_after  = Pt(4)
                    run = p.add_run()
                    run.text           = text
                    run.font.size      = Pt(13)
                    run.font.color.rgb = RGBColor(0xA8, 0xFF, 0x78)   # green monospace
                    run.font.bold      = False
                    run.font.italic    = False
                    try:
                        from pptx.util import Pt as _Pt
                        run.font.name = "Courier New"
                    except Exception:
                        pass
                else:  # "text" / prose
                    p.space_before = Pt(5)
                    p.space_after  = Pt(4)
                    _add_run(p, text, 16, C_BODY, bold=bold, italic=italic)

        tbl_top = top
        for tb in table_blocks:
            _render_table(slide, tb, tbl_left, tbl_top, tbl_w, h)
            rows    = tb.get("rows", [])
            n_rows  = len(rows) + (1 if tb.get("headers") else 0)
            tbl_top += Inches(0.42) * n_rows + Inches(0.25)

    for sd in slides_data:
        slide  = prs.slides.add_slide(blank)
        _bg(slide)
        layout = sd.get("layout", "content")
        title  = sd.get("title", "")
        blocks = sd.get("blocks", [])

        if layout == "title":
            subtitle = sd.get("subtitle", "")
            tf_title = _new_tf(slide, Inches(1), Inches(2.5), Inches(11.33), Inches(2))
            p = tf_title.paragraphs[0]
            p.alignment = PP_ALIGN.CENTER
            _add_run(p, title, 44, C_TITLE, bold=True)
            if subtitle:
                tf_sub = _new_tf(slide, Inches(1.5), Inches(4.7),
                                 Inches(10.33), Inches(1.6))
                p = tf_sub.paragraphs[0]
                p.alignment = PP_ALIGN.CENTER
                _add_run(p, subtitle, 22, C_BODY)
            _rect(slide, Inches(0), SLIDE_H - Emu(54000), SLIDE_W, Emu(54000), C_ACCENT)
        else:
            _rect(slide, Inches(0), Inches(0), SLIDE_W, Inches(1.15), C_DARK)
            tf_title = _new_tf(slide, Inches(0.4), Inches(0.18),
                               Inches(12.53), Inches(0.9))
            p = tf_title.paragraphs[0]
            _add_run(p, title, 28, C_ACCENT, bold=True)
            _rect(slide, Inches(0.4), Inches(1.2), Inches(12.53), Emu(36000), C_ACCENT)
            _render_blocks(
                slide, blocks,
                left=Inches(0.5), top=Inches(1.35),
                w=Inches(12.3),   h=Inches(5.9),
            )

    prs.save(str(fpath))


def _make_images(slides_data: list[dict], out_dir: Path,
                 img_width: int = 1280, img_height: int = 720) -> int:
    from PIL import Image, ImageDraw, ImageFont

    W, H       = img_width, img_height
    C_BG       = (30,  42,  58)
    C_DARK     = (18,  28,  42)
    C_TITLE    = (255, 255, 255)
    C_BODY     = (187, 204, 221)
    C_ACCENT   = (66,  165, 245)
    C_SUBHEAD  = (255, 213,  79)
    C_TBL_HDR  = (26,  74,  122)
    C_TBL_EVEN = (18,  28,  42)
    C_TBL_ODD  = (24,  40,  58)

    fp_bold = _find_font(bold=True)
    fp_reg  = _find_font(bold=False)

    def _fnt(path, size):
        try:
            return ImageFont.truetype(path, size) if path else ImageFont.load_default()
        except Exception:
            return ImageFont.load_default()

    fnt_big   = _fnt(fp_bold, 56)
    fnt_title = _fnt(fp_bold, 38)
    fnt_head  = _fnt(fp_bold, 22)
    fnt_body  = _fnt(fp_reg,  22)
    fnt_small = _fnt(fp_reg,  18)
    fnt_sub   = _fnt(fp_reg,  20)

    count = 0
    for i, sd in enumerate(slides_data, start=1):
        img  = Image.new("RGB", (W, H), C_BG)
        draw = ImageDraw.Draw(img)
        layout = sd.get("layout", "content")
        title  = sd.get("title", "")
        blocks = sd.get("blocks", [])

        if layout == "title":
            subtitle = sd.get("subtitle", "")
            lines  = _wrap_lines(draw, title, fnt_big, W - 160)
            line_h = 68
            y = H // 2 - (len(lines) * line_h) // 2 - 30
            for line in lines:
                bb = draw.textbbox((0, 0), line, font=fnt_big)
                x  = (W - (bb[2] - bb[0])) // 2
                draw.text((x, y), line, fill=C_TITLE, font=fnt_big)
                y += line_h
            if subtitle:
                sub_lines = _wrap_lines(draw, subtitle, fnt_sub, W - 200)
                y += 24
                for line in sub_lines[:3]:
                    bb = draw.textbbox((0, 0), line, font=fnt_sub)
                    x  = (W - (bb[2] - bb[0])) // 2
                    draw.text((x, y), line, fill=C_BODY, font=fnt_sub)
                    y += 28
            draw.rectangle([(0, H - 8), (W, H)], fill=C_ACCENT)
        else:
            # Header bar
            draw.rectangle([(0, 0), (W, 100)], fill=C_DARK)
            title_lines = _wrap_lines(draw, title, fnt_title, W - 100)
            ty = 14
            for line in title_lines[:2]:
                draw.text((50, ty), line, fill=C_ACCENT, font=fnt_title)
                bb = draw.textbbox((0, 0), line, font=fnt_title)
                ty += (bb[3] - bb[1]) + 4
            draw.rectangle([(40, 106), (W - 40, 110)], fill=C_ACCENT)

            non_table    = [b for b in blocks if b.get("kind") != "table"]
            table_blocks = [b for b in blocks if b.get("kind") == "table"]

            if non_table and table_blocks:
                text_right = W // 2 - 20
                tbl_left   = W // 2 + 20
                tbl_right  = W - 40
            elif table_blocks:
                text_right = 0
                tbl_left   = 40
                tbl_right  = W - 40
            else:
                text_right = W - 40
                tbl_left   = 40
                tbl_right  = W - 40

            # ── Text / heading / bullet / code blocks ────────────────────────
            y = 124
            col_right = text_right if text_right else (W - 40)
            for b in non_table:
                if y > H - 40:
                    break
                kind  = b.get("kind", "bullet")
                text  = b.get("text", "")
                level = b.get("level", 1)

                if kind == "heading":
                    lines = _wrap_lines(draw, text, fnt_head, col_right - 44)
                    for line in lines:
                        if y > H - 40:
                            break
                        draw.text((44, y), line, fill=C_SUBHEAD, font=fnt_head)
                        bb = draw.textbbox((0, 0), line, font=fnt_head)
                        y += (bb[3] - bb[1]) + 3
                    y += 6
                elif kind == "bullet":
                    fnt_use = fnt_small if level == 2 else fnt_body
                    x_off   = 80        if level == 2 else 68
                    dot_x   = 60        if level == 2 else 44
                    char    = "\u25e6"  if level == 2 else "\u2022"
                    lines   = _wrap_lines(draw, text, fnt_use, col_right - x_off)
                    for k, line in enumerate(lines):
                        if y > H - 40:
                            break
                        if k == 0:
                            draw.text((dot_x - 10, y + 2), char, fill=C_ACCENT, font=fnt_use)
                        draw.text((x_off, y), line, fill=C_BODY, font=fnt_use)
                        bb = draw.textbbox((0, 0), line, font=fnt_use)
                        y += (bb[3] - bb[1]) + 3
                    y += 7
                elif kind == "code":
                    # Dark background box + green monospace text
                    fnt_code = _fnt(_find_font_mono(), 15) if _find_font_mono() else fnt_small
                    code_lines = text.splitlines() or [text]
                    pad = 6
                    box_x0, box_x1 = 40, col_right
                    line_h_code = 20
                    box_h = len(code_lines) * line_h_code + pad * 2
                    if y + box_h > H - 40:
                        code_lines = code_lines[:(H - 40 - y - pad * 2) // line_h_code]
                        box_h = len(code_lines) * line_h_code + pad * 2
                    draw.rectangle([(box_x0, y), (box_x1, y + box_h)],
                                   fill=(10, 18, 28))
                    cy = y + pad
                    for cl in code_lines:
                        draw.text((box_x0 + 10, cy), cl, fill=(168, 255, 120), font=fnt_code)
                        cy += line_h_code
                    y += box_h + 8
                else:  # "text" / prose
                    lines = _wrap_lines(draw, text, fnt_small, col_right - 44)
                    for line in lines:
                        if y > H - 40:
                            break
                        draw.text((44, y), line, fill=C_BODY, font=fnt_small)
                        bb = draw.textbbox((0, 0), line, font=fnt_small)
                        y += (bb[3] - bb[1]) + 3
                    y += 6

            # ── Table blocks ─────────────────────────────────────────────────
            ty = 124
            fnt_tbl = _fnt(fp_reg, 14)
            for tb in table_blocks:
                headers = tb.get("headers", [])
                rows    = tb.get("rows",    [])
                n_cols  = max(len(headers), max((len(r) for r in rows), default=0))
                if n_cols == 0:
                    continue
                tbl_w  = tbl_right - tbl_left
                col_w  = tbl_w // n_cols

                def _tbl_row_h(cells):
                    """Compute pixel height needed for a table row."""
                    max_lines = 1
                    for cell_txt in cells:
                        wrapped = _wrap_lines(draw, str(cell_txt), fnt_tbl, col_w - 12)
                        max_lines = max(max_lines, len(wrapped))
                    return max(26, max_lines * 18 + 8)

                if headers:
                    hdr_h = _tbl_row_h(headers)
                    x = tbl_left
                    draw.rectangle(
                        [(tbl_left, ty), (tbl_right, ty + hdr_h)], fill=C_TBL_HDR
                    )
                    for ci, hdr in enumerate(headers[:n_cols]):
                        hdr_lines = _wrap_lines(draw, str(hdr), fnt_tbl, col_w - 12)
                        hy = ty + 4
                        for hl in hdr_lines:
                            draw.text((x + 6, hy), hl, fill=(255, 255, 255), font=fnt_tbl)
                            hy += 18
                        x += col_w
                    ty += hdr_h

                for ri, row_data in enumerate(rows):
                    if ty > H - 40:
                        break
                    row_h  = _tbl_row_h(row_data)
                    row_color = C_TBL_EVEN if ri % 2 == 0 else C_TBL_ODD
                    draw.rectangle(
                        [(tbl_left, ty), (tbl_right, ty + row_h)], fill=row_color
                    )
                    x = tbl_left
                    for ci, cell_text in enumerate(row_data[:n_cols]):
                        cell_lines = _wrap_lines(draw, str(cell_text), fnt_tbl, col_w - 12)
                        cy2 = ty + 4
                        for cl in cell_lines:
                            draw.text((x + 6, cy2), cl, fill=C_BODY, font=fnt_tbl)
                            cy2 += 18
                        x += col_w
                    draw.rectangle(
                        [(tbl_left, ty), (tbl_right, ty + row_h)], outline=C_ACCENT
                    )
                    ty += row_h

        fname = out_dir / f"slide_{i:02d}.png"
        img.save(str(fname), "PNG")
        count += 1

    return count


# ── Tool definitions ──────────────────────────────────────────────────────────

@tool("web_search", description="Search the web for information using DuckDuckGo.")
def web_search(query: str, max_results: int = 4, source: str = "text") -> str:
    """Search the web for information and return expanded metadata."""
    ts = get_tool_settings()
    cfg = ts.get("web_search", {})
    default_max = int(cfg.get("default_max_results", 4))
    limit       = int(cfg.get("max_results_limit", 10))
    effective   = min(max_results if max_results != 4 else default_max, limit)
    results = _search.api_wrapper.results(query, max_results=effective, source=source)
    return _format_search_results(query, results)


@tool("wiki_search", description="Lookup facts from Wikipedia.")
def wiki_search(query: str) -> str:
    """Search Wikipedia for the query."""
    return _wiki_runner.run(query)


@tool(
    "visit_url",
    description=(
        "Fetch a web page and return its content. "
        "Use format='text' (default, clean readable), 'markdown', 'html', or 'json' "
        "(structured: title, description, headings, body text). "
        "Ideal for reading a specific article, documentation page, or linked resource."
    ),
)
def visit_url(url: str, format: str = "text") -> str:
    """
    Load a URL and return its content in the requested format.

    Parameters
    ----------
    url    : Full URL to fetch (http:// or https:// only).
    format : Output format — one of:
             'text'     (default) Clean readable text stripped of HTML boilerplate.
             'markdown' Page content converted to Markdown (requires html2text).
             'html'     Raw HTML source (truncated to _URL_MAX_CHARS).
             'json'     Structured dict: url, title, description, headings[], text.
    """
    if not _is_safe_url(url):
        return (
            f"Error: Invalid or disallowed URL '{url}'. "
            "Only http/https URLs are supported."
        )

    try:
        response = httpx.get(
            url,
            headers=_URL_HEADERS,
            timeout=_URL_FETCH_TIMEOUT,
            follow_redirects=True,
        )
        response.raise_for_status()
    except httpx.TimeoutException:
        return f"Error: Request to '{url}' timed out after {_URL_FETCH_TIMEOUT}s."
    except httpx.ConnectError as exc:
        return f"Error: SSL/connection error fetching '{url}': {exc}"
    except httpx.HTTPStatusError as exc:
        return f"Error: HTTP {exc.response.status_code} fetching '{url}': {exc}"
    except Exception as exc:
        return f"Error fetching '{url}': {exc}"

    content_type = response.headers.get("Content-Type", "")
    is_html = "text/html" in content_type or "application/xhtml" in content_type
    fmt = format.lower().strip()

    if fmt == "html":
        return f"[URL: {url}]\n\n{response.text[:_URL_MAX_CHARS]}"

    if not is_html:
        return (
            f"[URL: {url}]\nContent-Type: {content_type}\n\n"
            f"{response.text[:_URL_MAX_CHARS]}"
        )

    soup  = _soup_from_response(response.text)
    title = _page_title(soup)
    desc  = _page_description(soup)

    if fmt == "json":
        headings = [
            h.get_text(strip=True)
            for h in soup.find_all(re.compile(r"^h[1-3]$"))
        ]
        body = re.sub(r"\s{3,}", "  ", soup.get_text(separator=" ", strip=True))
        data = {
            "url":         url,
            "title":       title,
            "description": desc,
            "headings":    headings[:20],
            "text":        body[:_URL_MAX_CHARS],
        }
        return json.dumps(data, ensure_ascii=False, indent=2)

    if fmt == "markdown":
        try:
            import html2text as _h2t
            converter = _h2t.HTML2Text()
            converter.ignore_links  = False
            converter.ignore_images = True
            converter.body_width    = 0
            md = converter.handle(str(soup))
            header = f"# {title}\n> {url}"
            if desc:
                header += f"\n> {desc}"
            return f"{header}\n\n{md[:_URL_MAX_CHARS]}"
        except ImportError:
            pass  # fall through to plain text

    raw   = soup.get_text(separator="\n", strip=True)
    clean = re.sub(r"\n{3,}", "\n\n", raw)[:_URL_MAX_CHARS]
    header = f"--- Page: {title} ---\nURL: {url}"
    if desc:
        header += f"\nDescription: {desc}"
    return f"{header}\n\n{clean}"


@tool("save_text", description="Save research results to a text file.")
def save_text_to_file(data: str, filename: str = "research_output.txt") -> str:
    """Saves structured research data to a text file."""
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    formatted_text = f"--- Research Output ---\nTimestamp: {timestamp}\n\n{data}\n\n"
    fpath = Path(filename)
    if not fpath.is_absolute() and fpath.parent == Path("."):
        out_dir = _get_output_folder()
        fpath   = out_dir / filename
    with open(fpath, "a", encoding="utf-8") as fh:
        fh.write(formatted_text)
    return f"Data successfully saved to {fpath}"


@tool(
    "create_slides",
    description=(
        "Create a slide deck from research findings. "
        "Use format='ppt' (default) for an editable .pptx file, "
        "or format='images' for PNG slide images."
    ),
)
def create_slides(
    data: str,
    format: str = "ppt",
    filename: str = "slides",
) -> str:
    """
    Generate a slide deck from Markdown-formatted research text.

    Parameters
    ----------
    data     : Research text to convert into slides.
    format   : Output format — 'ppt' (default, .pptx) or 'images' (PNG folder).
    filename : Base filename / folder name (extension added automatically).
    """
    ts = get_tool_settings()
    slide_cfg = ts.get("slides", {})
    min_s  = int(slide_cfg.get("min_slides", 5))
    max_s  = int(slide_cfg.get("max_slides", 10))
    img_w  = int(slide_cfg.get("img_width", 1280))
    img_h  = int(slide_cfg.get("img_height", 720))
    model_override = str(slide_cfg.get("model_override", "") or "")

    slide_prompt = _get_slide_schema_prompt(min_s, max_s)
    data = _reformat_for_slides(data, slide_prompt=slide_prompt, model_override=model_override)
    slides_data = _parse_slides(data)
    fmt = format.lower().strip()

    if fmt == "images":
        folder_name = filename if filename != "slides" else "slides"
        out_dir = _get_output_folder() / folder_name
        out_dir.mkdir(parents=True, exist_ok=True)
        try:
            count = _make_images(slides_data, out_dir, img_width=img_w, img_height=img_h)
        except ImportError:
            return "Error: Pillow is not installed. Run: pip install Pillow"
        except Exception as exc:
            return f"Error creating slide images: {exc}"
        return f"Slide images saved ({count} slides) in: {out_dir}"

    # Default: PPT
    fpath = _get_output_folder() / filename
    if fpath.suffix.lower() != ".pptx":
        fpath = fpath.with_suffix(".pptx")
    try:
        _make_pptx(slides_data, fpath)
    except ImportError:
        return "Error: python-pptx is not installed. Run: pip install python-pptx"
    except Exception as exc:
        return f"Error creating PPTX: {exc}"
    return f"Slide deck saved ({len(slides_data)} slides): {fpath}"


# ── YouTube helpers ──────────────────────────────────────────────────────────

_YT_ID_RE = re.compile(
    r"(?:v=|youtu\.be/|embed/|shorts/)([A-Za-z0-9_-]{11})"
)


def _extract_video_id(url_or_id: str) -> str | None:
    """Return the 11-char video ID from a URL, or None if not found."""
    m = _YT_ID_RE.search(url_or_id)
    return m.group(1) if m else None


def _fetch_single_transcript(video_id: str, title: str) -> tuple[str, bool]:
    """
    Try manual captions first, fall back to auto-generated.
    Returns (transcript_text, used_auto_generated).
    Raises TranscriptsDisabled / NoTranscriptFound on total failure.
    """
    tl = YouTubeTranscriptApi.list_transcripts(video_id)
    used_auto = False
    try:
        t = tl.find_manually_created_transcript(["en"])
    except NoTranscriptFound:
        # Fall back to auto-generated
        t = tl.find_generated_transcript(["en"])
        used_auto = True

    snippets = t.fetch()
    text = " ".join(s["text"] if isinstance(s, dict) else s.text for s in snippets)
    return text, used_auto


# ── Tool definitions (continued) ──────────────────────────────────────────────

@tool(
    "news_search",
    description=(
        "Search for recent or time-sensitive news articles using DuckDuckGo. "
        "Best for current events, trending topics, or anything where freshness matters. "
        "Returns title, source, date, snippet, and URL for each result."
    ),
)
def news_search(query: str, max_results: int = 8) -> str:
    """Fetch recent news articles matching the query."""
    ts = get_tool_settings()
    cfg = ts.get("news_search", {})
    default_max = int(cfg.get("default_max_results", 8))
    limit       = int(cfg.get("max_results_limit", 15))
    effective   = min(max_results if max_results != 8 else default_max, limit)
    try:
        results = list(DDGS().news(query, max_results=effective))
    except Exception as exc:
        return f"Error fetching news for '{query}': {exc}"

    if not results:
        return f"No news results found for '{query}'."

    lines = [
        "--- DuckDuckGo News Results ---",
        f"Query: {query}",
        f"Returned {len(results)} results:",
        "",
    ]
    for i, r in enumerate(results, 1):
        lines.append(f"{i}. {r.get('title', '(no title)')}")
        if r.get("source"):
            lines.append(f"   source: {r['source']}")
        if r.get("date"):
            lines.append(f"   date:   {r['date']}")
        if r.get("body"):
            lines.append(f"   snippet: {r['body']}")
        if r.get("url"):
            lines.append(f"   url:    {r['url']}")
        lines.append("")
    return "\n".join(lines)


@tool(
    "youtube_transcript",
    description=(
        "Find YouTube videos matching a query (or accept a direct YouTube URL) and return "
        "the full transcripts of the top videos. Excellent for educational content, "
        "talks, lectures, tutorials, and interviews. "
        "Set max_videos to control how many video transcripts to fetch (default 3)."
    ),
)
def youtube_transcript(query_or_url: str, max_videos: int = 3) -> str:
    """
    Search YouTube via DuckDuckGo (or use a direct URL) and fetch transcripts.
    Tries manual captions first; falls back to auto-generated with a warning.
    """
    ts = get_tool_settings()
    yt_cfg = ts.get("youtube_transcript", {})
    default_max        = int(yt_cfg.get("default_max_videos", 3))
    limit              = int(yt_cfg.get("max_videos_limit", 10))
    skip_auto          = bool(yt_cfg.get("skip_auto_generated", False))
    effective_max      = min(max_videos if max_videos != 3 else default_max, limit)
    # Determine video IDs
    video_id_direct = _extract_video_id(query_or_url)
    if video_id_direct:
        candidates = [{"id": video_id_direct, "title": query_or_url, "url": query_or_url}]
    else:
        # Search DuckDuckGo videos for YouTube results
        try:
            hits = list(DDGS().videos(
                f"{query_or_url} site:youtube.com",
                max_results=effective_max * 3,  # fetch extra to filter non-YT
            ))
        except Exception as exc:
            return f"Error searching YouTube videos for '{query_or_url}': {exc}"

        candidates = []
        for h in hits:
            url = h.get("content") or h.get("url", "")
            vid = _extract_video_id(url)
            if vid:
                candidates.append({"id": vid, "title": h.get("title", url), "url": url})
            if len(candidates) >= effective_max:
                break

    if not candidates:
        return f"No YouTube videos found for '{query_or_url}'."

    parts: list[str] = []
    for c in candidates:
        vid_id = c["id"]
        title  = c["title"]
        url    = c["url"]
        try:
            text, used_auto = _fetch_single_transcript(vid_id, title)
        except TranscriptsDisabled:
            parts.append(f"[Video: {title}]\nURL: {url}\nTranscripts are disabled for this video.\n")
            continue
        except NoTranscriptFound:
            parts.append(f"[Video: {title}]\nURL: {url}\nNo English transcript available.\n")
            continue
        except Exception as exc:
            parts.append(f"[Video: {title}]\nURL: {url}\nError fetching transcript: {exc}\n")
            continue

        if used_auto and skip_auto:
            _log.info(
                "youtube_transcript: skipping auto-generated captions for '%s' (%s) per settings",
                title, vid_id,
            )
            parts.append(
                f"[Video: {title}]\nURL: {url}\n"
                "Skipped — only manually submitted transcripts are enabled in settings.\n"
            )
            continue

        if used_auto:
            _log.warning(
                "youtube_transcript: auto-generated captions used for '%s' (%s)", title, vid_id
            )
            _notify(
                title="Auto-captions used",
                detail=f"YouTube auto-generated captions were used for: {title!r} — accuracy may be lower.",
                level=WARNING,
                source="youtube_transcript",
                debounce_key=f"yt_auto:{vid_id}",
                debounce_secs=300.0,
            )

        caption_note = " [auto-generated captions]" if used_auto else ""
        parts.append(
            f"[Video: {title}]{caption_note}\n"
            f"URL: {url}\n\n"
            f"{text}\n"
        )

    return "\n---\n".join(parts) if parts else f"No transcripts retrieved for '{query_or_url}'."


@tool(
    "arxiv_search",
    description=(
        "Search arXiv for scientific papers by topic, keyword, or research question. "
        "Returns title, authors, published date, abstract, and a link to the paper. "
        "Use visit_url on the returned link to read the full paper. "
        "Best for academic research, cutting-edge findings, and technical deep-dives."
    ),
)
def arxiv_search(query: str, max_results: int = 5) -> str:
    """Search arXiv and return structured paper summaries."""
    ts = get_tool_settings()
    cfg = ts.get("arxiv", {})
    default_max = int(cfg.get("default_max_results", 5))
    limit       = int(cfg.get("max_results_limit", 15))
    effective   = min(max_results if max_results != 5 else default_max, limit)
    try:
        client = arxiv.Client()
        search = arxiv.Search(
            query=query,
            max_results=effective,
            sort_by=arxiv.SortCriterion.Relevance,
        )
        results = list(client.results(search))
    except Exception as exc:
        return f"Error searching arXiv for '{query}': {exc}"

    if not results:
        return f"No arXiv papers found for '{query}'."

    lines = [
        "--- arXiv Search Results ---",
        f"Query: {query}",
        f"Returned {len(results)} papers:",
        "",
    ]
    for i, paper in enumerate(results, 1):
        authors = ", ".join(a.name for a in paper.authors[:4])
        if len(paper.authors) > 4:
            authors += " et al."
        lines += [
            f"{i}. {paper.title}",
            f"   Authors:   {authors}",
            f"   Published: {paper.published.strftime('%Y-%m-%d') if paper.published else 'N/A'}",
            f"   Link:      {paper.entry_id}",
            f"   Abstract:  {paper.summary.strip()[:600]}",
            "",
        ]
    return "\n".join(lines)


# ── Public registry ───────────────────────────────────────────────────────────

ALL_TOOLS = [
    web_search,
    wiki_search,
    visit_url,
    news_search,
    youtube_transcript,
    arxiv_search,
    save_text_to_file,
    create_slides,
]
TOOL_MAP: dict[str, object] = {t.name: t for t in ALL_TOOLS}

