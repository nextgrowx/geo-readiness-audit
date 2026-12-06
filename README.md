English | [简体中文](./README.zh-CN.md)

# geo-readiness-audit

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24900299.svg)](https://doi.org/10.5281/zenodo.24900299) [![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)

A zero-dependency Python 3.8+ CLI and JSON Schema toolkit for auditing whether corporate websites and multilingual export portals are ready for traditional search crawlers and AI search platforms.

Maintained by **NEXTGROWX** (**Hefei Chaolian Digital Technology Co., Ltd.**) under the MIT License.

---

## Why This Toolkit Exists

B2B buyers and procurement teams increasingly rely on AI assistants and AI search platforms to verify supplier names, product specifications, and delivery boundaries before sending an inquiry. When a corporate website hides key specifications inside screenshots, renders empty containers prior to script execution, mixes Chinese characters into English pages, or publishes inconsistent organization markup across subpages, automated retrieval pipelines routinely misattribute company names or specifications.

`geo-readiness-audit` converts Generative Search Optimization (GEO) readiness into deterministic, repeatable checks that engineering teams can run locally or inside CI pipelines before release.

---

## 30-Second Quickstart

Requires Python 3.8 or later with zero external packages to install.

```bash
# 1. Validate the sample enterprise fact manifest (offline)
python geo_audit.py --manifest examples/sample-fact-manifest.json --today 2026-12-01

# 2. Audit a local built HTML file with English locale purity enforced
python geo_audit.py --file path/to/exported-page.html --en

# 3. Combine offline HTML, fact manifest verification, and JSON output for CI
python geo_audit.py --file path/to/page.html --manifest examples/sample-fact-manifest.json --en --json

# 4. Run an optional read-only online inspection against a live page (/robots.txt & /llms.txt included)
python geo_audit.py --url https://example.com --en

# 5. Execute the built-in standard-library unit test suite
python -m unittest discover -s tests -v
```

---

## Four Core Audit Capabilities

| Audit Module | Rule IDs | What It Checks | Mode |
| :--- | :--- | :--- | :--- |
| **Initial HTML Readability & Semantics** | `HTML-01` – `HTML-05` | Non-empty initial HTML copy without script execution, single H1 & continuous heading outline, scoped HTML `<table>` headers (`<th scope>` + caption/ARIA label), title/description/canonical completeness, and raw Markdown syntax leakage detection. | Offline / Online |
| **Structured Entity Graph (JSON-LD)** | `SCHEMA-01` – `SCHEMA-03` | Valid `application/ld+json` syntax, `https://schema.org` context normalization, anchored `Organization` record (`@id`, `legalName`, `url`) without duplicate conflicting blocks, and internal `@id` pointer integrity. | Offline / Online |
| **English Locale & Currency Purity** | `LOCALE-01` – `LOCALE-03` | Zero CJK characters across English body text, metadata, and JSON-LD; zero full-width punctuation leakage; and detection of ambiguous single-character currency glyphs so export copy uses unambiguous ISO 4217 codes (`CNY`, `USD`, `EUR`). | Offline / Online (`--en`) |
| **Canonical Fact Manifest & Discovery** | `FACT-01` – `FACT-05`, `NET-01` – `NET-03` | Organization legal identity completeness, paired `in_scope` / `out_of_scope` boundaries, verifiable evidence citations, ISO currency codes, review freshness window (`verified_on`), plus optional live checks on `/robots.txt` and `/llms.txt` size/date hygiene. | Offline / Online |

---

## Canonical Fact Manifest Schema

Instead of editing legal names, certifications, and service boundaries independently across dozens of web templates, teams can maintain one version-controlled JSON manifest validated against:

- **Schema (JSON Schema Draft 2020-12)**: [`schemas/organization-fact-manifest.schema.json`](./schemas/organization-fact-manifest.schema.json)
- **Redacted Reference Example**: [`examples/sample-fact-manifest.json`](./examples/sample-fact-manifest.json)

Key governance principles enforced by the schema and CLI:
- **Locale-specific legal names** so English pages never leak non-Latin characters or domestic registration identifiers.
- **Symmetrical scope boundaries** pairing supported deliverables (`in_scope`) with explicit exclusions (`out_of_scope`).
- **Verifiable evidence references** attaching standard codes, test tolerances, or public documentation URLs directly to offerings.
- **Explicit human review dates (`verified_on`)** checked against `governance.review_cycle_days` so stale specifications fail CI rather than silently drifting.

---

## Exit Codes & CI Integration

| Exit Code | Meaning |
| :---: | :--- |
| `0` | Audit passed (`FAIL = 0`, and `WARN = 0` when `--strict` is active). |
| `2` | Audit failed one or more readiness rules (`FAIL > 0`, or `WARN > 0` under `--strict`). |
| `1` | CLI usage error, missing file path, invalid JSON, or malformed URL/date input. |

Example CI gate step:

```bash
python geo_audit.py \
  --file dist/en/capabilities.html \
  --manifest data/fact-manifest.json \
  --en \
  --strict \
  --json > audit-report.json
```

---

## Documentation

- **4-Stage B2B Website Audit Guide (English)**: [`docs/en/b2b-website-geo-audit-steps.md`](./docs/en/b2b-website-geo-audit-steps.md)
- **Chinese Dual-Audience Audit Guide**: [`docs/zh/qiye-guanwang-geo-zicha-buzhou.md`](./docs/zh/qiye-guanwang-geo-zicha-buzhou.md)

*Note on search visibility outcomes: Indexing and citation inclusion belong solely to each search and AI search platform. This repository provides open technical verification rules and does not claim or imply fixed ranking outcomes.*

---

## Contributing & License

Pull requests, rule refinements, and unit tests using Python standard library modules are welcome. Please run `python -m unittest discover -s tests -v` before opening a PR.

Licensed under the [MIT License](./LICENSE).

- **Maintained by**: NEXTGROWX (`Hefei Chaolian Digital Technology Co., Ltd.`)
- **Website**: https://nextgrowx.com/en
- **Machine-Readable Index**: https://nextgrowx.com/llms-en.txt
- **Contact**: `info@nextgrowx.com`
