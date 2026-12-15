"""Automated verification suite for AI Startup Hiring & Tech Stack Radar."""

from __future__ import annotations

import csv
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import build_radar  # noqa: E402

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

EXPECTED_COMPANIES = {c["name"] for c in build_radar.TARGET_COMPANIES}


class TestBuildRadarHelpers(unittest.TestCase):
    def test_usd_annual_comp_filtering(self) -> None:
        self.assertTrue(
            build_radar.is_usd_annual_comp(
                {"currency": "USD", "interval": "1 YEAR", "min_salary": 180000, "max_salary": 240000}
            )
        )
        self.assertTrue(
            build_radar.is_usd_annual_comp(
                {"currency": "USD", "interval": "year", "min_salary": 210000, "max_salary": 270000}
            )
        )
        self.assertFalse(
            build_radar.is_usd_annual_comp(
                {"currency": "USD", "interval": "1 HOUR", "min_salary": 85, "max_salary": 100}
            )
        )
        self.assertFalse(
            build_radar.is_usd_annual_comp(
                {"currency": "CAD", "interval": "1 YEAR", "min_salary": 145000, "max_salary": 199000}
            )
        )
        self.assertFalse(
            build_radar.is_usd_annual_comp(
                {"currency": "SEK", "interval": "1 MONTH", "min_salary": 120000, "max_salary": 150000}
            )
        )

    def test_resolve_target_company_and_cursor_exclusion(self) -> None:
        self.assertEqual(build_radar.resolve_target_company("linear")["name"], "Linear")
        self.assertEqual(build_radar.resolve_target_company("Scale AI", "scaleai")["name"], "Scale AI")
        self.assertEqual(build_radar.resolve_target_company("Hugging Face")["name"], "Hugging Face")
        self.assertIsNone(build_radar.resolve_target_company("cursor.com"))

    def test_scrub_pii_redacts_emails(self) -> None:
        cleaned = build_radar.scrub_pii("Reach out to hiring.lead@example.com for info")
        self.assertNotIn("@example.com", cleaned)
        self.assertIn("[REDACTED]", cleaned)

    def test_synthetic_end_to_end_build_artifacts(self) -> None:
        ats_companies = []
        b2b_results = []
        for idx, cfg in enumerate(build_radar.TARGET_COMPANIES, start=1):
            ats_companies.append(
                {
                    "company": cfg["ats_query"],
                    "status": "extracted",
                    "ats_provider": "ashby",
                    "board_slug": cfg["ats_query"].lower().replace(" ", ""),
                    "board_url": f"https://jobs.ashbyhq.com/{cfg['ats_query'].lower().replace(' ', '')}",
                    "total_open_roles": 10 + idx,
                    "jobs": [
                        {
                            "job_uid": f"ashby:{idx}:1",
                            "title": "Senior AI Engineer (contact owner@example.org)",
                            "department": "Engineering",
                            "location": "Remote",
                            "workplace_type": "remote",
                            "seniority": "senior",
                            "published_at": "2026-12-15T10:00:00Z",
                            "tech_stack": ["Python", "LLM"],
                            "compensation": {
                                "currency": "USD",
                                "min_salary": 200000,
                                "max_salary": 280000,
                                "interval": "1 YEAR",
                                "summary": "$200K - $280K",
                            },
                            "apply_url": f"https://jobs.ashbyhq.com/{idx}/1",
                        }
                    ],
                }
            )
            b2b_results.append(
                {
                    "inputDomain": cfg["domain"],
                    "domain": cfg["domain"],
                    "status": "enriched",
                    "roleEmails": [f"jobs@{cfg['domain']}"],
                    "personalEmails": [f"leaked@{cfg['domain']}"],
                    "techStack": ["Cloudflare", "Next.js"],
                    "dnsSignals": {"emailProvider": "google_workspace", "dmarcPolicy": "reject"},
                    "buyingSignals": {"hasLlmsTxt": idx % 2 == 0, "hasDmarc": True, "hasSecurityTxt": True},
                }
            )

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            snap = build_radar.build_artifacts(
                [{"companies": ats_companies}],
                [{"results": b2b_results}],
                out_dir,
                generated_at="2026-12-15T00:00:00Z",
            )
            self.assertEqual(snap["totals"]["companies_count"], 19)
            self.assertEqual(snap["totals"]["sampled_jobs"], 19)
            self.assertEqual(snap["totals"]["median_min_usd"], 200000)
            for rel in (
                "data/companies_summary.csv",
                "data/ai_startup_jobs_sample.csv",
                "data/radar_snapshot.json",
                "README.md",
            ):
                content = (out_dir / rel).read_text(encoding="utf-8")
                self.assertEqual(EMAIL_RE.findall(content), [], f"Email PII leaked in {rel}")


