#!/usr/bin/env python3
"""Build AI Startup Hiring & Tech Stack Radar data artifacts, snapshot JSON, and README.md.

Supports two modes:
  --from-local-harvest   Merge harvested ATS + B2B Enricher JSON outputs on disk.
  --live                 Fetch fresh live ATS & B2B signals via isolated MCP subprocesses.
"""

from __future__ import annotations

import argparse
from collections import Counter
import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import sys
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent

DEFAULT_LOCAL_ATS_FILES: tuple[Path, ...] = (
    Path(
        r"C:\Users\AD\.gemini\antigravity\brain\fc989e16-f359-4a1e-856d-815c894900c1\.system_generated\steps\7504\output.txt"
    ),
    Path(
        r"C:\Users\AD\.gemini\antigravity\brain\fc989e16-f359-4a1e-856d-815c894900c1\.system_generated\steps\7505\output.txt"
    ),
)

DEFAULT_LOCAL_B2B_FILES: tuple[Path, ...] = (
    Path(
        r"C:\Users\AD\.gemini\antigravity\brain\fc989e16-f359-4a1e-856d-815c894900c1\.system_generated\steps\7506\output.txt"
    ),
    Path(
        r"C:\Users\AD\.gemini\antigravity\brain\fc989e16-f359-4a1e-856d-815c894900c1\.system_generated\steps\7507\output.txt"
    ),
    Path(
        r"C:\Users\AD\.gemini\antigravity\brain\fc989e16-f359-4a1e-856d-815c894900c1\.system_generated\steps\7515\output.txt"
    ),
    Path(
        r"C:\Users\AD\.gemini\antigravity\brain\dd8e4ee1-024e-4589-b56b-589c8bfd1390\scratch\b2b_batch4.json"
    ),
)

TARGET_COMPANIES: tuple[dict[str, Any], ...] = (
    {"name": "Anthropic", "domain": "anthropic.com", "ats_query": "Anthropic", "aliases": ("anthropic",)},
    {"name": "OpenAI", "domain": "openai.com", "ats_query": "openai", "aliases": ("openai",)},
    {"name": "Stripe", "domain": "stripe.com", "ats_query": "Stripe", "aliases": ("stripe",)},
    {"name": "Linear", "domain": "linear.app", "ats_query": "linear", "aliases": ("linear",)},
    {"name": "Vercel", "domain": "vercel.com", "ats_query": "Vercel", "aliases": ("vercel",)},
    {"name": "PostHog", "domain": "posthog.com", "ats_query": "posthog", "aliases": ("posthog",)},
    {"name": "Figma", "domain": "figma.com", "ats_query": "Figma", "aliases": ("figma",)},
    {"name": "Databricks", "domain": "databricks.com", "ats_query": "Databricks", "aliases": ("databricks",)},
    {"name": "Scale AI", "domain": "scale.com", "ats_query": "Scale AI", "aliases": ("scale ai", "scaleai", "scale")},
    {"name": "Perplexity", "domain": "perplexity.ai", "ats_query": "perplexity", "aliases": ("perplexity",)},
    {"name": "Cloudflare", "domain": "cloudflare.com", "ats_query": "Cloudflare", "aliases": ("cloudflare",)},
    {"name": "Ramp", "domain": "ramp.com", "ats_query": "ramp", "aliases": ("ramp",)},
    {"name": "Plaid", "domain": "plaid.com", "ats_query": "plaid", "aliases": ("plaid",)},
    {"name": "Supabase", "domain": "supabase.com", "ats_query": "supabase", "aliases": ("supabase",)},
    {"name": "Modal", "domain": "modal.com", "ats_query": "modal", "aliases": ("modal",)},
    {"name": "Cohere", "domain": "cohere.com", "ats_query": "cohere", "aliases": ("cohere",)},
    {"name": "Replit", "domain": "replit.com", "ats_query": "replit", "aliases": ("replit",)},
    {"name": "Notion", "domain": "notion.com", "ats_query": "notion", "aliases": ("notion",)},
    {"name": "Hugging Face", "domain": "huggingface.co", "ats_query": "Hugging Face", "aliases": ("hugging face", "huggingface")},
)

COMPANIES_CSV_HEADER: tuple[str, ...] = (
    "Company",
    "Domain",
    "ATS_Provider",
    "Total_Open_Roles",
    "Sampled_Jobs",
    "Remote_Share_Pct",
    "Salary_Disclosed_Pct",
    "Median_Min_USD",
    "Median_Max_USD",
    "Top_Job_Tech_Stack",
    "Web_Tech_Stack",
    "Email_Provider",
    "Has_Llms_Txt",
    "Has_DMARC",
    "Board_URL",
)

