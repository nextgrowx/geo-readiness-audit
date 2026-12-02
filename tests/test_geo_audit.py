"""Standard-library unit test suite for geo_audit.py."""

from __future__ import annotations

from datetime import date
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import geo_audit

REPO_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_MANIFEST_PATH = REPO_ROOT / "examples" / "sample-fact-manifest.json"
SCHEMA_PATH = REPO_ROOT / "schemas" / "organization-fact-manifest.schema.json"


COMPLIANT_EN_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Example Precision Manufacturing - CNC Enclosures</title>
  <meta name="description" content="Custom 5-axis CNC aluminum housings and stainless manifolds for industrial equipment builders.">
  <link rel="canonical" href="https://example.com/en/capabilities">
  <script type="application/ld+json">
  {
    "@context": "https://schema.org",
    "@graph": [
      {
        "@type": "Organization",
        "@id": "https://example.com/#organization",
        "name": "Example Precision",
        "legalName": "Example Precision Manufacturing Ltd.",
        "url": "https://example.com"
      },
      {
        "@type": "WebPage",
        "@id": "https://example.com/en/capabilities#webpage",
        "url": "https://example.com/en/capabilities",
        "publisher": { "@id": "https://example.com/#organization" }
      }
    ]
  }
  </script>
</head>
<body>
  <main>
    <h1>Custom CNC Machined Aluminum Enclosures</h1>
    <p>Example Precision Manufacturing Ltd. produces small-to-medium batch CNC aluminum housings and fluid manifolds for industrial OEM buyers across Europe, North America, and Asia. Commercial invoices are settled in USD, EUR, or CNY.</p>
    <h2>Material and Tolerance Specifications</h2>
    <table aria-label="Machining capability matrix">
      <thead>
        <tr>
          <th scope="col">Alloy</th>
          <th scope="col">General Tolerance</th>
          <th scope="col">Batch Range</th>
        </tr>
      </thead>
      <tbody>
        <tr>
          <td>6061-T6</td>
          <td>ISO 2768-mK</td>
          <td>20 to 2,000 units</td>
        </tr>
      </tbody>
    </table>
    <h3>Inspection Documentation</h3>
    <p>Every production lot ships with calibrated CMM inspection reports and traceable material mill certificates.</p>
  </main>
