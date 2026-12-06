"""Watch Amazon and Google careers for new SDE I / SDE II / intern roles.

Run it on a schedule (GitHub Actions, see .github/workflows/track.yml).
New jobs are sent to Telegram when TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID
are set; otherwise they are printed. Seen job IDs are kept in seen.json.

Only uses the Python standard library.
"""

import html
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONFIG_FILE = ROOT / "config.json"
STATE_FILE = ROOT / "seen.json"
JOBS_FILE = ROOT / "JOBS.md"  # human-readable list of every open matching job

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"
)
MAX_MESSAGES_PER_RUN = 25
ALERT_AFTER_FAILURES = 4  # warn on Telegram after this many failed runs in a row


# ---------------------------------------------------------------- helpers

def fetch(url: str, attempts: int = 2) -> str:
    # amazon.jobs often takes 20-30 s per page, so allow a generous timeout and one retry.
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Language": "en-US,en"})
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.read().decode("utf-8", errors="replace")
        except Exception:
            if attempt == attempts:
                raise
            time.sleep(5)
    raise AssertionError("unreachable")


def any_match(patterns: list[str], text: str) -> bool:
    return any(re.search(p, text, re.I) for p in patterns)


def title_matches(title: str, include: list[str], exclude: list[str]) -> bool:
    return any_match(include, title) and not any_match(exclude, title)


YEARS_RE = re.compile(r"(\d+)\s*\+?\s*(?:or more\s+)?(?:years?|yrs?)\b", re.I)


def max_years(text: str) -> int:
    """Largest 'N years' figure in a qualifications text (0 if none)."""
    return max((int(n) for n in YEARS_RE.findall(text or "")), default=0)


# Each tracked job gets a "kind": "SDE" (the SDE watch list) or "Fresher".

# ---------------------------------------------------------------- Amazon

def amazon_search(country: str | None, query: str | None, pages: int):
    """Yield raw job dicts from amazon.jobs, newest first."""
    for page in range(pages):
        params = [("sort", "recent"), ("result_limit", "100"), ("offset", str(page * 100))]
        if query:
            params.append(("base_query", query))
        if country:  # one country per request (country=IND); country[] is ignored
            params.append(("country", country))
        data = json.loads(fetch("https://www.amazon.jobs/en/search.json?" + urllib.parse.urlencode(params)))
        batch = data.get("jobs", [])
        for j in batch:
            if not country or j.get("country_code") == country:
                yield j
        if len(batch) < 100:
            return
        time.sleep(1)


def amazon_record(j: dict, kind: str) -> dict:
    jid = str(j.get("id_icims") or j.get("id"))
    return {
        "id": jid,
        "kind": kind,
        "title": j.get("title", "").strip(),
        "location": j.get("normalized_location") or j.get("location", ""),
        "posted": j.get("posted_date", ""),
        "url": "https://www.amazon.jobs" + j.get("job_path", f"/en/jobs/{jid}"),
    }


def amazon_is_fresher(j: dict, cfg: dict) -> bool:
    title = j.get("title", "")
    if any_match(cfg["title_exclude"], title):
        return False
    if any_match(cfg["title_keywords"], title):
        return True
    return max_years(j.get("basic_qualifications", "")) <= cfg.get("max_years_experience", 1)


def amazon_jobs(cfg: dict) -> list[dict]:
    jobs: dict[str, dict] = {}
    countries = cfg.get("countries") or [None]  # empty list = anywhere

    sde = cfg.get("sde")
    if sde:
        for country in countries:
            for query in sde["queries"]:
                for j in amazon_search(country, query, sde.get("pages_per_query", 1)):
                    if title_matches(j.get("title", ""), sde["title_include"], sde["title_exclude"]):
                        rec = amazon_record(j, "SDE")
                        jobs[rec["id"]] = rec

    fresher = cfg.get("fresher")
    if fresher and fresher.get("enabled", True):
        # Every new job in the country (any title), keeping the entry-level ones.
        for country in countries:
            for j in amazon_search(country, None, fresher.get("pages", 3)):
                if amazon_is_fresher(j, fresher):
                    is_sde = sde and title_matches(j.get("title", ""), sde["title_include"], sde["title_exclude"])
                    rec = amazon_record(j, "SDE" if is_sde else "Fresher")
                    jobs.setdefault(rec["id"], rec)
    return list(jobs.values())


# ---------------------------------------------------------------- Google

LINK_RE = re.compile(r'href="jobs/results/(\d+)-([^"?]*)[^"]*"')