JOBS_CSV_HEADER: tuple[str, ...] = (
    "Company",
    "Title",
    "Department",
    "Location",
    "Workplace_Type",
    "Seniority",
    "Salary_Summary",
    "Tech_Stack",
    "Published_At",
    "Apply_URL",
)

_EMAIL_PII_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_ANNUAL_INTERVALS = frozenset({"", "year", "1 year", "annual", "yearly"})
_MAX_SNAPSHOT_BYTES = 600 * 1024
_MAX_JOBS_IN_SAMPLE = 1505

_ATS_PROVIDER_DISPLAY: dict[str, str] = {
    "greenhouse": "Greenhouse",
    "ashby": "Ashby",
    "workable": "Workable",
    "lever": "Lever",
    "smartrecruiters": "SmartRecruiters",
    "workday": "Workday",
}

_DEPARTMENT_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "AI / ML & Research",
        re.compile(r"\b(?:ai|ml|machine\s+learning|research|applied\s+ai|science|scientist|llm|genai|model|interpretability)\b", re.I),
    ),
    (
        "Security & IT",
        re.compile(r"\b(?:security|infosec|trust|privacy|compliance|risk|it\b|corp\s+tech)\b", re.I),
    ),
    (
        "Engineering & Infra",
        re.compile(r"\b(?:engineering|engineer|infra|infrastructure|platform|systems|developer|sre|devops|reliability|software|data|cloud|kernel|hardware|silicon|solutions?\s+architect|field\s+engineering|solution\s+engineering)\b", re.I),
    ),
    (
        "Sales & GTM",
        re.compile(r"\b(?:sales|gtm|go\s+to\s+market|revenue|marketing|account\s+executive|business\s+development|growth|partnerships|alliances|commercial|enterprise|public\s+sector|communications|brand|events)\b", re.I),
    ),
    (
        "Product & Design",
        re.compile(r"\b(?:product|design|ux|ui|creative|brand\s+design|figma)\b", re.I),
    ),
    (
        "Customer & Services",
        re.compile(r"\b(?:customer|support|success|professional\s+services|onboarding|adoption|solutions?\s+consultant|technical\s+account|implementation|devrel|developer\s+relations)\b", re.I),
    ),
    (
        "Finance, Legal & People",
        re.compile(r"\b(?:finance|tax|accounting|legal|counsel|people|talent|recruiting|hr\b|workplace|operations|bizops|business\s+operations|strategy|g&a|procurement)\b", re.I),
    ),
)

_COMMERCIAL_LINKS = {
    "ats_apify": "https://apify.com/aurelia-labs/ats-hiring-signals-mcp",
    "ats_n8n": "https://github.com/tuan10208-prog/ats-hiring-signals-mcp/blob/main/n8n_workflows/ats_hiring_signals_slack_digest.json",
    "b2b_apify": "https://apify.com/aurelia-labs/b2b-domain-lead-enricher-mcp",
    "b2b_n8n": "https://github.com/tuan10208-prog/b2b-domain-lead-enricher-mcp/blob/main/n8n_workflows/b2b_domain_lead_enrichment_crm.json",
    "shopify_apify": "https://apify.com/aurelia-labs/shopify-products-price-drift-mcp",
    "mailvault": "https://tuan10208-prog.github.io/mailvault/",
}


def scrub_pii(value: Any) -> str:
    """Strip any email-like token from public open-data string values."""
    text = str(value or "").strip()
    if not text:
        return ""
    return _EMAIL_PII_RE.sub("[REDACTED]", text)


