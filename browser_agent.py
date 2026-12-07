# browser_agent.py
"""
Local Chromium Browser Agent powered by browser-use (1.0.8) & Playwright.
Uses free local Browser('chromium') to browse websites like a human,
handle JavaScript-rendered portals, bypass basic bot blocks, and search/extract content.
"""

import os
import asyncio
from typing import Optional, List, Dict, Any

from config.settings import GEMINI_API_KEY, GEMINI_API_KEY_2
from config.logger import setup_logger

logger = setup_logger("browser_agent")


def _resolve_google_api_key() -> str:
    """Return a configured Gemini/Google API key if available."""
    for candidate in (
        os.environ.get("GOOGLE_API_KEY", ""),
        os.environ.get("GEMINI_API_KEY", ""),
        GEMINI_API_KEY,
        GEMINI_API_KEY_2,
    ):
        if candidate and "PASTE_" not in candidate and "YOUR_" not in candidate and len(candidate.strip()) > 10:
            return candidate.strip()
    return ""


def fetch_html_with_chromium(url: str, wait_ms: int = 2500, timeout_ms: int = 25000) -> str:
    """
    Fetch rendered HTML from a URL using a real local headless Chromium browser
    (Playwright). Bypasses basic HTTP/User-Agent bot blocks and hydrates JS pages.
    """
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = p.chromium.launch(
                headless=True,
                args=[
                    "--disable-blink-features=AutomationControlled",
                    "--no-sandbox",
                    "--disable-dev-shm-usage",
                ],
            )
            context = browser.new_context(
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0.0.0 Safari/537.36"
                ),
                viewport={"width": 1366, "height": 768},
                ignore_https_errors=True,
            )
            page = context.new_page()
            page.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
            )
            page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            page.wait_for_timeout(wait_ms)
            html = page.content()
            browser.close()
            return html
    except Exception as e:
        logger.warning(f"Local Chromium fetch failed for {url}: {e}")
        return ""


async def _run_browser_use_task_async(
    task: str,
    allowed_domains: Optional[List[str]] = None,
    max_steps: int = 20,
    timeout: int = 180,
    headless: bool = True,
) -> Optional[str]:
    """Run an autonomous browser-use Agent using free local Browser('chromium')."""
    from browser_use import Agent, Browser, ChatGoogle

    api_key = _resolve_google_api_key()
    if not api_key:
        logger.warning("No valid GOOGLE_API_KEY / GEMINI_API_KEY found for browser-use Agent.")
        return None

    os.environ["GOOGLE_API_KEY"] = api_key
    llm = ChatGoogle("gemini-2.5-flash")

    browser_kwargs: Dict[str, Any] = {"headless": headless}
    if allowed_domains:
        browser_kwargs["allowed_domains"] = allowed_domains

    browser = Browser("chromium", **browser_kwargs)
    agent = Agent(
        task=task,
        llm=llm,
        browser=browser,
    )
    result = await agent.run(max_steps=max_steps, timeout=timeout)
    return result.final_result()


def run_browser_use_task(
    task: str,
    allowed_domains: Optional[List[str]] = None,
    max_steps: int = 20,
    timeout: int = 180,
    headless: bool = True,
) -> Optional[str]:
    """
    Synchronous wrapper to run a browser-use Agent task with local Browser('chromium').
    Returns the agent's final_result string, or None if unavailable/failed.
    """
    try:
        return asyncio.run(
            _run_browser_use_task_async(
                task=task,
                allowed_domains=allowed_domains,
                max_steps=max_steps,
                timeout=timeout,
                headless=headless,
            )
        )
    except Exception as e:
        logger.warning(f"browser-use task failed: {e}")
        return None
