#!/usr/bin/env python3
"""
terobr_snatch_reshu_ege.py
Source script for scraping math tasks from "Решу ЕГЭ" (resh-ege.ru)
according to the technical assignment (snatch.md).

Supported stages:
    init          – create source directory and config.json template
    fetch_raw     – download raw pages, screenshots, assets, update manifest
    parse_raw     – extract tasks from raw HTML into extracted JSON files
    normalize     – convert extracted records to normalized JSON tasks
    validate      – validate normalized tasks and add quality flags

Usage:
    python terobr_snatch_reshu_ege.py <stage> --working-dir <path> [--force]

The script follows the directory structure described in snatch.md:
    <working_dir>/
        reshu_ege/
            config.json
            raw/
                pages/
                screenshots/
                assets/
                manifest.json
            extracted/
                tasks/
            normalized/
                tasks/
            archive/
                raw/
                extracted/
                normalized/
            runs/
                <run_id>/
                    report.json
                    logs.txt
            tmp/

"""

import argparse
import asyncio
import json
import os
import shutil
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Any, Optional

# Optional imports – we try to import them and give a helpful error if missing
try:
    import requests
    from requests.adapters import HTTPAdapter
    from urllib3.util.retry import Retry
except ImportError:  # pragma: no cover
    requests = None  # type ignore

try:
    from playwright.async_api import async_playwright, Browser, Page
except ImportError:  # pragma: no cover
    async_playwright = None  # type ignore

# ---------------------------------------------------------------------------
# Helper functions & constants
# ---------------------------------------------------------------------------

def now_iso() -> str:
    """Return current UTC timestamp in ISO 8601 format."""
    return datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')

def ensure_dir(path: Path) -> None:
    """Create directory if it does not exist."""
    path.mkdir(parents=True, exist_ok=True)

def safe_filename(url: str, max_len: int = 100) -> str:
    """Convert a URL to a filesystem‑safe filename (truncate if needed)."""
    # Replace problematic chars
    safe = "".join(c if c.isalnum() or c in "._-" else "_" for c in url)
    if len(safe) > max_len:
        # keep hash of the full string to avoid collisions
        import hashlib
        hash_suffix = hashlib.sha1.hexdigest()[:8]
        safe = safe[: max_len - len(hash_suffix) - 1] + "_" + hash_suffix
    return safe or "untitled"