def parse_google_page(page: str) -> list[dict]:
    jobs = []
    for m in LINK_RE.finditer(page):
        jid, slug = m.group(1), m.group(2)
        # The job card runs from its <h3> title to its "Learn more" link.
        start = page.rfind("<h3", 0, m.start())
        card = page[start:m.start()] if start != -1 else ""
        parts = [html.unescape(p).strip() for p in re.split(r"<[^>]+>", card)]
        parts = [p for p in parts if p]
        title = parts[0] if parts else slug.replace("-", " ").title()
        location = level = ""
        for i, p in enumerate(parts[:-1]):
            if p == "place" and not location:
                location = parts[i + 1]
            elif p == "bar_chart" and not level:
                level = parts[i + 1]
        jobs.append({
            "id": jid,
            "title": html.unescape(title),
            "location": location,
            "level": level,
            "url": f"https://www.google.com/about/careers/applications/jobs/results/{jid}-{slug}",
        })
    return jobs


def google_search(q: str | None, levels: list[str], locations: list[str], pages: int):
    """Yield parsed job cards from Google Careers, newest first."""
    for page in range(1, pages + 1):
        params = [("sort_by", "date"), ("page", str(page))]
        if q:
            params.append(("q", q))
        params += [("location", loc) for loc in locations]
        params += [("target_level", lv) for lv in levels]
        url = "https://www.google.com/about/careers/applications/jobs/results/?" + urllib.parse.urlencode(params)
        found = parse_google_page(fetch(url))
        yield from found
        if len(found) < 20:
            return
        time.sleep(1)


def google_jobs(cfg: dict) -> list[dict]:
    jobs: dict[str, dict] = {}
    locations = cfg.get("locations", [])

    sde = cfg.get("sde")
    if sde:
        for search in sde["searches"]:
            for j in google_search(search.get("q"), search.get("target_level", []), locations,
                                   sde.get("pages_per_search", 1)):
                if title_matches(j["title"], sde["title_include"], sde["title_exclude"]):
                    jobs[j["id"]] = {**j, "kind": "SDE"}

    fresher = cfg.get("fresher")
    if fresher and fresher.get("enabled", True):
        # Every job Google itself labels Early career or Intern, any title.
        for j in google_search(None, fresher["target_level"], locations, fresher.get("pages", 5)):
            if not any_match(fresher["title_exclude"], j["title"]):
                is_sde = sde and title_matches(j["title"], sde["title_include"], sde["title_exclude"])
                jobs.setdefault(j["id"], {**j, "kind": "SDE" if is_sde else "Fresher"})
    return list(jobs.values())


# ---------------------------------------------------------------- notify

def send_telegram(text: str) -> None:
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        print("[telegram not configured]\n" + text + "\n")
        return
    body = urllib.parse.urlencode({
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": "true",
    }).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=body)
    try:
        urllib.request.urlopen(req, timeout=30).read()
    except Exception as e:  # never lose state because a message failed
        print(f"Telegram send failed: {e}", file=sys.stderr)
    time.sleep(0.5)


def format_job(company: str, job: dict) -> str:
    esc = html.escape
    icon = "🎓" if job["kind"] == "Fresher" else "🆕"
    lines = [f"{icon} <b>{company} · {job['kind']}</b>: {esc(job['title'])}"]
    meta = " · ".join(x for x in (job.get("location"), job.get("level"), job.get("posted")) if x)
    if meta:
        lines.append(esc(meta))
    lines.append(esc(job["url"]))
    return "\n".join(lines)


# ---------------------------------------------------------------- main

SOURCES = {"Amazon": ("amazon", amazon_jobs), "Google": ("google", google_jobs)}


def watch_enabled(company_cfg: dict, kind: str) -> bool:
    section = company_cfg.get(kind.lower())
    return bool(section) and section.get("enabled", True)


def jobs_page_url() -> str:
    """Link to JOBS.md on GitHub (only known when running in GitHub Actions)."""
    server, repo = os.environ.get("GITHUB_SERVER_URL"), os.environ.get("GITHUB_REPOSITORY")
    return f"{server}/{repo}/blob/{os.environ.get('GITHUB_REF_NAME', 'main')}/JOBS.md" if server and repo else ""


# ---------------------------------------------------------------- JOBS.md

def _posted_key(job: dict) -> float:
    try:
        return datetime.strptime(job.get("posted", ""), "%B %d, %Y").timestamp()
    except ValueError:
        return 0.0


def _md(text: str) -> str:
    return (text or "").replace("|", "\\|").replace("[", "\\[").replace("]", "\\]").strip()