def _normalize_key(raw: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", raw.strip().lower()).strip()


def _build_company_lookup() -> dict[str, dict[str, Any]]:
    lookup: dict[str, dict[str, Any]] = {}
    for entry in TARGET_COMPANIES:
        keys = {
            _normalize_key(entry["name"]),
            _normalize_key(entry["ats_query"]),
            entry["domain"].lower(),
            *( _normalize_key(alias) for alias in entry["aliases"] ),
        }
        for key in keys:
            if key:
                lookup[key] = entry
    return lookup


_COMPANY_LOOKUP = _build_company_lookup()


def resolve_target_company(
    raw_company: str,
    board_slug: str = "",
) -> dict[str, Any] | None:
    """Map an ATS company/board record to one of the 19 canonical companies."""
    for candidate in (raw_company, board_slug):
        norm = _normalize_key(candidate or "")
        if norm in _COMPANY_LOOKUP:
            return _COMPANY_LOOKUP[norm]
        compact = norm.replace(" ", "")
        if compact in _COMPANY_LOOKUP:
            return _COMPANY_LOOKUP[compact]
    return None


def is_usd_annual_comp(comp: dict[str, Any] | None) -> bool:
    """Return True iff compensation is denominated in USD on an annual schedule."""
    if not isinstance(comp, dict):
        return False
    currency = str(comp.get("currency") or "").strip().upper()
    interval = str(comp.get("interval") or "").strip().lower()
    if currency != "USD" or interval not in _ANNUAL_INTERVALS:
        return False
    min_sal = comp.get("min_salary")
    max_sal = comp.get("max_salary")
    return _is_positive_number(min_sal) or _is_positive_number(max_sal)


def _is_positive_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and val > 0


def format_ats_provider(raw: str) -> str:
    key = (raw or "").strip().lower()
    return _ATS_PROVIDER_DISPLAY.get(key, raw.strip().title() if raw else "Unknown")


def normalize_department_bucket(department: str, title: str = "") -> str:
    """Collapse 200+ raw ATS department strings into clean functional buckets."""
    dept_clean = (department or "").strip()
    dept_lower = dept_clean.lower()
    target = title if dept_lower in ("", "all departments", "unspecified", "general") else f"{dept_clean} {title}"
    for bucket, pattern in _DEPARTMENT_RULES:
        if pattern.search(target):
            return bucket
    if dept_clean and dept_lower not in ("all departments", "unspecified"):
        for bucket, pattern in _DEPARTMENT_RULES:
            if pattern.search(dept_clean):
                return bucket
    return "Other / General"


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _merge_ats_batches(ats_docs: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    by_name: dict[str, dict[str, Any]] = {}
    for doc in ats_docs:
        for comp in doc.get("companies") or []:
            if comp.get("status") != "extracted":
                continue
            target = resolve_target_company(
                str(comp.get("company") or ""),
                str(comp.get("board_slug") or ""),
            )
            if target is None:
                continue
            name = target["name"]
            existing = by_name.get(name)
            if existing is None or len(comp.get("jobs") or []) >= len(existing.get("jobs") or []):
                by_name[name] = comp
    return by_name


def _merge_b2b_batches(b2b_docs: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    by_domain: dict[str, dict[str, Any]] = {}
    for doc in b2b_docs:
        for res in doc.get("results") or []:
            raw_domain = str(res.get("inputDomain") or res.get("domain") or "").strip().lower()
            if not raw_domain:
                continue
            if raw_domain not in by_domain or res.get("status") == "enriched":
                by_domain[raw_domain] = res
    return by_domain


def _median_int(values: list[float | int]) -> int | None:
    if not values:
        return None
    return int(round(statistics.median(values)))


def build_artifacts(
    ats_docs: list[dict[str, Any]],
    b2b_docs: list[dict[str, Any]],
    output_dir: Path,
    *,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """Normalize ATS + B2B payloads and write CSVs, radar_snapshot.json, and README.md."""
    ats_by_name = _merge_ats_batches(ats_docs)
    b2b_by_domain = _merge_b2b_batches(b2b_docs)

    missing_ats = [c["name"] for c in TARGET_COMPANIES if c["name"] not in ats_by_name]
    if missing_ats:
        raise ValueError(f"Missing extracted ATS records for: {', '.join(missing_ats)}")

    now_iso = generated_at or datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    company_rows: list[dict[str, Any]] = []
    all_jobs: list[dict[str, Any]] = []
    seen_job_keys: set[str] = set()
    global_tech_counter: Counter[str] = Counter()
    global_dept_counter: Counter[str] = Counter()
    global_usd_mins: list[float] = []
    global_usd_maxs: list[float] = []
    global_comp_count = 0
    global_workplace: Counter[str] = Counter()

    for target in TARGET_COMPANIES:
        name = target["name"]
        domain = target["domain"]
        ats = ats_by_name[name]
        b2b = b2b_by_domain.get(domain, {})

        raw_jobs = list(ats.get("jobs") or [])
        company_jobs: list[dict[str, Any]] = []
        company_tech_counter: Counter[str] = Counter()
        company_usd_mins: list[float] = []
        company_usd_maxs: list[float] = []
        company_remote = 0
        company_comp_disclosed = 0

        for j in raw_jobs:
            uid = str(j.get("job_uid") or "").strip()
            apply_url = scrub_pii(j.get("apply_url") or j.get("source_url") or ats.get("board_url") or "")
            dedupe_key = uid or f"{name}:{j.get('title')}:{apply_url}"
            if dedupe_key in seen_job_keys:
                continue
            seen_job_keys.add(dedupe_key)

            title = scrub_pii(j.get("title") or "")
            department = scrub_pii(j.get("department") or "")
            location = scrub_pii(j.get("location") or "")
            workplace = scrub_pii(j.get("workplace_type") or "").lower() or "unspecified"
            seniority = scrub_pii(j.get("seniority") or "").lower() or "mid"
            published_at = scrub_pii(j.get("published_at") or "")
            tech_list = [scrub_pii(t) for t in (j.get("tech_stack") or []) if scrub_pii(t)]

            comp = j.get("compensation") if isinstance(j.get("compensation"), dict) else None
            salary_summary = scrub_pii(comp.get("summary") if comp else "")
            if comp and (salary_summary or _is_positive_number(comp.get("min_salary")) or _is_positive_number(comp.get("max_salary"))):
                company_comp_disclosed += 1
                global_comp_count += 1

            usd_min = None
            usd_max = None
            if is_usd_annual_comp(comp):
                assert comp is not None
                if _is_positive_number(comp.get("min_salary")):
                    usd_min = int(round(float(comp["min_salary"])))
                    company_usd_mins.append(usd_min)
                    global_usd_mins.append(usd_min)
                if _is_positive_number(comp.get("max_salary")):
                    usd_max = int(round(float(comp["max_salary"])))
                    company_usd_maxs.append(usd_max)
                    global_usd_maxs.append(usd_max)

            if workplace == "remote":
                company_remote += 1
            global_workplace[workplace] += 1

            for tech in tech_list:
                company_tech_counter[tech] += 1
                global_tech_counter[tech] += 1

            dept_bucket = normalize_department_bucket(department, title)
            global_dept_counter[dept_bucket] += 1

            job_record: dict[str, Any] = {
                "company": name,
                "title": title,
                "department": department,
                "location": location,
                "workplace_type": workplace,
                "seniority": seniority,
                "salary_summary": salary_summary,
                "min_usd": usd_min,
                "max_usd": usd_max,
                "tech_stack": tech_list,
                "published_at": published_at,
                "apply_url": apply_url,
            }
            company_jobs.append(job_record)

        sampled_count = len(company_jobs)
        total_open_roles = int(ats.get("total_open_roles") or sampled_count)
        if total_open_roles < sampled_count:
            total_open_roles = sampled_count

        remote_pct = round((company_remote / sampled_count) * 100.0, 1) if sampled_count else 0.0
        sal_pct = round((company_comp_disclosed / sampled_count) * 100.0, 1) if sampled_count else 0.0
        med_min = _median_int(company_usd_mins)
        med_max = _median_int(company_usd_maxs)
        top_job_stack = [t for t, _ in company_tech_counter.most_common(5)]

        dns = b2b.get("dnsSignals") if isinstance(b2b.get("dnsSignals"), dict) else {}
        buying = b2b.get("buyingSignals") if isinstance(b2b.get("buyingSignals"), dict) else {}
        web_stack = [scrub_pii(t) for t in (b2b.get("techStack") or []) if scrub_pii(t)][:8]
        email_provider = scrub_pii(dns.get("emailProvider") or "unknown") or "unknown"
        has_llms_txt = bool(buying.get("hasLlmsTxt"))
        has_dmarc = bool(buying.get("hasDmarc"))
        dmarc_policy = scrub_pii(dns.get("dmarcPolicy") or "")
        has_security_txt = bool(buying.get("hasSecurityTxt"))
        board_url = scrub_pii(ats.get("board_url") or "")

        company_rows.append(
            {
                "company": name,
                "domain": domain,
                "ats_provider": format_ats_provider(str(ats.get("ats_provider") or "")),
                "total_open_roles": total_open_roles,
                "sampled_jobs": sampled_count,
                "remote_share_pct": remote_pct,
                "salary_disclosed_pct": sal_pct,
                "median_min_usd": med_min,
                "median_max_usd": med_max,
                "top_job_tech_stack": top_job_stack,
                "web_tech_stack": web_stack,
                "email_provider": email_provider,
                "has_llms_txt": has_llms_txt,
                "has_dmarc": has_dmarc,
                "dmarc_policy": dmarc_policy,
                "has_security_txt": has_security_txt,
                "board_url": board_url,
            }
        )
        all_jobs.extend(company_jobs)

    company_rows.sort(key=lambda r: (-r["total_open_roles"], r["company"].lower()))
    company_rank = {r["company"]: idx for idx, r in enumerate(company_rows)}
    all_jobs.sort(key=lambda j: j["title"].lower())
    all_jobs.sort(key=lambda j: j["published_at"], reverse=True)
    all_jobs.sort(key=lambda j: company_rank.get(j["company"], 999))
    all_jobs_capped = all_jobs[:_MAX_JOBS_IN_SAMPLE]

    total_open_roles_sum = sum(r["total_open_roles"] for r in company_rows)
    sampled_jobs_sum = len(all_jobs_capped)
    remote_jobs = global_workplace.get("remote", 0)
    hybrid_jobs = global_workplace.get("hybrid", 0)
    onsite_jobs = global_workplace.get("onsite", 0)

    totals = {
        "companies_count": len(company_rows),
        "total_open_roles": total_open_roles_sum,
        "sampled_jobs": sampled_jobs_sum,
        "remote_jobs": remote_jobs,
        "hybrid_jobs": hybrid_jobs,
        "onsite_jobs": onsite_jobs,
        "remote_share_pct": round((remote_jobs / sampled_jobs_sum) * 100.0, 1) if sampled_jobs_sum else 0.0,
        "hybrid_share_pct": round((hybrid_jobs / sampled_jobs_sum) * 100.0, 1) if sampled_jobs_sum else 0.0,
        "onsite_share_pct": round((onsite_jobs / sampled_jobs_sum) * 100.0, 1) if sampled_jobs_sum else 0.0,
        "salary_disclosed_jobs": global_comp_count,
        "salary_disclosed_pct": round((global_comp_count / sampled_jobs_sum) * 100.0, 1) if sampled_jobs_sum else 0.0,
        "usd_annual_salary_jobs": len(global_usd_mins),
        "median_min_usd": _median_int(global_usd_mins),
        "median_max_usd": _median_int(global_usd_maxs),
        "llms_txt_count": sum(1 for r in company_rows if r["has_llms_txt"]),
        "llms_txt_pct": round((sum(1 for r in company_rows if r["has_llms_txt"]) / len(company_rows)) * 100.0, 1),
        "dmarc_count": sum(1 for r in company_rows if r["has_dmarc"]),
        "dmarc_pct": round((sum(1 for r in company_rows if r["has_dmarc"]) / len(company_rows)) * 100.0, 1),
    }

    top_tech_demand = [
        {
            "tech": tech,
            "count": count,
            "share_pct": round((count / sampled_jobs_sum) * 100.0, 1) if sampled_jobs_sum else 0.0,
        }
        for tech, count in global_tech_counter.most_common(15)
    ]

    department_breakdown = [
        {
            "department": dept,
            "count": count,
            "share_pct": round((count / sampled_jobs_sum) * 100.0, 1) if sampled_jobs_sum else 0.0,
        }
        for dept, count in global_dept_counter.most_common()
    ]

    compact_jobs: list[dict[str, Any]] = []
    for j in all_jobs_capped:
        item: dict[str, Any] = {
            "company": j["company"],
            "title": j["title"],
            "dept": j["department"],
            "loc": j["location"],
            "workplace": j["workplace_type"],
            "seniority": j["seniority"],
            "tech": j["tech_stack"],
            "published": j["published_at"][:10],
            "url": j["apply_url"],
        }
        if j["salary_summary"]:
            item["salary"] = j["salary_summary"]
        if j["min_usd"] is not None:
            item["min_usd"] = j["min_usd"]
        if j["max_usd"] is not None:
            item["max_usd"] = j["max_usd"]
        compact_jobs.append(item)

    snapshot: dict[str, Any] = {
        "generated_at": now_iso,
        "totals": totals,
        "companies": company_rows,
        "top_tech_demand": top_tech_demand,
        "department_breakdown": department_breakdown,
        "jobs": compact_jobs,
    }

    data_dir = output_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    _write_companies_csv(data_dir / "companies_summary.csv", company_rows)
    _write_jobs_csv(data_dir / "ai_startup_jobs_sample.csv", all_jobs_capped)

    snapshot_path = data_dir / "radar_snapshot.json"
    snapshot_bytes = json.dumps(snapshot, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(snapshot_bytes) >= _MAX_SNAPSHOT_BYTES:
        raise ValueError(
            f"radar_snapshot.json exceeded budget ({len(snapshot_bytes)} bytes >= {_MAX_SNAPSHOT_BYTES})"
        )
    snapshot_path.write_bytes(snapshot_bytes)

    readme_text = render_readme(snapshot)
    (output_dir / "README.md").write_text(readme_text, encoding="utf-8", newline="\n")

    return snapshot


def _write_companies_csv(path: Path, company_rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh, lineterminator="\r\n")
        writer.writerow(COMPANIES_CSV_HEADER)
        for row in company_rows:
            writer.writerow(
                [
                    row["company"],
                    row["domain"],
                    row["ats_provider"],
                    row["total_open_roles"],
                    row["sampled_jobs"],
                    f"{row['remote_share_pct']:.1f}",
                    f"{row['salary_disclosed_pct']:.1f}",
                    "" if row["median_min_usd"] is None else row["median_min_usd"],
                    "" if row["median_max_usd"] is None else row["median_max_usd"],
                    ", ".join(row["top_job_tech_stack"]),
                    ", ".join(row["web_tech_stack"]),
                    row["email_provider"],
                    "true" if row["has_llms_txt"] else "false",
                    "true" if row["has_dmarc"] else "false",
                    row["board_url"],
                ]
            )


def _write_jobs_csv(path: Path, jobs: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh, lineterminator="\r\n")
        writer.writerow(JOBS_CSV_HEADER)
        for job in jobs:
            writer.writerow(
                [
                    job["company"],
                    job["title"],
                    job["department"],
                    job["location"],
                    job["workplace_type"],
                    job["seniority"],
                    job["salary_summary"],
                    ", ".join(job["tech_stack"]),
                    job["published_at"],
                    job["apply_url"],
                ]
            )


def _fmt_usd_k(val: int | None) -> str:
    if val is None:
        return "—"
    return f"${round(val / 1000):,}K" if val >= 1000 else f"${val:,}"


def _ascii_bar(pct: float, width: int = 16) -> str:
    filled = max(1, round((pct / 100.0) * width)) if pct > 0 else 0
    return ("█" * filled) + ("░" * max(0, width - filled))


def render_readme(snapshot: dict[str, Any]) -> str:
    """Render README.md directly from computed real metrics in snapshot."""
    t = snapshot["totals"]
    companies = snapshot["companies"]
    top_tech = snapshot["top_tech_demand"]
    generated_date = str(snapshot["generated_at"])[:10]

    med_range = (
        f"{_fmt_usd_k(t['median_min_usd'])}–{_fmt_usd_k(t['median_max_usd'])}"
        if t.get("median_min_usd") and t.get("median_max_usd")
        else "—"
    )

    lines: list[str] = [
        "# AI Startup Hiring & Tech Stack Radar",
        "",
        "> **100% live-harvested, GDPR-safe, zero-PII open benchmark** tracking hiring velocity, engineering tech stacks, salary transparency, and B2B DNS / `llms.txt` / DMARC signals across **19 top AI & DevTools companies**.",
        "",
        f"- **Last Refreshed:** `{snapshot['generated_at']}` (`{generated_date}`)",
        "- **Interactive Explorer:** [Live GitHub Pages Radar](https://tuan10208-prog.github.io/ai-startup-hiring-radar/) · [`index.html`](./index.html) (zero external CDNs, instant client-side search & filters)",
        "- **Open Data Files:** [`data/companies_summary.csv`](./data/companies_summary.csv) · [`data/ai_startup_jobs_sample.csv`](./data/ai_startup_jobs_sample.csv) · [`data/radar_snapshot.json`](./data/radar_snapshot.json)",
        "",
        "## Executive Benchmark Snapshot",
        "",
        "| Metric | Observed Value | Coverage / Context |",
        "|---|---:|---|",
        f"| **Total Live Open Roles** | **{t['total_open_roles']:,}** | Sum of live openings across {t['companies_count']} ATS boards |",
        f"| **Sampled Job Descriptions** | **{t['sampled_jobs']:,}** | Up to 100 most recent roles per board parsed & normalized |",
        f"| **Remote / Hybrid / Onsite** | **{t['remote_share_pct']}% / {t['hybrid_share_pct']}% / {t['onsite_share_pct']}%** | {t['remote_jobs']:,} remote · {t['hybrid_jobs']:,} hybrid · {t['onsite_jobs']:,} onsite |",
        f"| **Salary Disclosed Rate** | **{t['salary_disclosed_pct']}%** | {t['salary_disclosed_jobs']:,} of {t['sampled_jobs']:,} sampled roles publish pay ranges |",
        f"| **Median USD Annual Band** | **{med_range}** | Across {t['usd_annual_salary_jobs']:,} annual USD salary disclosures |",
        f"| **`llms.txt` Adoption** | **{t['llms_txt_pct']}%** | {t['llms_txt_count']} of {t['companies_count']} AI/DevTools domains publish `/llms.txt` |",
        f"| **DMARC Protection** | **{t['dmarc_pct']}%** | {t['dmarc_count']} of {t['companies_count']} domains publish DMARC records |",
        "",
        "## 19 AI & DevTools Companies Ranked by Live Open Roles",
        "",
        "| # | Company | ATS | Live Roles | Sampled | Remote % | Salary % | Median USD Band | Top JD Tech Stack | `llms.txt` | DMARC |",
        "|---:|---|---|---:|---:|---:|---:|---|---|---:|---:|",
    ]

    for idx, c in enumerate(companies, start=1):
        c_range = (
            f"{_fmt_usd_k(c['median_min_usd'])}–{_fmt_usd_k(c['median_max_usd'])}"
            if c.get("median_min_usd") and c.get("median_max_usd")
            else "—"
        )
        stack_str = ", ".join(c["top_job_tech_stack"][:4]) if c["top_job_tech_stack"] else "—"
        llms_badge = "Yes" if c["has_llms_txt"] else "No"
        dmarc_badge = "Yes" if c["has_dmarc"] else "No"
        lines.append(
            f"| {idx} | [{c['company']}]({c['board_url']}) | {c['ats_provider']} | **{c['total_open_roles']:,}** | {c['sampled_jobs']} | {c['remote_share_pct']:.1f}% | {c['salary_disclosed_pct']:.1f}% | {c_range} | {stack_str} | {llms_badge} | {dmarc_badge} |"
        )

    lines.extend(
        [
            "",
            f"## Top 15 In-Demand Technologies Across {t['sampled_jobs']:,} Live JDs",
            "",
            "| # | Technology | Job Mentions | Share of Sampled JDs | Demand Bar |",
            "|---:|---|---:|---:|---|",
        ]
    )

    for idx, item in enumerate(top_tech, start=1):
        lines.append(
            f"| {idx} | **{item['tech']}** | {item['count']:,} | {item['share_pct']:.1f}% | `{_ascii_bar(item['share_pct'])}` |"
        )

    lines.extend(
        [
            "",
            "## B2B Infrastructure, Email & AI-Readiness Signals",
            "",
            "| Company | Domain | Email Provider | Web / Infra Tech Stack | DMARC Policy | `security.txt` |",
            "|---|---|---|---|---|---|",
        ]
    )

    for c in companies:
        web_str = ", ".join(c["web_tech_stack"][:5]) if c["web_tech_stack"] else "—"
        policy = c["dmarc_policy"] or ("enabled" if c["has_dmarc"] else "none")
        sec_txt = "Yes" if c["has_security_txt"] else "No"
        lines.append(
            f"| {c['company']} | `{c['domain']}` | `{c['email_provider']}` | {web_str} | `{policy}` | {sec_txt} |"
        )

    lines.extend(
        [
            "",
            "---",
            "",
            "## Automate This Intelligence for 500+ Companies (AURELIA MCP Suite)",
            "",
            "Every row in this radar is harvested automatically with **AURELIA's pure-HTTP, GDPR-safe MCP Actors** (no headless browser overhead, no residential proxies required):",
            "",
            f"- **ATS Hiring Signals & Tech Stack MCP (Apify Store — `$0.002/job`):** [{_COMMERCIAL_LINKS['ats_apify']}]({_COMMERCIAL_LINKS['ats_apify']}) · [Ready n8n Slack Digest Workflow]({_COMMERCIAL_LINKS['ats_n8n']})",
            f"- **Website Contact, Email & Tech Stack Enricher MCP (Apify Store — `$0.003/domain`):** [{_COMMERCIAL_LINKS['b2b_apify']}]({_COMMERCIAL_LINKS['b2b_apify']}) · [Ready n8n CRM Enrichment Workflow]({_COMMERCIAL_LINKS['b2b_n8n']})",
            f"- **Shopify Products, Prices & Stock Drift MCP (Apify Store):** [{_COMMERCIAL_LINKS['shopify_apify']}]({_COMMERCIAL_LINKS['shopify_apify']})",
            f"- **MailVault (100% Local Gmail to PDF/Markdown/ZIP Archiver):** [{_COMMERCIAL_LINKS['mailvault']}]({_COMMERCIAL_LINKS['mailvault']})",
            "",
            "## Reproducibility & Weekly Refresh",
            "",
            "```bash",
            "# Rebuild artifacts from harvested local JSON batches",
            "python scripts/build_radar.py --from-local-harvest",
            "",
            "# Refresh live directly from public ATS boards & B2B DNS/HTTP endpoints",
            "python scripts/build_radar.py --live",
            "",
            "# Run automated verification suite",
            "python -m unittest discover -s tests -v",
            "```",
            "",
            "Updated automatically every Monday at `06:00 UTC` via [`.github/workflows/weekly-refresh.yml`](./.github/workflows/weekly-refresh.yml).",
            "",
        ]
    )

    return "\n".join(lines)


def _resolve_python_bin(
    explicit: str | None,
    env_var: str,
    candidates: tuple[Path, ...],
) -> str:
    if explicit:
        return explicit
    env_val = (os.environ.get(env_var) or "").strip()
    if env_val:
        return env_val
    for cand in candidates:
        if cand.exists():
            return str(cand)
    return sys.executable


def _run_live_ats(ats_python: str) -> list[dict[str, Any]]:
    """Run live ATS extraction in an isolated subprocess so top-level `src` packages never collide."""
    queries = [c["ats_query"] for c in TARGET_COMPANIES]
    inline = (
        "import json, sys\n"
        "from src.adapters import extract_company_jobs\n"
        "from src.http_client import ATSHttpClient\n"
        "client = ATSHttpClient()\n"
        "queries = json.loads(sys.argv[1])\n"
        "out = []\n"
        "for q in queries:\n"
        "    try:\n"
        "        res = extract_company_jobs(client, q, max_jobs_per_company=100)\n"
        "        out.append({\n"
        "            'company': res.board_name or q,\n"
        "            'status': res.status,\n"
        "            'ats_provider': res.ats_provider,\n"
        "            'board_slug': res.board_slug,\n"
        "            'board_url': res.board_url,\n"
        "            'total_open_roles': res.total_open_roles,\n"
        "            'jobs': res.jobs,\n"
        "        })\n"
        "    except Exception as exc:\n"
        "        out.append({'company': q, 'status': 'error', 'error': str(exc), 'jobs': []})\n"
        "print(json.dumps({'companies': out}, ensure_ascii=False))\n"
    )
    env = dict(os.environ)
    ats_repo = Path(r"E:\Projects\ai-survival-engine\projects\ats-hiring-signals-mcp")
    if ats_repo.exists() and not (REPO_ROOT / ".venv-ats").exists():
        env.setdefault("PYTHONPATH", str(ats_repo))
    proc = subprocess.run(
        [ats_python, "-c", inline, json.dumps(queries)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        check=True,
    )
    return [json.loads(proc.stdout)]


def _run_live_b2b(b2b_python: str) -> list[dict[str, Any]]:
    """Run live GDPR-safe B2B enrichment in an isolated subprocess."""
    domains = [c["domain"] for c in TARGET_COMPANIES]
    inline = (
        "import json, sys\n"
        "from src.extractor import BATCH_MAX_WORKERS, enrich_domains\n"
        "domains = json.loads(sys.argv[1])\n"
        "results = enrich_domains(domains, include_personal_emails=False, max_workers=BATCH_MAX_WORKERS)\n"
        "print(json.dumps({'results': results, 'items_count': len(results)}, ensure_ascii=False))\n"
    )
    env = dict(os.environ)
    b2b_repo = Path(r"E:\Projects\ai-survival-engine\projects\b2b-domain-lead-enricher-mcp")
    if b2b_repo.exists() and not (REPO_ROOT / ".venv-b2b").exists():
        env.setdefault("PYTHONPATH", str(b2b_repo))
    proc = subprocess.run(
        [b2b_python, "-c", inline, json.dumps(domains)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        check=True,
    )
    return [json.loads(proc.stdout)]


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build AI Startup Hiring & Tech Stack Radar artifacts")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--from-local-harvest", action="store_true", help="Build from local harvested JSON files")
    mode.add_argument("--live", action="store_true", help="Fetch fresh live data from ATS + B2B MCP packages")
    parser.add_argument("--output-dir", type=Path, default=REPO_ROOT, help="Repository root output directory")
    parser.add_argument("--ats-files", nargs="+", type=Path, default=list(DEFAULT_LOCAL_ATS_FILES))
    parser.add_argument("--b2b-files", nargs="+", type=Path, default=list(DEFAULT_LOCAL_B2B_FILES))
    parser.add_argument("--ats-python", default=None, help="Python executable for ats-hiring-signals-mcp")
    parser.add_argument("--b2b-python", default=None, help="Python executable for b2b-domain-lead-enricher-mcp")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.from_local_harvest:
        missing_inputs = [str(p) for p in (*args.ats_files, *args.b2b_files) if not p.exists()]
        if missing_inputs:
            raise FileNotFoundError(f"Missing local harvest input files: {missing_inputs}")
        ats_docs = [_load_json(p) for p in args.ats_files]
        b2b_docs = [_load_json(p) for p in args.b2b_files]
    else:
        ats_py = _resolve_python_bin(
            args.ats_python,
            "ATS_PYTHON",
            (
                REPO_ROOT / ".venv-ats" / "bin" / "python",
                REPO_ROOT / ".venv-ats" / "Scripts" / "python.exe",
                Path(r"E:\Projects\ai-survival-engine\projects\ats-hiring-signals-mcp\.venv\Scripts\python.exe"),
            ),
        )
        b2b_py = _resolve_python_bin(
            args.b2b_python,
            "B2B_PYTHON",
            (
                REPO_ROOT / ".venv-b2b" / "bin" / "python",
                REPO_ROOT / ".venv-b2b" / "Scripts" / "python.exe",
                Path(r"E:\Projects\ai-survival-engine\projects\b2b-domain-lead-enricher-mcp\.venv\Scripts\python.exe"),
            ),
        )
        ats_docs = _run_live_ats(ats_py)
        b2b_docs = _run_live_b2b(b2b_py)

    snapshot = build_artifacts(ats_docs, b2b_docs, args.output_dir)
    totals = snapshot["totals"]
    print(
        f"Built radar for {totals['companies_count']} companies | "
        f"{totals['total_open_roles']} total open roles | "
        f"{totals['sampled_jobs']} sampled jobs | "
        f"llms.txt {totals['llms_txt_pct']}% | "
        f"salary disclosed {totals['salary_disclosed_pct']}%"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