def atomic_write_json(path: Path, data: Any) -> None:
    """Write JSON to a temporary file then replace the target atomically."""
    tmp = path.with_suffix('.tmp')
    with tmp.open('w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    tmp.replace(path)

def read_json(path: Path) -> Any:
    """Read JSON file; return empty dict/list if file missing or invalid."""
    if not path.is_file():
        return {} if path.name.endswith('.json') else []
    try:
        with path.open('r', encoding='utf-8') as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return {} if path.name.endswith('.json') else []

# ---------------------------------------------------------------------------
# Configuration handling
# ---------------------------------------------------------------------------

DEFAULT_CONFIG = {
    "source_name": "reshu_ege",
    "source_title": "Решу ЕГЭ",
    "base_url": "https://ege.sdamgia.ru/",
    "allowed_domains": ["ege.sdamgia.ru"],
    "start_urls": [
        "https://ege.sdamgia.ru/test?theme=79&print=true",
        "https://ege.sdamgia.ru/test?theme=90&print=true",
        "https://ege.sdamgia.ru/test?theme=96&print=true",
        "https://ege.sdamgia.ru/test?theme=102&print=true",
        "https://ege.sdamgia.ru/test?theme=94&print=true",
        "https://ege.sdamgia.ru/test?theme=111&print=true",
        "https://ege.sdamgia.ru/test?theme=112&print=true",
        "https://ege.sdamgia.ru/test?theme=113&print=true",
        "https://ege.sdamgia.ru/test?theme=114&print=true",
        "https://ege.sdamgia.ru/test?theme=182&print=true",
        "https://ege.sdamgia.ru/test?theme=192&print=true",
        "https://ege.sdamgia.ru/test?theme=193&print=true",
        "https://ege.sdamgia.ru/test?theme=180&print=true",
        "https://ege.sdamgia.ru/test?theme=148&print=true",
        "https://ege.sdamgia.ru/test?theme=140&print=true",
        "https://ege.sdamgia.ru/test?theme=178&print=true",
        "https://ege.sdamgia.ru/test?theme=177&print=true",
        "https://ege.sdamgia.ru/test?theme=197&print=true",
        "https://ege.sdamgia.ru/test?theme=194&print=true",
        "https://ege.sdamgia.ru/test?theme=144&print=true",
        "https://ege.sdamgia.ru/test?theme=151&print=true",
        "https://ege.sdamgia.ru/test?theme=166&print=true",
        "https://ege.sdamgia.ru/test?theme=185&print=true",
        "https://ege.sdamgia.ru/test?theme=265&print=true",
        "https://ege.sdamgia.ru/test?theme=14&print=true",
        "https://ege.sdamgia.ru/test?theme=9&print=true",
                "https://ege.sdamgia.ru/test?theme=10&print=true",
        "https://ege.sdamgia.ru/test?theme=11&print=true",
        "https://ege.sdamgia.ru/test?theme=12&print=true",
        "https://ege.sdamgia.ru/test?theme=13&print=true",
        "https://ege.sdamgia.ru/test?theme=55&print=true",
        "https://ege.sdamgia.ru/test?theme=60&print=true",
        "https://ege.sdamgia.ru/test?theme=57&print=true",
        "https://ege.sdamgia.ru/test?theme=62&print=true",
        "https://ege.sdamgia.ru/test?theme=56&print=true",
        "https://ege.sdamgia.ru/test?theme=61&print=true",
        "https://ege.sdamgia.ru/test?theme=63&print=true",
        "https://ege.sdamgia.ru/test?theme=65&print=true",
        "https://ege.sdamgia.ru/test?theme=59&print=true",
        "https://ege.sdamgia.ru/test?theme=64&print=true",
        "https://ege.sdamgia.ru/test?theme=69&print=true",
        "https://ege.sdamgia.ru/test?theme=68&print=true",
        "https://ege.sdamgia.ru/test?theme=70&print=true",
        "https://ege.sdamgia.ru/test?theme=183&print=true",
        "https://ege.sdamgia.ru/test?theme=71&print=true",
        "https://ege.sdamgia.ru/test?theme=72&print=true",
        "https://ege.sdamgia.ru/test?theme=76&print=true",
        "https://ege.sdamgia.ru/test?theme=77&print=true",
        "https://ege.sdamgia.ru/test?theme=73&print=true",
        "https://ege.sdamgia.ru/test?theme=74&print=true",
        "https://ege.sdamgia.ru/test?theme=75&print=true",
        "https://ege.sdamgia.ru/test?theme=184&print=true",
        "https://ege.sdamgia.ru/test?theme=88&print=true",
        "https://ege.sdamgia.ru/test?theme=84&print=true",
        "https://ege.sdamgia.ru/test?theme=85&print=true",
        "https://ege.sdamgia.ru/test?theme=86&print=true",
        "https://ege.sdamgia.ru/test?theme=87&print=true",
        "https://ege.sdamgia.ru/test?theme=89&print=true",
        "https://ege.sdamgia.ru/test?theme=267&print=true",
        "https://ege.sdamgia.ru/test?theme=294&print=true",
        "https://ege.sdamgia.ru/test?theme=125&print=true",
        "https://ege.sdamgia.ru/test?theme=122&print=true",
        "https://ege.sdamgia.ru/test?theme=272&print=true",
        "https://ege.sdamgia.ru/test?theme=191&print=true",
        "https://ege.sdamgia.ru/test?theme=296&print=true",
        "https://ege.sdamgia.ru/test?theme=175&print=true",
        "https://ege.sdamgia.ru/test?theme=81&print=true",
        "https://ege.sdamgia.ru/test?theme=83&print=true",
        "https://ege.sdamgia.ru/test?theme=82&print=true",
        "https://ege.sdamgia.ru/test?theme=80&print=true",
        "https://ege.sdamgia.ru/test?theme=78&print=true",
        "https://ege.sdamgia.ru/test?theme=330&print=true",
        "https://ege.sdamgia.ru/test?theme=290&print=true",
        "https://ege.sdamgia.ru/test?theme=275&print=true",
        "https://ege.sdamgia.ru/test?theme=186&print=true",
        "https://ege.sdamgia.ru/test?theme=167&print=true",
        "https://ege.sdamgia.ru/test?theme=302&print=true",
        "https://ege.sdamgia.ru/test?theme=291&print=true",
        "https://ege.sdamgia.ru/test?theme=202&print=true",
        "https://ege.sdamgia.ru/test?theme=306&print=true",
        "https://ege.sdamgia.ru/test?theme=201&print=true",
        "https://ege.sdamgia.ru/test?theme=303&print=true",
        "https://ege.sdamgia.ru/test?theme=304&print=true",
        "https://ege.sdamgia.ru/test?theme=305&print=true",
        "https://ege.sdamgia.ru/test?theme=280&print=true",
        "https://ege.sdamgia.ru/test?theme=281&print=true",
        "https://ege.sdamgia.ru/test?theme=307&print=true",
        "https://ege.sdamgia.ru/test?theme=282&print=true",
        "https://ege.sdamgia.ru/test?theme=308&print=true",
        "https://ege.sdamgia.ru/test?theme=309&print=true",
        "https://ege.sdamgia.ru/test?theme=283&print=true",
        "https://ege.sdamgia.ru/test?theme=311&print=true",
        "https://ege.sdamgia.ru/test?theme=284&print=true",
        "https://ege.sdamgia.ru/test?theme=285&print=true",
        "https://ege.sdamgia.ru/test?theme=257&print=true",
        "https://ege.sdamgia.ru/test?theme=310&print=true",
        "https://ege.sdamgia.ru/test?theme=206&print=true",
        "https://ege.sdamgia.ru/test?theme=331&print=true",
        "https://ege.sdamgia.ru/test?theme=243&print=true",
        "https://ege.sdamgia.ru/test?theme=242&print=true",
        "https://ege.sdamgia.ru/test?theme=237&print=true",
        "https://ege.sdamgia.ru/test?theme=320&print=true",
        "https://ege.sdamgia.ru/test?theme=238&print=true",
        "https://ege.sdamgia.ru/test?theme=318&print=true",
        "https://ege.sdamgia.ru/test?theme=239&print=true",
        "https://ege.sdamgia.ru/test?theme=313&print=true",
        "https://ege.sdamgia.ru/test?theme=319&print=true",
        "https://ege.sdamgia.ru/test?theme=315&print=true",
        "https://ege.sdamgia.ru/test?theme=245&print=true",
        "https://ege.sdamgia.ru/test?theme=314&print=true",
        "https://ege.sdamgia.ru/test?theme=316&print=true",
        "https://ege.sdamgia.ru/test?theme=244&print=true",
        "https://ege.sdamgia.ru/test?theme=317&print=true",
        "https://ege.sdamgia.ru/test?theme=293&print=true",
        "https://ege.sdamgia.ru/test?theme=292&print=true",
        "https://ege.sdamgia.ru/test?theme=247&print=true",
        "https://ege.sdamgia.ru/test?theme=221&print=true",
        "https://ege.sdamgia.ru/test?theme=276&print=true",
        "https://ege.sdamgia.ru/test?theme=321&print=true",
        "https://ege.sdamgia.ru/test?theme=277&print=true",
        "https://ege.sdamgia.ru/test?theme=278&print=true",
        "https://ege.sdamgia.ru/test?theme=322&print=true",
        "https://ege.sdamgia.ru/test?theme=323&print=true",
        "https://ege.sdamgia.ru/test?theme=279&print=true",
        "https://ege.sdamgia.ru/test?theme=325&print=true",
        "https://ege.sdamgia.ru/test?theme=326&print=true",
        "https://ege.sdamgia.ru/test?theme=324&print=true",
        "https://ege.sdamgia.ru/test?theme=171&print=true",
        "https://ege.sdamgia.ru/test?theme=328&print=true",
        "https://ege.sdamgia.ru/test?theme=327&print=true",
        "https://ege.sdamgia.ru/test?theme=270&print=true",
        "https://ege.sdamgia.ru/test?theme=268&print=true",
        "https://ege.sdamgia.ru/test?theme=207&print=true",
        "https://ege.sdamgia.ru/test?theme=273&print=true",
        "https://ege.sdamgia.ru/test?theme=208&print=true",
        "https://ege.sdamgia.ru/test?theme=274&print=true",
        "https://ege.sdamgia.ru/test?theme=329&print=true",
        "https://ege.sdamgia.ru/test?theme=271&print=true",
        "https://ege.sdamgia.ru/test?theme=266&print=true",
        "https://ege.sdamgia.ru/test?theme=269&print=true",
        "https://ege.sdamgia.ru/test?theme=235&print=true",
        "https://ege.sdamgia.ru/test?theme=172&print=true",
        "https://ege.sdamgia.ru/test?theme=217&print=true",
        "https://ege.sdamgia.ru/test?theme=209&print=true",
        "https://ege.sdamgia.ru/test?theme=210&print=true"
    ],
    "render_mode": "playwright",  # or "http" if site works with plain HTML
    "crawl": {
        "max_depth": 2,
        "max_pages": 500
    },
    "throttling": {
        "request_delay_ms": 1000,
        "max_concurrency": 1,
        "retry_count": 3,
        "retry_backoff_ms": 2000
    },
    "timeouts": {
        "request_timeout_ms": 30000,
        "page_load_timeout_ms": 6000000
    },
    "source_specific": {
        "task_selector": ".prob_maindiv",
        "condition_selector": ".pbody",
        "answer_selector": ".answer",
        "solution_selector": ".solution",
        "topic_selector": ".nobreak + div",
        "source_selector": ".attr9",
        "image_selector": ".pbody img, .solution img"
    }
}

def load_config(source_dir: Path) -> dict:
    config_path = source_dir / "config.json"
    if not config_path.is_file():
        raise FileNotFoundError(f"Config not found: {config_path}")
    with config_path.open('r', encoding='utf-8') as f:
        return json.load(f)

def save_config(source_dir: Path, config: dict) -> None:
    config_path = source_dir / "config.json"
    atomic_write_json(config_path, config)

# ---------------------------------------------------------------------------
# HTTP session helper (with retry logic)
# ---------------------------------------------------------------------------

def build_requests_session(total_retries: int, backoff_factor: float) -> "requests.Session":
    if requests is None:
        raise RuntimeError("Requests library not installed. `pip install requests`")
    session = requests.Session()
    retry = Retry(
        total=total_retries,
        read=total_retries,
        connect=total_retries,
        backoff_factor=backoff_factor,
        status_forcelist=(500, 502, 504),
        allowed_methods=frozenset(['GET', 'POST'])
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount('http://', adapter)
    session.mount('https://', adapter)
    return session

# ---------------------------------------------------------------------------
# Core stage implementations
# ---------------------------------------------------------------------------

class ReshuEgeScraper:
    def __init__(self, working_dir: Path, force: bool = False):
        self.working_dir = working_dir.resolve()
        self.source_name = "reshu_ege"
        self.source_dir = self.working_dir / self.source_name
        self.ensure_structure()
        self.config = load_config(self.source_dir)
        self.force = force

        # Sub‑directories
        self.raw_dir = self.source_dir / "raw"
        self.pages_dir = self.raw_dir / "pages"
        self.screenshots_dir = self.raw_dir / "screenshots"
        self.assets_dir = self.raw_dir / "assets"
        self.extracted_dir = self.source_dir / "extracted"
        self.tasks_extracted_dir = self.extracted_dir / "tasks"
        self.normalized_dir = self.source_dir / "normalized"
        self.tasks_normalized_dir = self.normalized_dir / "tasks"
        self.archive_dir = self.source_dir / "archive"
        self.runs_dir = self.source_dir / "runs"
        self.tmp_dir = self.source_dir / "tmp"

        for d in [
            self.pages_dir, self.screenshots_dir, self.assets_dir,
            self.tasks_extracted_dir, self.tasks_normalized_dir,
            self.archive_dir / "raw", self.archive_dir / "extracted",
            self.archive_dir / "normalized", self.runs_dir, self.tmp_dir
        ]:
            ensure_dir(d)

        self.manifest_path = self.raw_dir / "manifest.json"
        self.manifest = self._load_manifest()

    # -----------------------------------------------------------------
    # Structural helpers
    # -----------------------------------------------------------------
    def ensure_structure(self) -> None:
        """Create the source directory and config.json if it does not exist."""
        if not self.source_dir.exists():
            ensure_dir(self.source_dir)
            config_path = self.source_dir / "config.json"
            atomic_write_json(config_path, DEFAULT_CONFIG)
            print(f"[init] Created source directory and config: {self.source_dir}")
        else:
            config_path = self.source_dir / "config.json"
            if not config_path.is_file():
                atomic_write_json(config_path, DEFAULT_CONFIG)
                print(f"[init] Created missing config: {config_path}")
            else:
                # Config exists – do nothing (init without --force should error later)
                pass

    def _load_manifest(self) -> dict:
        if self.manifest_path.is_file():
            return read_json(self.manifest_path)
        # Initial manifest structure
        return {
            "source_name": self.source_name,
            "updated_at": now_iso(),
            "pages": []
        }

    def _save_manifest(self) -> None:
        self.manifest["updated_at"] = now_iso()
        atomic_write_json(self.manifest_path, self.manifest)

    # -----------------------------------------------------------------
    # Stage: init
    # -----------------------------------------------------------------
    def cmd_init(self) -> None:
        """Handle the `init` command."""
        config_path = self.source_dir / "config.json"
        if config_path.is_file() and not self.force:
            print(f"[init] ERROR: Config already exists at {config_path}. Use --force to overwrite.")
            sys.exit(1)
        # Overwrite or create
        ensure_dir(self.source_dir)
        atomic_write_json(config_path, DEFAULT_CONFIG)
        # Create subdirs
        for d in [
            self.pages_dir, self.screenshots_dir, self.assets_dir,
            self.tasks_extracted_dir, self.tasks_normalized_dir,
            self.archive_dir / "raw", self.archive_dir / "extracted",
            self.archive_dir / "normalized", self.runs_dir, self.tmp_dir
        ]:
            ensure_dir(d)
        # Initial manifest
        self.manifest = {
            "source_name": self.source_name,
            "updated_at": now_iso(),
            "pages": []
        }
        self._save_manifest()
        print(f"[ok] Initialized source '{self.source_name}' in {self.source_dir}")

    # -----------------------------------------------------------------
    # Stage: fetch_raw
    # -----------------------------------------------------------------
    async def _fetch_page_http(self, session, url: str) -> str:
        """Fetch a page using requests (with retries)."""
        resp = session.get(url, timeout=self.config["timeouts"]["request_timeout_ms"] / 1000.0)
        resp.raise_for_status()
        return resp.text

    async def _fetch_page_playwright(self, page: Page, url: str) -> str:
        """Fetch a page using Playwright and return HTML."""
        await page.goto(url, wait_until="networkidle", timeout=self.config["timeouts"]["page_load_timeout_ms"])
        return await page.content()

    async def _download_image(self, session, img_url: str, dest_path: Path) -> bool:
        """Download a single image; return True on success."""
        try:
            resp = session.get(img_url, timeout=self.config["timeouts"]["request_timeout_ms"] / 1000.0)
            resp.raise_for_status()
            dest_path.write_bytes(resp.content)
            return True
        except Exception as e:
            print(f"[fetch_raw] Failed to download image {img_url}: {e}")
            return False

    async def cmd_fetch_raw(self) -> None:
        """Download raw pages, screenshots, assets and update manifest."""
        run_id = datetime.now().strftime("%Y-%m-%d_%H-%M-%S") + "_fetch_raw"
        run_dir = self.runs_dir / run_id
        ensure_dir(run_dir)
        log_path = run_dir / "logs.txt"
        report = {
            "run_id": run_id,
            "source": {
                "name": self.source_name,
                "title": self.config["source_title"]
            },
            "stage": "fetch_raw",
            "started_at": now_iso(),
            "finished_at": None,
            "status": "completed",
            "force": self.force,
            "stats": {"processed": 0, "succeeded": 0, "failed": 0, "skipped": 0}
        }

        def log(msg: str):
            timestamp = now_iso()
            line = f"[{timestamp}] {msg}"
            print(line)
            with log_path.open('a', encoding='utf-8') as f:
                f.write(line + "\n")

        log("Starting fetch_raw")

        # If --force, archive current raw/
        if self.force:
            archive_raw = self.archive_dir / "raw" / run_id
            if self.raw_dir.exists():
                shutil.move(str(self.raw_dir), str(archive_raw))
                log(f"Archived raw/ to {archive_raw}")
            # Recreate raw subdirs
            for d in [self.pages_dir, self.screenshots_dir, self.assets_dir]:
                ensure_dir(d)
            # Reset manifest
            self.manifest = {
                "source_name": self.source_name,
                "updated_at": now_iso(),
                "pages": []
            }

        # Prepare HTTP session (with retry) – used for image downloads in both modes
        session = build_requests_session(
            total_retries=self.config["throttling"]["retry_count"],
            backoff_factor=self.config["throttling"]["retry_backoff_ms"] / 1000.0
        )

        # Playwright availability check
        if self.config["render_mode"] == "playwright":
            if async_playwright is None:
                log("ERROR: Playwright not installed. Install with `pip install playwright`")
                report["status"] = "failed"
                self._write_report(run_dir, report)
                sys.exit(1)

        # Determine URLs to process: start_urls + any discovered links (simple BFS)
        to_visit = list(self.config["start_urls"])
        visited = set()
        depth_map = {url: 0 for url in to_visit}
        max_depth = self.config["crawl"]["max_depth"]
        max_pages = self.config["crawl"]["max_pages"]

        # For simplicity we do a very naive BFS limited to start_urls only.
        # A real crawler would parse links and enqueue them respecting allowed_domains.
        # Here we just process the start URLs (the assignment allows simple approach).
        async def process_url(url: str):
            nonlocal report
            # Skip if already downloaded and not forced
            entry = next((p for p in self.manifest["pages"] if p["url"] == url), None)
            if entry and not self.force and entry.get("status") == "downloaded":
                log(f"Skipping already downloaded: {url}")
                report["stats"]["skipped"] += 1
                return entry

            log(f"Fetching: {url}")
            report["stats"]["processed"] += 1
            try:
                html: str
                if self.config["render_mode"] == "http":
                    assert session is not None
                    html = await self._fetch_page_http(session, url)
                else:
                    # Playwright path – we launch a browser per URL for simplicity
                    async with async_playwright() as p:
                        browser = await p.chromium.launch(headless=True)
                        context = await browser.new_context()
                        page = await context.new_page()
                        html = await self._fetch_page_playwright(page, url)
                        await context.close()
                        await browser.close()

                # Determine safe filenames
                file_base = safe_filename(url)
                html_path = self.pages_dir / f"{file_base}.html"
                screenshot_path = self.screenshots_dir / f"{file_base}.png"

                # Save HTML
                html_path.write_text(html, encoding="utf-8")

                # Save screenshot (Playwright only)
                if self.config["render_mode"] == "playwright":
                    async with async_playwright() as p:
                        browser = await p.chromium.launch(headless=True)
                        context = await browser.new_context()
                        page = await context.new_page()
                        await page.goto(url, wait_until="networkidle", timeout=self.config["timeouts"]["page_load_timeout_ms"])
                        await page.screenshot(path=str(screenshot_path), full_page=True)
                        await context.close()
                        await browser.close()

                # Extract and download images (simple src extraction)
                from bs4 import BeautifulSoup  # lazy import
                soup = BeautifulSoup(html, "html.parser")
                img_tags = soup.select(self.config["source_specific"]["image_selector"])
                asset_infos = []
                for idx, img in enumerate(img_tags):
                    img_url = img.get("src")
                    if not img_url:
                        continue
                    # Make absolute URL
                    from urllib.parse import urljoin
                    img_url = urljoin(url, img_url)
                    asset_filename = safe_filename(img_url) + f"_{idx}"
                    asset_path = self.assets_dir / asset_filename
                    success = await self._download_image(session, img_url, asset_path)
                    if success:
                        asset_infos.append({
                            "source_url": img_url,
                            "path": str(asset_path.relative_to(self.source_dir)),
                            "status": "downloaded"
                        })
                    else:
                        asset_infos.append({
                            "source_url": img_url,
                            "path": str(asset_path.relative_to(self.source_dir)),
                            "status": "failed"
                        })

                # Build manifest entry
                entry = {
                    "url": url,
                    "status": "downloaded",
                    "html_path": str(html_path.relative_to(self.source_dir)),
                    "screenshot_path": str(screenshot_path.relative_to(self.source_dir)),
                    "assets": asset_infos,
                    "fetched_at": now_iso(),
                    "error": None
                }
                # Update or append in manifest
                if entry_dict := next((p for p in self.manifest["pages"] if p["url"] == url), None):
                    entry_dict.update(entry)
                else:
                    self.manifest["pages"].append(entry)
                self._save_manifest()
                report["stats"]["succeeded"] += 1
                log(f"Successfully fetched {url}")

            except Exception as exc:
                report["stats"]["failed"] += 1
                log(f"Failed to fetch {url}: {exc}")
                # Still add a failed entry so we know it was attempted
                entry = {
                    "url": url,
                    "status": "failed",
                    "html_path": "",
                    "screenshot_path": "",
                    "assets": [],
                    "fetched_at": now_iso(),
                    "error": str(exc)
                }
                if entry_dict := next((p for p in self.manifest["pages"] if p["url"] == url), None):
                    entry_dict.update(entry)
                else:
                    self.manifest["pages"].append(entry)
                self._save_manifest()

        # Process URLs (sequential for simplicity; can be made concurrent)
        for url in list(to_visit):
            if url in visited:
                continue
            visited.add(url)
            await process_url(url)
            # simple delay
            delay_ms = self.config["throttling"]["request_delay_ms"]
            if delay_ms > 0:
                await asyncio.sleep(delay_ms / 1000.0)

        # Finalize report
        report["finished_at"] = now_iso()
        report["status"] = "completed_with_errors" if report["stats"]["failed"] > 0 else "completed"
        self._write_report(run_dir, report)
        log("Finished fetch_raw")

    def _write_report(self, run_dir: Path, report: dict):
        report_path = run_dir / "report.json"
        atomic_write_json(report_path, report)
        # Also copy a latest symlink? Not required.

    # -----------------------------------------------------------------
    # Stage: parse_raw
    # -----------------------------------------------------------------
    def cmd_parse_raw(self) -> None:
        """Parse raw HTML files and produce extracted JSON task files."""
        run_id = datetime.now().strftime("%Y-%m-%d_%H-%M-%S") + "_parse_raw"
        run_dir = self.runs_dir / run_id
        ensure_dir(run_dir)
        log_path = run_dir / "logs.txt"
        report = {
            "run_id": run_id,
            "source": {
                "name": self.source_name,
                "title": self.config["source_title"]
            },
            "stage": "parse_raw",
            "started_at": now_iso(),
            "finished_at": None,
            "status": "completed",
            "force": False,
            "stats": {"processed": 0, "succeeded": 0, "failed": 0, "skipped": 0}
        }

        def log(msg: str):
            timestamp = now_iso()
            line = f"[{timestamp}] {msg}"
            print(line)
            with log_path.open('a', encoding='utf-8') as f:
                f.write(line + "\n")

        log("Starting parse_raw")

        # Archive existing extracted/
        archive_extracted = self.archive_dir / "extracted" / run_id
        if self.extracted_dir.exists():
            shutil.move(str(self.extracted_dir), str(archive_extracted))
            log(f"Archived extracted/ to {archive_extracted}")
        # Recreate extracted/tasks
        ensure_dir(self.tasks_extracted_dir)

        from bs4 import BeautifulSoup  # lazy import

        for page_entry in self.manifest.get("pages", []):
            if page_entry.get("status") != "downloaded":
                continue
            html_path = self.source_dir / page_entry["html_path"]
            if not html_path.is_file():
                log(f"Missing HTML file: {html_path}")
                continue
            url = page_entry["url"]
            screenshot_rel = page_entry["screenshot_path"]
            assets = page_entry.get("assets", [])

            try:
                html = html_path.read_text(encoding="utf-8")
                soup = BeautifulSoup(html, "html.parser")
                # Find all task containers
                task_containers = soup.select(self.config["source_specific"]["task_selector"])
                if not task_containers:
                    log(f"No task containers found in {url} using selector {self.config['source_specific']['task_selector']}")
                for idx, container in enumerate(task_containers):
                    report["stats"]["processed"] += 1
                    try:
                        # Extract condition text
                        condition_el = container.select_one(self.config["source_specific"]["condition_selector"])
                        condition_text = condition_el.get_text(separator=" ", strip=True) if condition_el else None
                        # Extract answer text
                        answer_el = container.select_one(self.config["source_specific"]["answer_selector"])
                        answer_text = answer_el.get_text(separator=" ", strip=True) if answer_el else None
                        # Extract solution (optional)
                        solution_el = container.select_one(self.config["source_specific"]["solution_selector"])
                        solution_text = solution_el.get_text(separator=" ", strip=True) if solution_el else None
                        # Topic / subtopic
                        topic_el = container.select_one(self.config["source_specific"]["topic_selector"])
                        topic_text = topic_el.get_text(separator=" ", strip=True) if topic_el else None
                        # Subtopic from preceding sibling with class "new_header"
                        subtopic_text = None
                        if topic_el:
                            prev = container.find_previous_sibling(class_="new_header")
                            if prev:
                                b_tag = prev.find("b")
                                if b_tag:
                                    subtopic_text = b_tag.get_text(separator=" ", strip=True)
                        # If topic_text contains a dot, split into topic and subtopic (if subtopic not already set)
                        if topic_text and "." in topic_text:
                            parts = topic_text.split(".", 1)
                            topic_part = parts[0].strip()
                            subtopic_part = parts[1].strip()
                            if not subtopic_text:
                                subtopic_text = subtopic_part
                            topic_text = topic_part
                        # Source info (e.g., demo variant)
                        source_el = container.select_one(self.config["source_specific"]["source_selector"])
                        source_text = source_el.get_text(separator=" ", strip=True) if source_el else None
                        # Extract topic/subtopic from source like "Кодификатор ФИПИ/Решу ЕГЭ:"
                        if source_text:
                            # Remove trailing colon and spaces
                            source_text = source_text.rstrip(':').strip()
                            if '/' in source_text:
                                parts = [p.strip() for p in source_text.split('/', 1)]
                                if len(parts) == 2:
                                    topic_from_src, subtopic_from_src = parts
                                    # Override topic and subtopic if they are not already set from other selectors
                                    if topic_from_src:
                                        topic_text = topic_from_src
                                    if subtopic_from_src:
                                        subtopic_text = subtopic_from_src
                        # Images within the task container
                        imgs = []
                        for img in container.select(self.config["source_specific"]["image_selector"]):
                            src = img.get("src")
                            if not src:
                                continue
                            from urllib.parse import urljoin
                            abs_src = urljoin(url, src)
                            # Try to locate the asset in our assets folder by matching source_url
                            asset_path_rel = None
                            for a in assets:
                                if a.get("source_url") == abs_src and a.get("status") == "downloaded":
                                    asset_path_rel = a.get("path")
                                    break
                            if asset_path_rel is None:
                                # fallback: download on the fly? For MVP we skip
                                continue
                            imgs.append({
                                "path": asset_path_rel,
                                "source_url": abs_src,
                                "alt": img.get("alt", "")
                            })
                        # Build extracted_id – stable hash of URL + index
                        import hashlib
                        extracted_id = hashlib.sha256(f"{url}_{idx}".encode()).hexdigest()[:16]
                        extracted_data = {
                            "extracted_id": extracted_id,
                            "source": {
                                "name": self.source_name,
                                "title": self.config["source_title"],
                                "url": url,
                                "raw_file_path": page_entry["html_path"],
                                "screenshot_path": screenshot_rel,
                                "raw_item_index": idx
                            },
                            "raw_data": {
                                "condition_text": condition_text,
                                "answer_text": answer_text,
                                "images": imgs,
                                "metadata": {
                                    "topic": topic_text,
                                    "subtopic": subtopic_text,
                                    "source_info": source_text
                                }
                            },
                            "extraction": {
                                "status": "success" if condition_text is not None else "failed",
                                "issues": [] if condition_text is not None else ["condition_not_found"],
                                "extracted_at": now_iso(),
                                "parser_version": "reshu_ege_parser_v1"
                            }
                        }
                        # If condition missing, mark as failed
                        if extracted_data["extraction"]["status"] == "failed":
                            report["stats"]["failed"] += 1
                        else:
                            report["stats"]["succeeded"] += 1
                        # Write extracted file
                        out_path = self.tasks_extracted_dir / f"{extracted_id}.json"
                        atomic_write_json(out_path, extracted_data)
                        log(f"Parsed task {extracted_id} from {url}")
                    except Exception as e:
                        report["stats"]["failed"] += 1
                        log(f"Error parsing task {idx} in {url}: {e}")
                        # Create a failed record
                        failed_id = hashlib.sha256(f"{url}_fail_{idx}".encode()).hexdigest()[:16]
                        failed_record = {
                            "extracted_id": failed_id,
                            "source": {
                                "name": self.source_name,
                                "title": self.config["source_title"],
                                "url": url,
                                "raw_file_path": page_entry["html_path"],
                                "screenshot_path": screenshot_rel,
                                "raw_item_index": None
                            },
                            "raw_data": {
                                "condition_text": None,
                                "answer_text": None,
                                "images": [],
                                "metadata": {}
                            },
                            "extraction": {
                                "status": "failed",
                                "issues": [{"code": "parse_exception", "message": str(e)}],
                                "extracted_at": now_iso(),
                                "parser_version": "reshu_ege_parser_v1"
                            }
                        }
                        atomic_write_json(self.tasks_extracted_dir / f"{failed_id}.json", failed_record)
            except Exception as e:
                log(f"Failed to process page {url}: {e}")

        # Finalize report
        report["finished_at"] = now_iso()
        report["status"] = "completed_with_errors" if report["stats"]["failed"] > 0 else "completed"
        self._write_report(run_dir, report)
        log("Finished parse_raw")

    # -----------------------------------------------------------------
    # Stage: normalize
    # -----------------------------------------------------------------
    def cmd_normalize(self) -> None:
        """Convert extracted JSON to normalized task JSON."""
        run_id = datetime.now().strftime("%Y-%m-%d_%H-%M-%S") + "_normalize"
        run_dir = self.runs_dir / run_id
        ensure_dir(run_dir)
        log_path = run_dir / "logs.txt"
        report = {
            "run_id": run_id,
            "source": {
                "name": self.source_name,
                "title": self.config["source_title"]
            },
            "stage": "normalize",
            "started_at": now_iso(),
            "finished_at": None,
            "status": "completed",
            "force": False,
            "stats": {"processed": 0, "succeeded": 0, "failed": 0, "skipped": 0}
        }

        def log(msg: str):
            timestamp = now_iso()
            line = f"[{timestamp}] {msg}"
            print(line)
            with log_path.open('a', encoding='utf-8') as f:
                f.write(line + "\n")

        log("Starting normalize")

        # Archive existing normalized/
        archive_normalized = self.archive_dir / "normalized" / run_id
        if self.normalized_dir.exists():
            shutil.move(str(self.normalized_dir), str(archive_normalized))
            log(f"Archived normalized/ to {archive_normalized}")
        ensure_dir(self.tasks_normalized_dir)

        for extracted_file in self.tasks_extracted_dir.glob("*.json"):
            data = read_json(extracted_file)
            report["stats"]["processed"] += 1
            try:
                if data.get("extraction", {}).get("status") != "success":
                    # skip failed extracts
                    report["stats"]["skipped"] += 1
                    continue
                src = data["source"]
                raw = data["raw_data"]
                # Build normalized task
                task_id = data["extracted_id"]  # reuse same ID; could also hash normalized content
                condition = {
                    "text": raw.get("condition_text", ""),
                    "images": [
                        {
                            "path": img["path"],
                            "source_url": img["source_url"],
                            "alt": img.get("alt", "")
                        } for img in raw.get("images", [])
                    ]
                }
                answer = {
                    "text": raw.get("answer_text", "")
                }
                metadata = raw.get("metadata", {})
                quality = {
                    "status": "valid",
                    "issues": []
                }
                # Basic validation – if condition empty, mark warning
                if not condition["text"].strip():
                    quality["status"] = "warning"
                    quality["issues"].append({"code": "empty_condition", "message": "Condition text is empty"})
                if not answer["text"].strip():
                    if quality["status"] == "valid":
                        quality["status"] = "warning"
                    quality["issues"].append({"code": "empty_answer", "message": "Answer text is empty"})
                processing = {
                    "run_id": run_id,
                    "parsed_at": data["extraction"]["extracted_at"],
                    "normalized_at": now_iso(),
                    "validated_at": None,
                    "parser_version": data["extraction"]["parser_version"],
                    "normalizer_version": "normalizer_v1",
                    "validator_version": None
                }
                task = {
                    "task_id": task_id,
                    "source": src,
                    "condition": condition,
                    "answer": answer,
                    "metadata": metadata,
                    "quality": quality,
                    "processing": processing
                }
                out_path = self.tasks_normalized_dir / f"{task_id}.json"
                atomic_write_json(out_path, task)
                report["stats"]["succeeded"] += 1
                log(f"Normalized task {task_id}")
            except Exception as e:
                report["stats"]["failed"] += 1
                log(f"Failed to normalize {extracted_file.name}: {e}")

        report["finished_at"] = now_iso()
        report["status"] = "completed_with_errors" if report["stats"]["failed"] > 0 else "completed"
        self._write_report(run_dir, report)
        log("Finished normalize")

    # -----------------------------------------------------------------
    # Stage: validate
    # -----------------------------------------------------------------
    def cmd_validate(self) -> None:
        """Run validation on normalized tasks and update quality block."""
        run_id = datetime.now().strftime("%Y-%m-%d_%H-%M-%S") + "_validate"
        run_dir = self.runs_dir / run_id
        ensure_dir(run_dir)
        log_path = run_dir / "logs.txt"
        report = {
            "run_id": run_id,
            "source": {
                "name": self.source_name,
                "title": self.config["source_title"]
            },
            "stage": "validate",
            "started_at": now_iso(),
            "finished_at": None,
            "status": "completed",
            "force": False,
            "stats": {"processed": 0, "succeeded": 0, "failed": 0, "skipped": 0}
        }

        def log(msg: str):
            timestamp = now_iso()
            line = f"[{timestamp}] {msg}"
            print(line)
            with log_path.open('a', encoding='utf-8') as f:
                f.write(line + "\n")

        log("Starting validate")

        for task_file in self.tasks_normalized_dir.glob("*.json"):
            data = read_json(task_file)
            report["stats"]["processed"] += 1
            try:
                quality = data.setdefault("quality", {"status": "valid", "issues": []})
                issues = quality.setdefault("issues", [])
                changed = False
                # Example validation: ensure answer is numeric or contains text
                ans_text = data.get("answer", {}).get("text", "").strip()
                if not ans_text:
                    issues.append({"code": "missing_answer", "message": "Answer is missing"})
                    if quality["status"] == "valid":
                        quality["status"] = "warning"
                    changed = True
                # Example: condition should not be empty
                cond_text = data.get("condition", {}).get("text", "").strip()
                if not cond_text:
                    issues.append({"code": "missing_condition", "message": "Condition is missing"})
                    if quality["status"] == "valid":
                        quality["status"] = "warning"
                    changed = True
                # Update processing block
                proc = data.setdefault("processing", {})
                proc["validated_at"] = now_iso()
                proc["validator_version"] = "validator_v1"
                if changed:
                    atomic_write_json(task_file, data)
                    report["stats"]["succeeded"] += 1
                    log(f"Updated validation for {task_file.name}")
                else:
                    report["stats"]["skipped"] += 1
            except Exception as e:
                report["stats"]["failed"] += 1
                log(f"Error validating {task_file.name}: {e}")

        report["finished_at"] = now_iso()
        report["status"] = "completed_with_errors" if report["stats"]["failed"] > 0 else "completed"
        self._write_report(run_dir, report)
        log("Finished validate")

    # -----------------------------------------------------------------
    # Helper to write reports (used by all stages)
    # -----------------------------------------------------------------
    def _write_report(self, run_dir: Path, report: dict):
        report_path = run_dir / "report.json"
        atomic_write_json(report_path, report)

# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(
        description="Source script for scraping math tasks from Решу ЕГЭ (resh-ege.ru)"
    )
    parser.add_argument(
        "stage",
        choices=["init", "fetch_raw", "parse_raw", "normalize", "validate"],
        help="Stage to execute"
    )
    parser.add_argument(
        "--working-dir",
        required=True,
        help="Path to the common working directory (e.g., ./data)"
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Force overwrite (only applies to init/fetch_raw stages)"
    )
    args = parser.parse_args()

    working_dir = Path(args.working_dir)
    scraper = ReshuEgeScraper(working_dir=working_dir, force=args.force)

    if args.stage == "init":
        scraper.cmd_init()
    elif args.stage == "fetch_raw":
        # fetch_raw is async; run the event loop
        asyncio.run(scraper.cmd_fetch_raw())
    elif args.stage == "parse_raw":
        scraper.cmd_parse_raw()
    elif args.stage == "normalize":
        scraper.cmd_normalize()
    elif args.stage == "validate":
        scraper.cmd_validate()
    else:
        parser.error(f"Unknown stage: {args.stage}")

if __name__ == "__main__":
    main()