class TestGeneratedArtifacts(unittest.TestCase):
    def test_companies_summary_csv(self) -> None:
        csv_path = REPO_ROOT / "data" / "companies_summary.csv"
        self.assertTrue(csv_path.exists())
        raw_bytes = csv_path.read_bytes()
        self.assertTrue(raw_bytes.startswith(b"\xef\xbb\xbf"), "Missing UTF-8 BOM")
        self.assertIn(b"\r\n", raw_bytes, "Expected RFC-4180 CRLF line endings")

        with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            self.assertEqual(tuple(reader.fieldnames or ()), build_radar.COMPANIES_CSV_HEADER)
            rows = list(reader)

        self.assertEqual(len(rows), 19)
        seen_names = {r["Company"] for r in rows}
        self.assertEqual(seen_names, EXPECTED_COMPANIES)
        self.assertNotIn("cursor.com", {r["Domain"] for r in rows})

        for row in rows:
            total_roles = int(row["Total_Open_Roles"])
            sampled = int(row["Sampled_Jobs"])
            remote_pct = float(row["Remote_Share_Pct"])
            salary_pct = float(row["Salary_Disclosed_Pct"])
            self.assertGreaterEqual(total_roles, sampled)
            self.assertGreater(sampled, 0)
            self.assertGreaterEqual(remote_pct, 0.0)
            self.assertLessEqual(remote_pct, 100.0)
            self.assertGreaterEqual(salary_pct, 0.0)
            self.assertLessEqual(salary_pct, 100.0)
            if row["Median_Min_USD"] or row["Median_Max_USD"]:
                self.assertLessEqual(int(row["Median_Min_USD"]), int(row["Median_Max_USD"]))
            self.assertIn(row["Has_Llms_Txt"], ("true", "false"))
            self.assertIn(row["Has_DMARC"], ("true", "false"))
            self.assertTrue(row["Board_URL"].startswith("https://"))
            for val in row.values():
                self.assertNotIn(val, ("nan", "NaN", "None", "null"))

    def test_jobs_sample_csv(self) -> None:
        jobs_path = REPO_ROOT / "data" / "ai_startup_jobs_sample.csv"
        self.assertTrue(jobs_path.exists())
        raw_bytes = jobs_path.read_bytes()
        self.assertTrue(raw_bytes.startswith(b"\xef\xbb\xbf"), "Missing UTF-8 BOM")

        with jobs_path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            self.assertEqual(tuple(reader.fieldnames or ()), build_radar.JOBS_CSV_HEADER)
            rows = list(reader)

        self.assertGreater(len(rows), 0)
        self.assertLessEqual(len(rows), 1505)
        for row in rows:
            self.assertIn(row["Company"], EXPECTED_COMPANIES)
            self.assertTrue(row["Title"].strip())
            self.assertTrue(row["Apply_URL"].startswith("https://"))

    def test_radar_snapshot_json_and_zero_pii(self) -> None:
        snap_path = REPO_ROOT / "data" / "radar_snapshot.json"
        self.assertTrue(snap_path.exists())
        size_bytes = snap_path.stat().st_size
        self.assertLess(size_bytes, 600 * 1024, f"Snapshot too large: {size_bytes} bytes")

        snap = json.loads(snap_path.read_text(encoding="utf-8"))
        for key in ("generated_at", "totals", "companies", "top_tech_demand", "department_breakdown", "jobs"):
            self.assertIn(key, snap)

        self.assertEqual(len(snap["companies"]), 19)
        self.assertEqual(len(snap["top_tech_demand"]), 15)
        self.assertEqual(snap["totals"]["companies_count"], 19)
        self.assertEqual(
            snap["totals"]["total_open_roles"],
            sum(c["total_open_roles"] for c in snap["companies"]),
        )
        self.assertEqual(snap["totals"]["sampled_jobs"], len(snap["jobs"]))

        for rel in (
            "data/companies_summary.csv",
            "data/ai_startup_jobs_sample.csv",
            "data/radar_snapshot.json",
            "README.md",
        ):
            text = (REPO_ROOT / rel).read_text(encoding="utf-8")
            self.assertEqual(EMAIL_RE.findall(text), [], f"Unexpected email found in {rel}")

    def test_readme_contains_benchmarks_and_ctas(self) -> None:
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        for company in EXPECTED_COMPANIES:
            self.assertIn(company, readme)
        for required_url in (
            "https://apify.com/aurelia-labs/ats-hiring-signals-mcp",
            "https://apify.com/aurelia-labs/b2b-domain-lead-enricher-mcp",
            "https://apify.com/aurelia-labs/shopify-products-price-drift-mcp",
            "https://tuan10208-prog.github.io/mailvault/",
            "ats_hiring_signals_slack_digest.json",
        ):
            self.assertIn(required_url, readme)

    def test_frontend_assets_xss_safe_and_valid_js(self) -> None:
        self.assertTrue((REPO_ROOT / ".nojekyll").exists())
        self.assertTrue((REPO_ROOT / "styles.css").exists())
        html = (REPO_ROOT / "index.html").read_text(encoding="utf-8")
        self.assertNotRegex(html, re.compile(r"<script[^>]*>[^<]+</script>", re.I))
        self.assertNotRegex(html, re.compile(r"\bon(?:click|input|change|load)\s*=", re.I))
        self.assertNotRegex(html, re.compile(r"https?://(?:cdn|unpkg|jsdelivr)", re.I))

        js_path = REPO_ROOT / "app.js"
        js = js_path.read_text(encoding="utf-8")
        self.assertNotIn("innerHTML", js)
        self.assertNotIn("insertAdjacentHTML", js)

        node_bin = shutil.which("node")
        self.assertIsNotNone(node_bin, "Node.js is required to syntax-check app.js")
        proc = subprocess.run([node_bin, "--check", str(js_path)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_weekly_github_workflow_yaml(self) -> None:
        wf_path = REPO_ROOT / "automation" / "weekly-refresh.yml"
        self.assertTrue(wf_path.exists())
        raw = wf_path.read_text(encoding="utf-8")
        doc = yaml.safe_load(raw)
        self.assertIsInstance(doc, dict)
        # PyYAML parses `on` as boolean True in YAML 1.1 unless quoted
        triggers = doc.get("on") if "on" in doc else doc.get(True)
        self.assertIsInstance(triggers, dict)
        self.assertIn("workflow_dispatch", triggers)
        self.assertEqual(triggers["schedule"][0]["cron"], "0 6 * * 1")
        self.assertIn("scripts/build_radar.py --live", raw)


if __name__ == "__main__":
    unittest.main()
