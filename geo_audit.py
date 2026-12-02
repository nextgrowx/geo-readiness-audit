#!/usr/bin/env python3
"""Zero-dependency CLI toolkit for auditing corporate website GEO readiness.

Evaluates initial HTML readability, structured entity references (JSON-LD),
English locale and ISO 4217 currency purity, canonical enterprise fact
manifests, and optional live crawler discovery endpoints (/robots.txt and
/llms.txt).

Requires Python 3.8+ standard library only.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
import urllib.error
from urllib.parse import urljoin, urlparse
import urllib.request

__version__ = "1.0.0"

EXIT_PASS = 0
EXIT_INPUT_ERROR = 1
EXIT_AUDIT_FAILED = 2

MIN_INITIAL_TEXT_CHARS = 120
DEFAULT_REVIEW_CYCLE_DAYS = 180
DEFAULT_LLMS_MAX_BYTES = 20480

CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
FULLWIDTH_PUNCT_RE = re.compile(r"[\u3000-\u303f\uff01-\uff5e]")
AMBIGUOUS_YEN_RE = re.compile(r"[\u00a5\uffe5]")
ISO_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
HTTPS_DOMAIN_RE = re.compile(r"^https://[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}(/.*)?$")
EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
RAW_MD_LINK_RE = re.compile(r"\[[^\[\]\n]{2,80}\]\(https?://[^\s)]+\)")
RAW_MD_BOLD_RE = re.compile(r"\*\*[^*\n]{2,60}\*\*")
LLMS_DATE_RE = re.compile(r"\b20\d{2}-\d{2}-\d{2}\b")


@dataclass
class TableMetrics:
    """Semantic accessibility metrics extracted for a single HTML table."""

    header_cells: int = 0
    scoped_headers: int = 0
    has_caption: bool = False
    has_aria_label: bool = False


@dataclass
class HtmlSnapshot:
    """Normalized structural view extracted from a raw HTML document."""

    html_lang: str = ""
    title: str = ""
    meta_description: str = ""
    meta_robots: str = ""
    canonical_url: str = ""
    hreflang_links: List[Tuple[str, str]] = field(default_factory=list)
    plain_text_alternates: List[str] = field(default_factory=list)
    headings: List[Tuple[int, str]] = field(default_factory=list)
    visible_text: str = ""
    tables: List[TableMetrics] = field(default_factory=list)
    json_ld_blocks: List[str] = field(default_factory=list)


@dataclass
class AuditFinding:
    """Single rule evaluation output."""

    rule_id: str
    category: str
    status: str  # "PASS", "WARN", or "FAIL"
    summary: str
    details: List[str] = field(default_factory=list)


@dataclass
class AuditReport:
    """Aggregated audit outcome for CLI text or JSON rendering."""

    tool_version: str
    target: str
    mode: str
    passed: bool
    strict_mode: bool
    counts: Dict[str, int]
    findings: List[AuditFinding]
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize report into a plain dictionary."""
        return {
            "tool_version": self.tool_version,
            "target": self.target,
            "mode": self.mode,
            "passed": self.passed,
            "strict_mode": self.strict_mode,
            "counts": self.counts,
            "metadata": self.metadata,
            "findings": [asdict(item) for item in self.findings],
        }

    def format_text(self) -> str:
        """Render a concise human-readable audit summary."""
        outcome = "PASS" if self.passed else "FAIL"
        lines = [
            f"GEO Readiness Audit v{self.tool_version} [{outcome}]",
            f"Target : {self.target}",
            f"Mode   : {self.mode}",
            (
                f"Summary: {self.counts['PASS']} PASS | "
                f"{self.counts['WARN']} WARN | {self.counts['FAIL']} FAIL"
            ),
            "-" * 72,
        ]
        for finding in self.findings:
            lines.append(
                f"[{finding.status:<4}] {finding.rule_id:<9} "
                f"({finding.category}) {finding.summary}"
            )
            for detail in finding.details:
                lines.append(f"       - {detail}")
        return "\n".join(lines)