</body>
</html>
"""


def _by_rule(findings: list) -> dict:
    return {item.rule_id: item for item in findings}


class HtmlReadabilityTests(unittest.TestCase):
    """Tests covering initial HTML extraction and readability rules."""

    def test_compliant_html_passes_all_html_and_schema_rules(self) -> None:
        snapshot = geo_audit.parse_html_snapshot(COMPLIANT_EN_HTML)
        html_map = _by_rule(geo_audit.evaluate_html_readability(snapshot))
        schema_map = _by_rule(geo_audit.evaluate_structured_data(snapshot))
        locale_map = _by_rule(geo_audit.evaluate_english_purity(snapshot))

        for rule_id in ("HTML-01", "HTML-02", "HTML-03", "HTML-04", "HTML-05"):
            self.assertEqual(html_map[rule_id].status, "PASS", rule_id)
        for rule_id in ("SCHEMA-01", "SCHEMA-02", "SCHEMA-03"):
            self.assertEqual(schema_map[rule_id].status, "PASS", rule_id)
        for rule_id in ("LOCALE-01", "LOCALE-02", "LOCALE-03"):
            self.assertEqual(locale_map[rule_id].status, "PASS", rule_id)

    def test_empty_shell_html_fails_initial_text_rule(self) -> None:
        shell_html = (
            "<!DOCTYPE html><html lang='en'><head><title>App</title></head>"
            "<body><div id='app'></div><script>window.__INIT__ = 'hidden';</script></body></html>"
        )
        snapshot = geo_audit.parse_html_snapshot(shell_html)
        html_map = _by_rule(geo_audit.evaluate_html_readability(snapshot))
        self.assertEqual(html_map["HTML-01"].status, "FAIL")
        self.assertEqual(html_map["HTML-02"].status, "FAIL")
        self.assertEqual(html_map["HTML-04"].status, "FAIL")

    def test_heading_level_skip_triggers_warning(self) -> None:
        html = COMPLIANT_EN_HTML.replace("<h2>", "<h4>").replace("</h2>", "</h4>")
        snapshot = geo_audit.parse_html_snapshot(html)
        html_map = _by_rule(geo_audit.evaluate_html_readability(snapshot))
        self.assertEqual(html_map["HTML-02"].status, "WARN")

    def test_table_missing_scope_and_label_triggers_warning_or_failure(self) -> None:
        bad_table_html = COMPLIANT_EN_HTML.replace(
            '<table aria-label="Machining capability matrix">', "<table>"
        ).replace('<th scope="col">', "<th>")
        snapshot = geo_audit.parse_html_snapshot(bad_table_html)
        html_map = _by_rule(geo_audit.evaluate_html_readability(snapshot))
        self.assertEqual(html_map["HTML-03"].status, "WARN")

        headerless_html = bad_table_html.replace("<th>", "<td>").replace("</th>", "</td>")
        snapshot2 = geo_audit.parse_html_snapshot(headerless_html)
        html_map2 = _by_rule(geo_audit.evaluate_html_readability(snapshot2))
        self.assertEqual(html_map2["HTML-03"].status, "FAIL")

    def test_raw_markdown_leakage_detected_in_body_copy(self) -> None:
        leaked = COMPLIANT_EN_HTML.replace(
            "Commercial invoices are settled in USD, EUR, or CNY.",
            "See **raw bold** and [spec sheet](https://example.com/spec) for details.",
        )
        snapshot = geo_audit.parse_html_snapshot(leaked)
        html_map = _by_rule(geo_audit.evaluate_html_readability(snapshot))
        self.assertEqual(html_map["HTML-05"].status, "FAIL")


class StructuredDataTests(unittest.TestCase):
    """Tests covering JSON-LD syntax, Organization anchoring, and @id references."""

    def test_invalid_json_ld_and_missing_organization_fail(self) -> None:
        broken_html = (
            "<html><body><h1>Title</h1>"
            "<script type='application/ld+json'>{broken json}</script>"
            "</body></html>"
        )
        snapshot = geo_audit.parse_html_snapshot(broken_html)
        schema_map = _by_rule(geo_audit.evaluate_structured_data(snapshot))
        self.assertEqual(schema_map["SCHEMA-01"].status, "FAIL")
        self.assertEqual(schema_map["SCHEMA-02"].status, "FAIL")

    def test_dangling_id_pointer_and_duplicate_organization_warn(self) -> None:
        html = """<!DOCTYPE html>
        <html lang="en"><body>
        <script type="application/ld+json">
        {
          "@context": "https://schema.org",
          "@graph": [
            {
              "@type": "Organization",
              "@id": "https://example.com/#org-a",
              "legalName": "Example Precision Manufacturing Ltd.",
              "url": "https://example.com"
            },
            {
              "@type": "Organization",
              "@id": "https://example.com/#org-b",
              "legalName": "Example Precision Manufacturing Ltd.",
              "url": "https://example.com"
            },
            {
              "@type": "WebPage",
              "publisher": { "@id": "https://example.com/#missing-org" }
            }
          ]
        }
        </script>
        </body></html>"""
        snapshot = geo_audit.parse_html_snapshot(html)
        schema_map = _by_rule(geo_audit.evaluate_structured_data(snapshot))
        self.assertEqual(schema_map["SCHEMA-02"].status, "WARN")
        self.assertEqual(schema_map["SCHEMA-03"].status, "WARN")


class EnglishLocalePurityTests(unittest.TestCase):
    """Tests ensuring English content catches CJK, full-width punctuation, and yen symbols."""

    def test_english_purity_flags_cjk_fullwidth_and_ambiguous_currency(self) -> None:
        cjk_sample = "\u4e2d\u6587"
        fullwidth_comma = "\uff0c"
        yen_sign = "\u00a5"
        dirty_html = COMPLIANT_EN_HTML.replace(
            "settled in USD, EUR, or CNY.",
            f"settled in {yen_sign}1,250{fullwidth_comma} note {cjk_sample}.",
        )
        snapshot = geo_audit.parse_html_snapshot(dirty_html)
        locale_map = _by_rule(geo_audit.evaluate_english_purity(snapshot))
        self.assertEqual(locale_map["LOCALE-01"].status, "FAIL")
        self.assertEqual(locale_map["LOCALE-02"].status, "FAIL")
        self.assertEqual(locale_map["LOCALE-03"].status, "FAIL")


class FactManifestTests(unittest.TestCase):
    """Tests covering schema validity and canonical enterprise fact manifest governance."""

    def test_schema_and_sample_manifest_are_valid_and_pass(self) -> None:
        schema_doc = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        self.assertEqual(
            schema_doc["$schema"], "https://json-schema.org/draft/2020-12/schema"
        )
        sample_doc = json.loads(SAMPLE_MANIFEST_PATH.read_text(encoding="utf-8"))
        findings = geo_audit.evaluate_fact_manifest(
            sample_doc, reference_date=date(2026, 12, 1)
        )
        rule_map = _by_rule(findings)
        for rule_id in ("FACT-01", "FACT-02", "FACT-03", "FACT-04", "FACT-05"):
            self.assertEqual(rule_map[rule_id].status, "PASS", rule_id)

    def test_manifest_catches_missing_exclusions_bad_currency_and_staleness(self) -> None:
        sample_doc = json.loads(SAMPLE_MANIFEST_PATH.read_text(encoding="utf-8"))
        sample_doc["offerings"][0]["out_of_scope"] = []
        sample_doc["offerings"][0]["settlement_currencies"] = ["RMB-invalid"]
        sample_doc["offerings"][0]["verified_on"] = "2025-01-01"
        sample_doc["organization"]["legal_entities"][0]["registered_name"] = (
            "Example \u4e2d\u6587 Ltd."
        )

        findings = geo_audit.evaluate_fact_manifest(
            sample_doc, reference_date=date(2026, 12, 1)
        )
        rule_map = _by_rule(findings)
        self.assertEqual(rule_map["FACT-02"].status, "FAIL")
        self.assertEqual(rule_map["FACT-03"].status, "FAIL")
        self.assertEqual(rule_map["FACT-04"].status, "FAIL")
        self.assertEqual(rule_map["FACT-05"].status, "FAIL")

    def test_manifest_rejects_future_verification_date(self) -> None:
        sample_doc = json.loads(SAMPLE_MANIFEST_PATH.read_text(encoding="utf-8"))
        sample_doc["offerings"][0]["verified_on"] = "2027-05-01"
        findings = geo_audit.evaluate_fact_manifest(
            sample_doc, reference_date=date(2026, 12, 1)
        )
        rule_map = _by_rule(findings)
        self.assertEqual(rule_map["FACT-05"].status, "FAIL")


class OnlineAndCliTests(unittest.TestCase):
    """Tests covering robots.txt, llms.txt, mocked online mode, and CLI exit codes."""

    def test_robots_and_llms_evaluators(self) -> None:
        blocked = geo_audit.evaluate_robots_txt(200, "User-agent: *\nDisallow: /\n")
        self.assertEqual(blocked.status, "FAIL")

        allowed = geo_audit.evaluate_robots_txt(
            200, "User-agent: *\nAllow: /\nDisallow: /private/\n"
        )
        self.assertEqual(allowed.status, "PASS")

        dated_llms = geo_audit.evaluate_llms_txt(
            "https://example.com/llms.txt",
            200,
            "# Example Precision\nLast updated: 2026-11-20\n",
        )
        self.assertEqual(dated_llms.status, "PASS")

        oversized_llms = geo_audit.evaluate_llms_txt(
            "https://example.com/llms.txt",
            200,
            "x" * 25000,
        )
        self.assertEqual(oversized_llms.status, "WARN")

    def test_cli_offline_html_and_manifest_json_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            html_file = Path(tmp_dir) / "page.html"
            html_file.write_text(COMPLIANT_EN_HTML, encoding="utf-8")

            stdout_buf = io.StringIO()
            with patch("sys.stdout", stdout_buf):
                rc = geo_audit.main(
                    [
                        "--file",
                        str(html_file),
                        "--manifest",
                        str(SAMPLE_MANIFEST_PATH),
                        "--en",
                        "--today",
                        "2026-12-01",
                        "--json",
                    ]
                )
            self.assertEqual(rc, geo_audit.EXIT_PASS)
            payload = json.loads(stdout_buf.getvalue())
            self.assertTrue(payload["passed"])
            self.assertEqual(payload["counts"]["FAIL"], 0)

    def test_cli_mocked_online_url_and_strict_mode(self) -> None:
        def fake_fetch(url: str, timeout: int = 10):
            if url.endswith("/robots.txt"):
                return 200, "User-agent: *\nAllow: /\n", ""
            if url.endswith("/llms.txt") or url.endswith("/llms-en.txt"):
                return 404, "", "HTTP 404"
            return 200, COMPLIANT_EN_HTML, ""

        stdout_buf = io.StringIO()
        with patch.object(geo_audit, "fetch_remote_resource", side_effect=fake_fetch):
            with patch("sys.stdout", stdout_buf):
                rc_normal = geo_audit.main(["--url", "https://example.com/en/capabilities", "--en"])
            self.assertEqual(rc_normal, geo_audit.EXIT_PASS)

            stdout_strict = io.StringIO()
            with patch("sys.stdout", stdout_strict):
                rc_strict = geo_audit.main(
                    ["--url", "https://example.com/en/capabilities", "--en", "--strict"]
                )
            self.assertEqual(rc_strict, geo_audit.EXIT_AUDIT_FAILED)


if __name__ == "__main__":
    unittest.main()
