English | [Chinese Edition](../zh/qiye-guanwang-geo-zicha-buzhou.md)

# How to Audit B2B and Export Websites for AI Search (GEO) Readiness: A 4-Stage Practical Guide

This handbook pairs executive acceptance criteria with repeatable command-line checks powered by `geo_audit.py`. It is designed for manufacturing leaders, export marketing managers, and web engineering teams who want their owned-domain websites to remain legible to both human buyers and automated retrieval tools across traditional search and AI search platforms.

---

## Stage 1: Verify Crawlable Source HTML and Semantic Tables

### What Business Stakeholders Review
Open any high-intent capability page, specification sheet, or buyer FAQ page with images disabled. Confirm that a first-time buyer can still read what the company manufactures or delivers, which standards apply, and how offerings compare without relying on promotional banners or embedded PDF screenshots.

### Engineering Check Command
```bash
python geo_audit.py --file build/capabilities.html
```

### Key Rules and Pass Criteria
- **`HTML-01` (Initial HTML Copy)**: The raw HTTP response delivers substantial visible text rather than an empty container populated only after client-side script execution.
- **`HTML-02` (Continuous Outline)**: Exactly one descriptive `<h1>` exists, followed by continuous `<h2>` and `<h3>` sections without skipped heading levels.
- **`HTML-03` (Accessible Tables)**: Comparison matrices use native HTML `<table>` elements with `<th scope="col">` (or `row`) headers plus a `<caption>` or `aria-label` so text splitters preserve column context.
- **`HTML-04` & `HTML-05` (Metadata & Markup Hygiene)**: Every indexable page publishes `<title>`, `<meta name="description">`, and `<link rel="canonical">`, while visible copy stays free of unrendered Markdown syntax.

---

## Stage 2: Lock Legal Entity Identity and Structured Graph Pointers

### What Business Stakeholders Review
Audit whether the registered legal entity name, short brand name, canonical HTTPS domain, and official email appear identically across the homepage, product lines, and contact pages. Inconsistent spelling or outdated former brand names increase misattribution risk in automated summaries.

### Engineering Check Command
```bash
python geo_audit.py --file build/capabilities.html --json
```

### Key Rules and Pass Criteria
- **`SCHEMA-01` (Valid JSON-LD)**: Every `<script type="application/ld+json">` block parses cleanly and references `https://schema.org`.
- **`SCHEMA-02` (Single Anchored Organization)**: Publish one authoritative `Organization` entry carrying a stable `@id`, exact `legalName`, `name`, and canonical `url`. Avoid emitting multiple conflicting `Organization` blocks on the same page.
- **`SCHEMA-03` (Closed Internal References)**: Subpage records (`WebPage`, `Article`, `Service`, `FAQPage`) link back via `{"@id": "https://example.com/#organization"}` so graph pointers resolve cleanly without dangling fragments.

---

## Stage 3: Maintain a Versioned Enterprise Fact Manifest

### What Business Stakeholders Review
Before rewriting website copy, assign a clear internal owner to maintain one shared factual record covering:
1. Official legal entity names per target market locale.
2. What each active business line explicitly covers (`in_scope`) and explicitly declines (`out_of_scope`).
3. Measurable standards, certifications, or test reports (`verifiable_evidence`) backing each capability.
4. When a qualified reviewer last verified the record (`verified_on`).

Documenting explicit exclusions helps procurement teams filter fit quickly and prevents AI assistants from over-generalizing specialized industrial capabilities.

### Engineering Check Command
```bash
python geo_audit.py \
  --manifest examples/sample-fact-manifest.json \
  --max-age-days 180
```

### Key Rules and Pass Criteria
- **`FACT-01` & `FACT-02`**: Organization identity fields are complete and English legal names/aliases remain free of non-Latin leakage.
- **`FACT-03`**: Every active offering supplies non-empty `in_scope`, `out_of_scope`, and `verifiable_evidence` lists.
- **`FACT-04`**: Settlement units use three-letter ISO 4217 currency codes (`CNY`, `USD`, `EUR`) instead of ambiguous glyphs.
- **`FACT-05`**: Every `verified_on` timestamp is a valid historical date inside the configured review window, flagging neglected specs automatically in CI.

---

## Stage 4: Guard Locale Purity, Crawler Rules, and Machine Indexes

### What Business Stakeholders Review
Export websites frequently serve domestic and international audiences under one domain. Verify that overseas language directories remain culturally and linguistically consistent—no untranslated footer notices, no mixed-language metadata, and no domestic-only identifiers on English routes. Confirm also that staging or sandbox pages stay blocked from public search indexes while commercial pages remain open.

### Engineering Check Command
```bash
python geo_audit.py --url https://example.com/en/capabilities --en --strict
```

### Key Rules and Pass Criteria
- **`LOCALE-01` – `LOCALE-03`**: English HTML body text, `<title>`, `<meta description>`, and JSON-LD payloads contain zero CJK characters, zero full-width punctuation, and zero ambiguous yen/yuan symbols.
- **`NET-01` & `NET-02`**: Commercial routes respond with `HTTP 200`, and `/robots.txt` avoids accidental site-wide `Disallow: /` rules.
- **`NET-03`**: Optional `/llms.txt` or `/llms-en.txt` primary directory files remain concise (within the 20 KB budget) and display an explicit ISO `YYYY-MM-DD` revision date.

---

## Common Missteps vs. Practical Fixes

| Frequent Issue | Observable Symptom | Recommended Engineering Fix |
| :--- | :--- | :--- |
| Key specs locked inside PNG/JPG charts | Buyers and crawlers cannot extract tolerances or MOQ thresholds | Convert charts into native HTML tables with `<th scope="col">` and concise captions |
| Blanket `Disallow: /` left from staging | Entire production domain vanishes from search and AI assistants | Publish explicit allow rules for public sections while keeping test paths isolated with `noindex` |
| Mixed Chinese strings inside English JSON-LD | International search systems misclassify page language or company name | Separate locale entity records and run `--en` in pre-release CI checks |
| Mechanical daily timestamp resets | Crawlers lose confidence in freshness signals across unchanged pages | Update `verified_on` only when a human reviewer confirms actual factual changes |

---

## Ongoing Verification Cadence

Rather than treating GEO readiness as a one-off launch checklist, schedule a lightweight quarterly review:
1. Business owners review the canonical JSON manifest and refresh `verified_on` for verified updates.
2. Engineering runs `geo_audit.py` with `--en --strict` inside automated build checks on every deployment.
3. Marketing samples realistic buyer prompts across major search and AI search platforms to log factual gaps and feed corrections back into the manifest.

*Compliance note: Search indexing and generative citation selection are controlled independently by each search and AI search platform. This guide outlines verifiable engineering practices without claiming or promising fixed rankings or placement.*