def write_jobs_page(state: dict, now: str) -> None:
    now_dt = datetime.strptime(now, "%Y-%m-%d %H:%M UTC").replace(tzinfo=timezone.utc)
    sections = []
    for company, (key, _) in SOURCES.items():
        src = state.get(key, {})
        for kind in ("SDE", "Fresher"):
            jobs = [j for j in src.get("open", []) if j["kind"] == kind]
            if not jobs and kind not in src.get("seeded", []):
                continue
            seen = src.get("seen", {})
            first_seen = lambda j: seen.get(j["id"], {}).get("first_seen", "")
            jobs.sort(key=lambda j: (first_seen(j), _posted_key(j)), reverse=True)

            third = "Posted" if key == "amazon" else "Level"
            icon = "🎓" if kind == "Fresher" else "💻"
            rows = [f"## {icon} {company} · {kind} ({len(jobs)})", ""]
            if src.get("open_updated"):
                rows += [f"_Updated {src['open_updated']}_", ""]
            rows += [f"| Role | Location | {third} | Tracker found |", "|---|---|---|---|"]
            for j in jobs:
                found = first_seen(j)
                try:
                    fresh = (now_dt - datetime.strptime(found, "%Y-%m-%d %H:%M UTC")
                             .replace(tzinfo=timezone.utc)).total_seconds() < 86400
                except ValueError:
                    fresh = False
                col3 = j.get("posted") if key == "amazon" else j.get("level")
                rows.append(f"| {'🆕 ' if fresh else ''}[{_md(j['title'])}]({j['url']}) | {_md(j.get('location', ''))} "
                            f"| {_md(col3 or '')} | {found[:10]} |")
            sections.append("\n".join(rows))

    header = (
        "# Open jobs\n\n"
        f"Every open job the tracker currently matches, newest first. Refreshed every 15 minutes "
        f"(last run {now}). 🆕 = found in the last 24 hours. Tap a role to open it.\n"
    )
    JOBS_FILE.write_text(header + "\n" + "\n\n".join(sections) + "\n", encoding="utf-8")


def main() -> int:
    for stream in (sys.stdout, sys.stderr):  # emoji-safe printing on Windows consoles
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    config = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    state = json.loads(STATE_FILE.read_text(encoding="utf-8")) if STATE_FILE.exists() else {}
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    messages: list[str] = []
    errors = 0

    for company, (key, scraper) in SOURCES.items():
        if key not in config:
            continue
        src = state.setdefault(key, {"seen": {}, "failures": 0})
        try:
            jobs = scraper(config[key])
        except Exception as e:
            errors += 1
            src["failures"] = src.get("failures", 0) + 1
            print(f"{company}: fetch failed ({src['failures']} in a row): {e}", file=sys.stderr)
            if src["failures"] == ALERT_AFTER_FAILURES:
                messages.append(f"⚠️ Job tracker: {company} has failed {ALERT_AFTER_FAILURES} runs in a row. "
                                f"The site may have changed. Last error: {html.escape(str(e))[:300]}")
            continue

        # A watch list (SDE / Fresher) is "seeded" once its currently open jobs
        # have been recorded. Jobs found before that are stored silently, so
        # turning a list on never floods you with old postings.
        seeded = src.setdefault("seeded", ["SDE"] if src["seen"] else [])
        active = [k for k in ("SDE", "Fresher") if watch_enabled(config[key], k)]
        new = [j for j in jobs if j["id"] not in src["seen"]]
        for j in new:
            src["seen"][j["id"]] = {"title": j["title"], "kind": j["kind"], "first_seen": now}
        src["failures"] = 0
        src["open"] = [
            {k: j.get(k, "") for k in ("id", "kind", "title", "location", "level", "posted", "url")}
            for j in jobs if j["kind"] in active
        ]
        src["open_updated"] = now

        for kind in active:
            total = sum(1 for j in jobs if j["kind"] == kind)
            fresh = [j for j in new if j["kind"] == kind]
            if kind in seeded:
                print(f"{company} {kind}: {total} matching, {len(fresh)} new")
                messages += [format_job(company, j) for j in fresh]
            else:
                print(f"{company} {kind}: {total} matching (first run, not alerting)")
                messages.append(f"✅ Job tracker is now watching {company} {kind} jobs: {total} already open.")
                seeded.append(kind)

    # Save first, so a notification problem can never cause repeat alerts.
    # last_checked_day changes daily even when nothing is new, so the repo
    # stays active and GitHub never pauses the schedule for inactivity.
    page = jobs_page_url()
    if len(messages) > MAX_MESSAGES_PER_RUN:
        extra = len(messages) - MAX_MESSAGES_PER_RUN
        where = f"See them all: {page}" if page else "Check JOBS.md in the repo."
        messages = messages[:MAX_MESSAGES_PER_RUN] + [f"…and {extra} more new jobs. {where}"]
    if page and not state.get("jobs_page_announced"):
        messages.append(f"📋 Every open job is now listed here, refreshed every 15 minutes: {page}")
        state["jobs_page_announced"] = True

    state["last_checked_day"] = now[:10]
    STATE_FILE.write_text(json.dumps(state, indent=1, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    write_jobs_page(state, now)
    for msg in messages:
        send_telegram(msg)

    return 1 if errors == len([k for k in SOURCES.values() if k[0] in config]) else 0


if __name__ == "__main__":
    sys.exit(main())
