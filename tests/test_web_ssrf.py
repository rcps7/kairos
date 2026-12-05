"""SSRF policy for web scraping and browser navigation."""

import httpx
import pytest

from kairos import browser
from kairos.web import SSRFError, WebScraper, validate_url

PUBLIC_IP = "93.184.216.34"  # no DNS needed; example.com's documented address


def test_validate_url_blocks_private_targets():
    for url in ("http://127.0.0.1/", "http://localhost:8765/",
                "http://169.254.169.254/latest/meta-data/",
                "http://10.0.0.1/", "http://192.168.1.1/",
                "http://[::1]/", "file:///etc/passwd"):
        with pytest.raises((SSRFError, ValueError)):
            validate_url(url, allow_private=False)
    assert validate_url(f"https://{PUBLIC_IP}/", allow_private=False)
    # Explicit opt-in still permits a local target for development.
    assert validate_url("http://127.0.0.1:8765/health", allow_private=True)


def test_scraper_revalidates_redirects_before_following():
    seen = []

    def handler(request):
        seen.append(str(request.url))
        if str(request.url).startswith(f"https://{PUBLIC_IP}"):
            return httpx.Response(302, headers={"location": "http://127.0.0.1/secret"})
        return httpx.Response(200, text="<html><body>secret</body></html>")

    scraper = WebScraper()
    scraper.client = httpx.Client(transport=httpx.MockTransport(handler),
                                  follow_redirects=False)
    scraper._allow_private = lambda: False
    try:
        with pytest.raises(SSRFError):
            scraper.fetch(f"https://{PUBLIC_IP}/start")
        assert seen == [f"https://{PUBLIC_IP}/start"]
    finally:
        scraper.close()


def test_scraper_blocks_private_url_directly():
    scraper = WebScraper()
    scraper._allow_private = lambda: False
    try:
        with pytest.raises(SSRFError):
            scraper.fetch("http://127.0.0.1:8765/health")
    finally:
        scraper.close()


def test_browser_navigation_uses_same_policy():
    with pytest.raises(SSRFError):
        browser._validate_navigation("http://127.0.0.1:8765/health")
    assert browser._validate_navigation("about:blank") == "about:blank"