class HtmlSnapshotExtractor(HTMLParser):
    """Streaming standard-library HTML parser for GEO readiness signals."""

    SKIP_TEXT_TAGS = frozenset({"script", "style", "noscript", "svg", "template"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.snapshot = HtmlSnapshot()
        self._skip_depth = 0
        self._in_title = False
        self._title_parts: List[str] = []
        self._in_json_ld = False
        self._json_ld_parts: List[str] = []
        self._heading_level: Optional[int] = None
        self._heading_parts: List[str] = []
        self._text_parts: List[str] = []
        self._table_stack: List[TableMetrics] = []

    def handle_starttag(
        self, tag: str, attrs: List[Tuple[str, Optional[str]]]
    ) -> None:
        low = tag.lower()
        attr_map = {k.lower(): (v or "").strip() for k, v in attrs}

        if low == "html" and not self.snapshot.html_lang:
            self.snapshot.html_lang = attr_map.get("lang", "")

        elif low == "title":
            self._in_title = True
            self._title_parts = []

        elif low == "meta":
            name = attr_map.get("name", "").lower()
            content = attr_map.get("content", "")
            if name == "description" and not self.snapshot.meta_description:
                self.snapshot.meta_description = content
            elif name == "robots" and not self.snapshot.meta_robots:
                self.snapshot.meta_robots = content

        elif low == "link":
            rel_tokens = {
                tok.lower() for tok in attr_map.get("rel", "").split() if tok
            }
            href = attr_map.get("href", "")
            if "canonical" in rel_tokens and href and not self.snapshot.canonical_url:
                self.snapshot.canonical_url = href
            if "alternate" in rel_tokens and href:
                hreflang = attr_map.get("hreflang", "")
                link_type = attr_map.get("type", "").lower()
                if hreflang:
                    self.snapshot.hreflang_links.append((hreflang, href))
                if link_type == "text/plain":
                    self.snapshot.plain_text_alternates.append(href)

        elif low == "script":
            script_type = attr_map.get("type", "").split(";")[0].strip().lower()
            if script_type == "application/ld+json":
                self._in_json_ld = True
                self._json_ld_parts = []
            else:
                self._skip_depth += 1

        elif low in self.SKIP_TEXT_TAGS:
            self._skip_depth += 1

        elif len(low) == 2 and low[0] == "h" and low[1] in "123456":
            self._heading_level = int(low[1])
            self._heading_parts = []

        elif low == "table":
            has_aria = bool(
                attr_map.get("aria-labelledby") or attr_map.get("aria-label")
            )
            metrics = TableMetrics(has_aria_label=has_aria)
            self._table_stack.append(metrics)

        elif low == "caption" and self._table_stack:
            self._table_stack[-1].has_caption = True

        elif low == "th" and self._table_stack:
            current = self._table_stack[-1]
            current.header_cells += 1
            if attr_map.get("scope", "").lower() in ("col", "row", "colgroup", "rowgroup"):
                current.scoped_headers += 1

    def handle_endtag(self, tag: str) -> None:
        low = tag.lower()

        if low == "title" and self._in_title:
            self.snapshot.title = " ".join("".join(self._title_parts).split())
            self._in_title = False

        elif low == "script" and self._in_json_ld:
            raw_block = "".join(self._json_ld_parts).strip()
            if raw_block:
                self.snapshot.json_ld_blocks.append(raw_block)
            self._in_json_ld = False

        elif low in self.SKIP_TEXT_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1

        elif (
            self._heading_level is not None
            and low == f"h{self._heading_level}"
        ):
            text = " ".join("".join(self._heading_parts).split())
            self.snapshot.headings.append((self._heading_level, text))
            self._heading_level = None

        elif low == "table" and self._table_stack:
            finished = self._table_stack.pop()
            self.snapshot.tables.append(finished)

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._title_parts.append(data)
            return
        if self._in_json_ld:
            self._json_ld_parts.append(data)
            return
        if self._skip_depth > 0:
            return
        cleaned = " ".join(data.split())
        if cleaned:
            self._text_parts.append(cleaned)
            if self._heading_level is not None:
                self._heading_parts.append(cleaned)

    def finalize(self) -> HtmlSnapshot:
        """Flush buffered text and return the immutable snapshot."""
        while self._table_stack:
            self.snapshot.tables.append(self._table_stack.pop())
        self.snapshot.visible_text = " ".join(self._text_parts).strip()
        return self.snapshot


def parse_html_snapshot(html_text: str) -> HtmlSnapshot:
    """Parse raw HTML into an HtmlSnapshot without executing scripts."""
    extractor = HtmlSnapshotExtractor()
    extractor.feed(html_text)
    extractor.close()
    return extractor.finalize()


def evaluate_html_readability(snapshot: HtmlSnapshot) -> List[AuditFinding]:
    """Evaluate initial HTML text availability, headings, tables, and metadata."""
    findings: List[AuditFinding] = []

    text_len = len(snapshot.visible_text)
    if text_len >= MIN_INITIAL_TEXT_CHARS:
        findings.append(
            AuditFinding(
                rule_id="HTML-01",
                category="html",
                status="PASS",
                summary=f"Initial HTML contains {text_len} visible characters without script execution.",
            )
        )
    else:
        findings.append(
            AuditFinding(
                rule_id="HTML-01",
                category="html",
                status="FAIL",
                summary=(
                    f"Initial HTML exposes only {text_len} visible characters "
                    f"(minimum {MIN_INITIAL_TEXT_CHARS})."
                ),
                details=[
                    "Ensure primary headings, factual summaries, and comparison tables render inside the initial HTTP HTML response."
                ],
            )
        )

    h1_items = [text for level, text in snapshot.headings if level == 1 and text]
    skips: List[str] = []
    prev_level = 0
    for level, text in snapshot.headings:
        if prev_level and level > prev_level + 1:
            skips.append(f"h{prev_level} -> h{level} ('{text[:40]}')")
        prev_level = level

    if len(h1_items) == 1 and not skips:
        findings.append(
            AuditFinding(
                rule_id="HTML-02",
                category="html",
                status="PASS",
                summary=f"Heading outline is continuous with one primary H1 ({len(snapshot.headings)} headings total).",
            )
        )
    elif len(h1_items) != 1:
        findings.append(
            AuditFinding(
                rule_id="HTML-02",
                category="html",
                status="FAIL",
                summary=f"Expected exactly 1 non-empty H1 heading, found {len(h1_items)}.",
                details=[f"Heading level skip: {s}" for s in skips],
            )
        )
    else:
        findings.append(
            AuditFinding(
                rule_id="HTML-02",
                category="html",
                status="WARN",
                summary="Single H1 found, but heading outline skips intermediate levels.",
                details=[f"Heading level skip: {s}" for s in skips],
            )
        )

    if not snapshot.tables:
        findings.append(
            AuditFinding(
                rule_id="HTML-03",
                category="html",
                status="PASS",
                summary="No HTML tables present on this page (table check skipped).",
            )
        )
    else:
        table_issues: List[str] = []
        for idx, tbl in enumerate(snapshot.tables, start=1):
            if tbl.header_cells == 0:
                table_issues.append(f"Table #{idx} has no <th> header cells.")
            elif tbl.scoped_headers < tbl.header_cells:
                table_issues.append(
                    f"Table #{idx} has {tbl.scoped_headers}/{tbl.header_cells} <th> cells with explicit scope attributes."
                )
            if not (tbl.has_caption or tbl.has_aria_label):
                table_issues.append(
                    f"Table #{idx} lacks both <caption> and aria-labelledby/aria-label context."
                )
        if not table_issues:
            findings.append(
                AuditFinding(
                    rule_id="HTML-03",
                    category="html",
                    status="PASS",
                    summary=f"All {len(snapshot.tables)} HTML table(s) expose scoped headers and accessible titles.",
                )
            )
        else:
            has_headerless = any(t.header_cells == 0 for t in snapshot.tables)
            findings.append(
                AuditFinding(
                    rule_id="HTML-03",
                    category="html",
                    status="FAIL" if has_headerless else "WARN",
                    summary="HTML table semantics can be strengthened to preserve column context during text chunking.",
                    details=table_issues,
                )
            )

    meta_missing: List[str] = []
    meta_notes: List[str] = []
    if not snapshot.title:
        meta_missing.append("Missing <title> element.")
    if not snapshot.meta_description:
        meta_missing.append("Missing <meta name='description'> content.")
    if not snapshot.canonical_url:
        meta_missing.append("Missing <link rel='canonical'> URL.")
    if "noindex" in snapshot.meta_robots.lower():
        meta_notes.append(
            f"Page declares robots='{snapshot.meta_robots}'; confirm whether exclusion from search indexes is intentional."
        )

    if not meta_missing and not meta_notes:
        findings.append(
            AuditFinding(
                rule_id="HTML-04",
                category="html",
                status="PASS",
                summary="Title, meta description, and canonical link are present.",
            )
        )
    elif meta_missing:
        findings.append(
            AuditFinding(
                rule_id="HTML-04",
                category="html",
                status="FAIL",
                summary="Core document metadata is incomplete.",
                details=meta_missing + meta_notes,
            )
        )
    else:
        findings.append(
            AuditFinding(
                rule_id="HTML-04",
                category="html",
                status="WARN",
                summary="Core metadata is present, with indexing directives to confirm.",
                details=meta_notes,
            )
        )

    md_leaks: List[str] = []
    for match in RAW_MD_LINK_RE.finditer(snapshot.visible_text):
        md_leaks.append(f"Raw Markdown link syntax in body: {match.group(0)[:60]}")
    for match in RAW_MD_BOLD_RE.finditer(snapshot.visible_text):
        md_leaks.append(f"Raw Markdown bold markers in body: {match.group(0)[:60]}")

    if not md_leaks:
        findings.append(
            AuditFinding(
                rule_id="HTML-05",
                category="html",
                status="PASS",
                summary="No raw Markdown syntax leaked into rendered page text.",
            )
        )
    else:
        findings.append(
            AuditFinding(
                rule_id="HTML-05",
                category="html",
                status="FAIL",
                summary=f"Detected {len(md_leaks)} raw Markdown artifact(s) inside visible HTML copy.",
                details=md_leaks[:5],
            )
        )

    return findings


def _flatten_json_ld_records(payload: Any) -> List[Dict[str, Any]]:
    """Flatten top-level JSON-LD dictionaries, lists, and @graph containers."""
    records: List[Dict[str, Any]] = []
    if isinstance(payload, list):
        for item in payload:
            records.extend(_flatten_json_ld_records(item))
    elif isinstance(payload, dict):
        graph = payload.get("@graph")
        if isinstance(graph, list):
            for entry in graph:
                if isinstance(entry, dict):
                    records.append(entry)
        else:
            records.append(payload)
    return records


def _record_has_type(record: Dict[str, Any], target_type: str) -> bool:
    """Check whether a JSON-LD record declares target_type (string or list)."""
    raw_type = record.get("@type")
    if isinstance(raw_type, str):
        return raw_type == target_type
    if isinstance(raw_type, list):
        return target_type in raw_type
    return False


def evaluate_structured_data(snapshot: HtmlSnapshot) -> List[AuditFinding]:
    """Validate JSON-LD syntax, Organization anchoring, and @id pointer integrity."""
    findings: List[AuditFinding] = []
    if not snapshot.json_ld_blocks:
        findings.append(
            AuditFinding(
                rule_id="SCHEMA-01",
                category="schema",
                status="FAIL",
                summary="No application/ld+json structured data blocks found in initial HTML.",
            )
        )
        return findings

    parse_errors: List[str] = []
    context_notes: List[str] = []
    all_records: List[Dict[str, Any]] = []

    for idx, raw_block in enumerate(snapshot.json_ld_blocks, start=1):
        try:
            parsed = json.loads(raw_block)
        except json.JSONDecodeError as exc:
            parse_errors.append(f"JSON-LD block #{idx} failed JSON parsing: {exc.msg}")
            continue
        if isinstance(parsed, dict):
            ctx = str(parsed.get("@context", ""))
            if not ctx.startswith("https://schema.org"):
                context_notes.append(
                    f"JSON-LD block #{idx} uses @context='{ctx or 'missing'}'; prefer 'https://schema.org'."
                )
        all_records.extend(_flatten_json_ld_records(parsed))

    if parse_errors:
        findings.append(
            AuditFinding(
                rule_id="SCHEMA-01",
                category="schema",
                status="FAIL",
                summary="One or more JSON-LD blocks contain invalid JSON syntax.",
                details=parse_errors + context_notes,
            )
        )
    elif context_notes:
        findings.append(
            AuditFinding(
                rule_id="SCHEMA-01",
                category="schema",
                status="WARN",
                summary=f"Parsed {len(snapshot.json_ld_blocks)} JSON-LD block(s) with @context normalization notes.",
                details=context_notes,
            )
        )
    else:
        findings.append(
            AuditFinding(
                rule_id="SCHEMA-01",
                category="schema",
                status="PASS",
                summary=f"Parsed {len(snapshot.json_ld_blocks)} valid JSON-LD block(s) using https://schema.org.",
            )
        )

    org_records = [r for r in all_records if _record_has_type(r, "Organization")]
    if not org_records:
        findings.append(
            AuditFinding(
                rule_id="SCHEMA-02",
                category="schema",
                status="FAIL",
                summary="No Organization record declared in JSON-LD.",
                details=[
                    "Declare a single authoritative Organization record with @id, legalName, name, and url."
                ],
            )
        )
    else:
        org_issues: List[str] = []
        distinct_ids: Set[str] = set()
        for idx, org in enumerate(org_records, start=1):
            org_id = str(org.get("@id", "")).strip()
            legal_name = str(org.get("legalName", "")).strip()
            org_url = str(org.get("url", "")).strip()
            if not org_id:
                org_issues.append(f"Organization record #{idx} is missing a stable @id anchor.")
            else:
                distinct_ids.add(org_id)
            if not legal_name:
                org_issues.append(f"Organization record #{idx} is missing legalName.")
            if not org_url:
                org_issues.append(f"Organization record #{idx} is missing canonical url.")
        if len(org_records) > 1:
            org_issues.append(
                f"Detected {len(org_records)} Organization records on the same page; consolidate into one anchored entry referenced via @id."
            )
        if not org_issues:
            findings.append(
                AuditFinding(
                    rule_id="SCHEMA-02",
                    category="schema",
                    status="PASS",
                    summary=f"Single anchored Organization record found ({next(iter(distinct_ids))}).",
                )
            )
        else:
            missing_critical = any(
                not str(o.get("legalName", "")).strip() or not str(o.get("url", "")).strip()
                for o in org_records
            )
            findings.append(
                AuditFinding(
                    rule_id="SCHEMA-02",
                    category="schema",
                    status="FAIL" if missing_critical else "WARN",
                    summary="Organization entity anchoring has consistency issues.",
                    details=org_issues,
                )
            )

    declared_ids = {
        str(rec.get("@id", "")).strip()
        for rec in all_records
        if str(rec.get("@id", "")).strip()
    }
    dangling_refs: List[str] = []
    checked_refs = 0
    pointer_keys = ("publisher", "provider", "author", "isPartOf", "mainEntityOfPage")
    for rec in all_records:
        for key in pointer_keys:
            val = rec.get(key)
            if isinstance(val, dict) and set(val.keys()) == {"@id"}:
                ref_id = str(val["@id"]).strip()
                checked_refs += 1
                if "#" in ref_id and ref_id not in declared_ids:
                    dangling_refs.append(
                        f"Property '{key}' references '{ref_id}', which is not declared in this page's JSON-LD graph."
                    )

    if not dangling_refs:
        findings.append(
            AuditFinding(
                rule_id="SCHEMA-03",
                category="schema",
                status="PASS",
                summary=f"Verified {checked_refs} internal @id pointer reference(s) with no dangling anchors.",
            )
        )
    else:
        findings.append(
            AuditFinding(
                rule_id="SCHEMA-03",
                category="schema",
                status="WARN",
                summary=f"Found {len(dangling_refs)} internal @id reference(s) without a matching local declaration.",
                details=dangling_refs,
            )
        )

    return findings


def evaluate_english_purity(snapshot: HtmlSnapshot) -> List[AuditFinding]:
    """Verify English pages and JSON-LD remain free of CJK, full-width punctuation, and yen glyphs."""
    findings: List[AuditFinding] = []
    combined_json_ld = "\n".join(snapshot.json_ld_blocks)

    cjk_hits: List[str] = []
    if CJK_RE.search(snapshot.visible_text):
        cjk_hits.append("Visible English HTML text contains CJK ideographs.")
    if CJK_RE.search(snapshot.title) or CJK_RE.search(snapshot.meta_description):
        cjk_hits.append("HTML title or meta description contains CJK ideographs.")
    if CJK_RE.search(combined_json_ld):
        cjk_hits.append("Embedded JSON-LD payload contains CJK ideographs.")

    if not cjk_hits:
        findings.append(
            AuditFinding(
                rule_id="LOCALE-01",
                category="locale",
                status="PASS",
                summary="Zero CJK characters detected across English HTML text, metadata, and JSON-LD.",
            )
        )
    else:
        findings.append(
            AuditFinding(
                rule_id="LOCALE-01",
                category="locale",
                status="FAIL",
                summary="Detected cross-locale CJK characters inside an English document.",
                details=cjk_hits,
            )
        )

    fw_hits: List[str] = []
    if FULLWIDTH_PUNCT_RE.search(snapshot.visible_text):
        fw_hits.append("Visible English HTML text contains full-width punctuation.")
    if FULLWIDTH_PUNCT_RE.search(combined_json_ld):
        fw_hits.append("Embedded JSON-LD payload contains full-width punctuation.")

    if not fw_hits:
        findings.append(
            AuditFinding(
                rule_id="LOCALE-02",
                category="locale",
                status="PASS",
                summary="Zero full-width punctuation leaks detected in English output.",
            )
        )
    else:
        findings.append(
            AuditFinding(
                rule_id="LOCALE-02",
                category="locale",
                status="FAIL",
                summary="Detected full-width punctuation in English page output.",
                details=fw_hits,
            )
        )

    yen_hits: List[str] = []
    if AMBIGUOUS_YEN_RE.search(snapshot.visible_text):
        yen_hits.append(
            "Visible English copy contains an ambiguous currency sign (U+00A5/U+FFE5); replace with ISO 4217 code such as CNY or JPY."
        )
    if AMBIGUOUS_YEN_RE.search(combined_json_ld):
        yen_hits.append(
            "JSON-LD payload contains an ambiguous currency sign (U+00A5/U+FFE5); use ISO 4217 codes."
        )

    if not yen_hits:
        findings.append(
            AuditFinding(
                rule_id="LOCALE-03",
                category="locale",
                status="PASS",
                summary="Zero ambiguous yen/yuan currency signs detected in English content.",
            )
        )
    else:
        findings.append(
            AuditFinding(
                rule_id="LOCALE-03",
                category="locale",
                status="FAIL",
                summary="Ambiguous currency symbol found in English content.",
                details=yen_hits,
            )
        )

    return findings


def evaluate_fact_manifest(
    manifest: Dict[str, Any],
    reference_date: Optional[date] = None,
    max_age_override: Optional[int] = None,
) -> List[AuditFinding]:
    """Audit an enterprise canonical fact manifest against five governance rules."""
    findings: List[AuditFinding] = []
    today = reference_date or date.today()

    org = manifest.get("organization")
    org_errors: List[str] = []
    if not isinstance(org, dict):
        org_errors.append("Missing top-level 'organization' object.")
        org = {}
    else:
        if not str(org.get("brand_name", "")).strip():
            org_errors.append("organization.brand_name must be a non-empty string.")
        domain = str(org.get("primary_domain", "")).strip()
        if not HTTPS_DOMAIN_RE.match(domain):
            org_errors.append(
                "organization.primary_domain must be a valid https:// canonical domain."
            )
        email = str(org.get("contact_email", "")).strip()
        if not EMAIL_RE.match(email):
            org_errors.append("organization.contact_email must be a valid email address.")
        entities = org.get("legal_entities")
        if not isinstance(entities, list) or not entities:
            org_errors.append("organization.legal_entities must contain at least one entry.")

    if not org_errors:
        findings.append(
            AuditFinding(
                rule_id="FACT-01",
                category="manifest",
                status="PASS",
                summary="Organization identity block contains brand name, legal entities, HTTPS domain, and contact email.",
            )
        )
    else:
        findings.append(
            AuditFinding(
                rule_id="FACT-01",
                category="manifest",
                status="FAIL",
                summary="Organization identity block is incomplete or malformed.",
                details=org_errors,
            )
        )

    locale_errors: List[str] = []
    for idx, entry in enumerate(org.get("legal_entities") or [], start=1):
        if not isinstance(entry, dict):
            locale_errors.append(f"legal_entities[{idx}] must be an object.")
            continue
        loc = str(entry.get("locale", "")).strip()
        reg_name = str(entry.get("registered_name", "")).strip()
        if not loc or not reg_name:
            locale_errors.append(
                f"legal_entities[{idx}] must declare both 'locale' and 'registered_name'."
            )
            continue
        if loc.lower().startswith("en"):
            if CJK_RE.search(reg_name) or FULLWIDTH_PUNCT_RE.search(reg_name):
                locale_errors.append(
                    f"English legal_entities[{idx}] registered_name contains CJK or full-width characters."
                )
            for alias in entry.get("aliases") or []:
                alias_str = str(alias)
                if CJK_RE.search(alias_str) or FULLWIDTH_PUNCT_RE.search(alias_str):
                    locale_errors.append(
                        f"English legal_entities[{idx}] alias '{alias_str}' contains CJK or full-width characters."
                    )

    if not locale_errors:
        findings.append(
            AuditFinding(
                rule_id="FACT-02",
                category="manifest",
                status="PASS",
                summary="Locale-scoped legal entity entries passed purity validation.",
            )
        )
    else:
        findings.append(
            AuditFinding(
                rule_id="FACT-02",
                category="manifest",
                status="FAIL",
                summary="Locale legal entity validation failed.",
                details=locale_errors,
            )
        )

    offerings = manifest.get("offerings")
    scope_errors: List[str] = []
    currency_errors: List[str] = []
    freshness_errors: List[str] = []

    gov = manifest.get("governance") if isinstance(manifest.get("governance"), dict) else {}
    raw_cycle = gov.get("review_cycle_days", DEFAULT_REVIEW_CYCLE_DAYS)
    cycle_days = (
        max_age_override
        if max_age_override is not None
        else (int(raw_cycle) if isinstance(raw_cycle, int) and raw_cycle > 0 else DEFAULT_REVIEW_CYCLE_DAYS)
    )

    if not isinstance(offerings, list) or not offerings:
        scope_errors.append("Manifest must include at least one entry in 'offerings'.")
        offerings = []

    for idx, item in enumerate(offerings, start=1):
        if not isinstance(item, dict):
            scope_errors.append(f"offerings[{idx}] must be an object.")
            continue
        oid = str(item.get("id") or f"offering-{idx}")
        status = str(item.get("status", "")).strip()
        if status not in ("active", "deprecated"):
            scope_errors.append(f"[{oid}] status must be 'active' or 'deprecated'.")

        in_scope = item.get("in_scope")
        out_of_scope = item.get("out_of_scope")
        evidence = item.get("verifiable_evidence")
        if not isinstance(in_scope, list) or not in_scope:
            scope_errors.append(f"[{oid}] missing non-empty 'in_scope' list.")
        if not isinstance(out_of_scope, list) or not out_of_scope:
            scope_errors.append(f"[{oid}] missing non-empty 'out_of_scope' exclusion list.")
        if not isinstance(evidence, list) or not evidence:
            scope_errors.append(f"[{oid}] missing non-empty 'verifiable_evidence' array.")
        else:
            for e_idx, ev in enumerate(evidence, start=1):
                if (
                    not isinstance(ev, dict)
                    or not str(ev.get("standard_or_source", "")).strip()
                    or not str(ev.get("summary", "")).strip()
                ):
                    scope_errors.append(
                        f"[{oid}] verifiable_evidence[{e_idx}] requires 'standard_or_source' and 'summary'."
                    )

        currencies = item.get("settlement_currencies")
        if not isinstance(currencies, list) or not currencies:
            currency_errors.append(f"[{oid}] missing 'settlement_currencies' ISO 4217 list.")
        else:
            for cur in currencies:
                if not ISO_CURRENCY_RE.match(str(cur)):
                    currency_errors.append(
                        f"[{oid}] invalid ISO 4217 currency code '{cur}' (expected 3 uppercase letters)."
                    )

        item_locale = str(item.get("locale", "")).lower()
        if item_locale.startswith("en"):
            text_fields = [
                str(item.get("title", "")),
                str(item.get("summary", "")),
                " ".join(str(x) for x in (in_scope or [])),
                " ".join(str(x) for x in (out_of_scope or [])),
            ]
            joined = " ".join(text_fields)
            if CJK_RE.search(joined):
                currency_errors.append(
                    f"[{oid}] English offering contains CJK characters."
                )
            if FULLWIDTH_PUNCT_RE.search(joined):
                currency_errors.append(
                    f"[{oid}] English offering contains full-width punctuation."
                )
            if AMBIGUOUS_YEN_RE.search(joined):
                currency_errors.append(
                    f"[{oid}] English offering contains ambiguous yen/yuan glyph; use ISO 4217 code."
                )

        verified_raw = str(item.get("verified_on", "")).strip()
        if not ISO_DATE_RE.match(verified_raw):
            freshness_errors.append(
                f"[{oid}] verified_on '{verified_raw}' must use YYYY-MM-DD format."
            )
        else:
            try:
                verified_date = datetime.strptime(verified_raw, "%Y-%m-%d").date()
            except ValueError:
                freshness_errors.append(f"[{oid}] verified_on '{verified_raw}' is not a valid calendar date.")
            else:
                age_days = (today - verified_date).days
                if age_days < 0:
                    freshness_errors.append(
                        f"[{oid}] verified_on '{verified_raw}' is in the future relative to {today.isoformat()}."
                    )
                elif status == "active" and age_days > cycle_days:
                    freshness_errors.append(
                        f"[{oid}] verified_on '{verified_raw}' is {age_days} days old (policy limit: {cycle_days} days)."
                    )

    findings.append(
        AuditFinding(
            rule_id="FACT-03",
            category="manifest",
            status="PASS" if not scope_errors else "FAIL",
            summary=(
                f"All {len(offerings)} offering(s) declare symmetrical in-scope, out-of-scope, and evidence records."
                if not scope_errors
                else "Offering scope boundaries or evidence records are incomplete."
            ),
            details=scope_errors,
        )
    )

    findings.append(
        AuditFinding(
            rule_id="FACT-04",
            category="manifest",
            status="PASS" if not currency_errors else "FAIL",
            summary=(
                "Settlement currencies and English offering fields conform to ISO 4217 and purity rules."
                if not currency_errors
                else "Currency code or English locale purity violation detected in offerings."
            ),
            details=currency_errors,
        )
    )

    findings.append(
        AuditFinding(
            rule_id="FACT-05",
            category="manifest",
            status="PASS" if not freshness_errors else "FAIL",
            summary=(
                f"All active offerings were verified within the {cycle_days}-day review window (as of {today.isoformat()})."
                if not freshness_errors
                else "One or more offerings failed review timestamp freshness verification."
            ),
            details=freshness_errors,
        )
    )

    return findings


def evaluate_robots_txt(status: int, body: str) -> AuditFinding:
    """Assess /robots.txt reachability and detect accidental site-wide blocking."""
    if status != 200:
        return AuditFinding(
            rule_id="NET-02",
            category="crawler",
            status="WARN",
            summary=f"/robots.txt returned HTTP {status}; confirm crawler directives are explicitly published.",
        )
    blocks_all = False
    in_wildcard_agent = False
    for raw_line in body.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        key, val = [part.strip() for part in line.split(":", 1)]
        low_key = key.lower()
        if low_key == "user-agent":
            in_wildcard_agent = val == "*"
        elif low_key == "disallow" and in_wildcard_agent and val == "/":
            blocks_all = True
    if blocks_all:
        return AuditFinding(
            rule_id="NET-02",
            category="crawler",
            status="FAIL",
            summary="/robots.txt declares 'User-agent: *' with 'Disallow: /', blocking public crawlers.",
        )
    return AuditFinding(
        rule_id="NET-02",
        category="crawler",
        status="PASS",
        summary="/robots.txt returned HTTP 200 with no blanket site-wide Disallow rule.",
    )


def evaluate_llms_txt(
    url: str,
    status: int,
    body: str,
    max_bytes: int = DEFAULT_LLMS_MAX_BYTES,
) -> AuditFinding:
    """Assess /llms.txt presence, payload budget, and revision date presence."""
    if status != 200:
        return AuditFinding(
            rule_id="NET-03",
            category="crawler",
            status="WARN",
            summary=f"Machine index {url} returned HTTP {status} (optional but recommended for AI search platforms).",
        )
    size_bytes = len(body.encode("utf-8"))
    notes: List[str] = []
    if size_bytes > max_bytes:
        notes.append(
            f"Payload is {size_bytes} bytes, exceeding the {max_bytes}-byte primary index budget; consider splitting detail feeds."
        )
    if not LLMS_DATE_RE.search(body):
        notes.append(
            "No ISO YYYY-MM-DD revision date marker detected in /llms.txt header."
        )
    if not notes:
        return AuditFinding(
            rule_id="NET-03",
            category="crawler",
            status="PASS",
            summary=f"Machine index {url} returned HTTP 200 ({size_bytes} bytes) with a dated header.",
        )
    return AuditFinding(
        rule_id="NET-03",
        category="crawler",
        status="WARN",
        summary=f"Machine index {url} returned HTTP 200 ({size_bytes} bytes) with optimization notes.",
        details=notes,
    )


def fetch_remote_resource(url: str, timeout: int = 10) -> Tuple[int, str, str]:
    """Perform a read-only HTTP GET request using Python standard library."""
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": f"nextgrowx-geo-readiness-audit/{__version__} (+https://github.com/nextgrowx/geo-readiness-audit)",
            "Accept": "text/html, text/plain, application/json;q=0.9, */*;q=0.5",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200)
            body = resp.read().decode("utf-8", errors="replace")
            return int(status), body, ""
    except urllib.error.HTTPError as exc:
        return int(exc.code), "", f"HTTP {exc.code}"
    except Exception as exc:  # noqa: BLE001
        return 0, "", str(exc)


def audit_online_url(
    url: str, timeout: int = 10, enforce_en: bool = False
) -> Tuple[List[AuditFinding], Dict[str, Any]]:
    """Run live read-only HTTP checks on a target page, /robots.txt, and /llms.txt."""
    findings: List[AuditFinding] = []
    metadata: Dict[str, Any] = {"url": url}

    status, html_body, err = fetch_remote_resource(url, timeout=timeout)
    if status != 200:
        findings.append(
            AuditFinding(
                rule_id="NET-01",
                category="crawler",
                status="FAIL",
                summary=f"Target URL did not return HTTP 200 (status={status}).",
                details=[err] if err else [],
            )
        )
        return findings, metadata

    findings.append(
        AuditFinding(
            rule_id="NET-01",
            category="crawler",
            status="PASS",
            summary=f"Target URL returned HTTP 200 ({len(html_body.encode('utf-8'))} bytes).",
        )
    )

    snapshot = parse_html_snapshot(html_body)
    metadata["html_lang"] = snapshot.html_lang
    metadata["visible_text_chars"] = len(snapshot.visible_text)
    metadata["json_ld_blocks"] = len(snapshot.json_ld_blocks)

    findings.extend(evaluate_html_readability(snapshot))
    findings.extend(evaluate_structured_data(snapshot))
    if enforce_en or snapshot.html_lang.lower().startswith("en"):
        findings.extend(evaluate_english_purity(snapshot))

    parsed = urlparse(url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    robots_status, robots_body, _ = fetch_remote_resource(
        urljoin(origin, "/robots.txt"), timeout=timeout
    )
    findings.append(evaluate_robots_txt(robots_status, robots_body))

    llms_path = "/llms-en.txt" if enforce_en else "/llms.txt"
    llms_url = urljoin(origin, llms_path)
    llms_status, llms_body, _ = fetch_remote_resource(llms_url, timeout=timeout)
    if enforce_en and llms_status != 200:
        fallback_url = urljoin(origin, "/llms.txt")
        fb_status, fb_body, _ = fetch_remote_resource(fallback_url, timeout=timeout)
        if fb_status == 200:
            llms_url, llms_status, llms_body = fallback_url, fb_status, fb_body
    findings.append(evaluate_llms_txt(llms_url, llms_status, llms_body))

    return findings, metadata


def build_report(
    target: str,
    mode: str,
    findings: List[AuditFinding],
    strict_mode: bool = False,
    metadata: Optional[Dict[str, Any]] = None,
) -> AuditReport:
    """Summarize findings into an AuditReport with deterministic pass logic."""
    counts = {"PASS": 0, "WARN": 0, "FAIL": 0}
    for item in findings:
        counts[item.status] = counts.get(item.status, 0) + 1
    passed = counts["FAIL"] == 0 and (not strict_mode or counts["WARN"] == 0)
    return AuditReport(
        tool_version=__version__,
        target=target,
        mode=mode,
        passed=passed,
        strict_mode=strict_mode,
        counts=counts,
        findings=findings,
        metadata=metadata or {},
    )


def build_arg_parser() -> argparse.ArgumentParser:
    """Create CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="geo_audit.py",
        description=(
            "Audit corporate website HTML readability, JSON-LD entity anchoring, "
            "English locale purity, and enterprise fact manifests."
        ),
    )
    parser.add_argument(
        "--file",
        dest="html_file",
        help="Path to a local HTML file for offline structural and schema audit.",
    )
    parser.add_argument(
        "--manifest",
        dest="manifest_file",
        help="Path to a canonical enterprise fact manifest JSON file.",
    )
    parser.add_argument(
        "--url",
        dest="url",
        help="Optional live https:// URL for read-only online inspection.",
    )
    parser.add_argument(
        "--en",
        action="store_true",
        help="Enforce English locale purity checks (zero CJK, zero full-width punctuation, ISO currency codes).",
    )
    parser.add_argument(
        "--max-age-days",
        type=int,
        default=None,
        help="Override review freshness window in days for fact manifest checks.",
    )
    parser.add_argument(
        "--today",
        dest="today_str",
        default=None,
        help="Override current date (YYYY-MM-DD) for deterministic CI runs.",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=10,
        help="HTTP request timeout in seconds for --url mode (default: 10).",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Treat WARN findings as audit failures (exit code 2).",
    )
    parser.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        help="Print machine-readable JSON output.",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI entry point returning standardized exit codes (0 pass, 2 audit fail, 1 input error)."""
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if not any([args.html_file, args.manifest_file, args.url]):
        parser.error("Provide at least one target: --file, --manifest, or --url.")

    ref_date: Optional[date] = None
    if args.today_str:
        try:
            ref_date = datetime.strptime(args.today_str, "%Y-%m-%d").date()
        except ValueError:
            print(
                f"Input error: --today must use YYYY-MM-DD format, got '{args.today_str}'.",
                file=sys.stderr,
            )
            return EXIT_INPUT_ERROR

    findings: List[AuditFinding] = []
    modes: List[str] = []
    targets: List[str] = []
    metadata: Dict[str, Any] = {}

    if args.html_file:
        html_path = Path(args.html_file)
        if not html_path.is_file():
            print(f"Input error: HTML file not found: {html_path}", file=sys.stderr)
            return EXIT_INPUT_ERROR
        html_text = html_path.read_text(encoding="utf-8", errors="replace")
        snapshot = parse_html_snapshot(html_text)
        findings.extend(evaluate_html_readability(snapshot))
        findings.extend(evaluate_structured_data(snapshot))
        if args.en or snapshot.html_lang.lower().startswith("en"):
            findings.extend(evaluate_english_purity(snapshot))
        modes.append("offline-html")
        targets.append(str(html_path))
        metadata["html_lang"] = snapshot.html_lang
        metadata["visible_text_chars"] = len(snapshot.visible_text)

    if args.manifest_file:
        manifest_path = Path(args.manifest_file)
        if not manifest_path.is_file():
            print(
                f"Input error: manifest file not found: {manifest_path}",
                file=sys.stderr,
            )
            return EXIT_INPUT_ERROR
        try:
            manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            print(
                f"Input error: invalid JSON in {manifest_path}: {exc.msg}",
                file=sys.stderr,
            )
            return EXIT_INPUT_ERROR
        if not isinstance(manifest_data, dict):
            print("Input error: manifest root must be a JSON object.", file=sys.stderr)
            return EXIT_INPUT_ERROR
        findings.extend(
            evaluate_fact_manifest(
                manifest_data,
                reference_date=ref_date,
                max_age_override=args.max_age_days,
            )
        )
        modes.append("manifest")
        targets.append(str(manifest_path))

    if args.url:
        parsed_url = urlparse(args.url)
        if parsed_url.scheme not in ("http", "https") or not parsed_url.netloc:
            print(
                f"Input error: --url must be a valid http(s) URL, got '{args.url}'.",
                file=sys.stderr,
            )
            return EXIT_INPUT_ERROR
        online_findings, online_meta = audit_online_url(
            args.url, timeout=args.timeout, enforce_en=args.en
        )
        findings.extend(online_findings)
        metadata.update(online_meta)
        modes.append("online-url")
        targets.append(args.url)

    report = build_report(
        target=" + ".join(targets),
        mode="+".join(modes),
        findings=findings,
        strict_mode=args.strict,
        metadata=metadata,
    )

    if args.as_json:
        print(json.dumps(report.to_dict(), indent=2, ensure_ascii=True))
    else:
        print(report.format_text())

    return EXIT_PASS if report.passed else EXIT_AUDIT_FAILED


if __name__ == "__main__":
    raise SystemExit(main())
