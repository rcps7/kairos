import ipaddress
import logging
import socket
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

METADATA_HOSTS = {"169.254.169.254", "metadata.google.internal"}


class SSRFError(ValueError):
    """Raised when a URL targets loopback, private, link-local or metadata space."""


def _blocked(ip) -> bool:
    return (ip.is_loopback or ip.is_private or ip.is_link_local or ip.is_reserved
            or ip.is_multicast or ip.is_unspecified)


def validate_url(url: str, allow_private: bool = None) -> str:
    """Validate an http(s) URL and reject non-public targets unless allowed.

    DNS is resolved before the request. Redirects must be validated again by the
    caller (``WebScraper`` does this for each hop).
    """
    url = str(url or "").strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise SSRFError("URL must be http(s) with a host.")
    if parsed.username or parsed.password:
        raise SSRFError("URLs with credentials are not allowed.")

    if allow_private is None:
        try:
            from kairos import config
            allow_private = bool((config.load_config().get("web", {}) or {}).get(
                "allow_private_targets", False))
        except Exception:
            allow_private = False
    if allow_private:
        return url

    host = parsed.hostname.lower()
    if host in ("localhost", "localhost.localdomain") or host.endswith(".localhost"):
        raise SSRFError("Loopback targets are blocked.")
    if host in METADATA_HOSTS:
        raise SSRFError("Cloud metadata targets are blocked.")

    try:
        literal = ipaddress.ip_address(host)
        addresses = [literal]
    except ValueError:
        try:
            infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80),
                                       type=socket.SOCK_STREAM)
        except OSError as e:
            raise SSRFError(f"Could not resolve host: {e}") from e
        addresses = []
        for info in infos:
            try:
                addresses.append(ipaddress.ip_address(info[4][0].split("%", 1)[0]))
            except ValueError:
                continue
    if not addresses:
        raise SSRFError("Host resolved to no usable address.")
    if any(_blocked(ip) for ip in addresses):
        raise SSRFError("Private, loopback, link-local or metadata targets are blocked.")
    return url

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)

# Rotating, realistic browser headers to pass basic bot filters.
BROWSER_HEADER_VARIANTS = [
    {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": "https://www.google.com/",
        "DNT": "1",
        "Upgrade-Insecure-Requests": "1",
    },
    {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
            "(KHTML, like Gecko) Version/17.4 Safari/605.1.15"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-GB,en;q=0.8",
        "Referer": "https://www.bing.com/",
        "DNT": "1",
        "Upgrade-Insecure-Requests": "1",
    },
    {
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64; rv:125.0) Gecko/20100101 Firefox/125.0"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.5",
        "Referer": "https://duckduckgo.com/",
        "DNT": "1",
        "Upgrade-Insecure-Requests": "1",
    },
]


class WebSearcher:
    """Search the web using DuckDuckGo via the ddgs library (no API key)."""

    def __init__(self):
        self._ddgs = None

    def _get_ddgs(self):
        if self._ddgs is None:
            from ddgs import DDGS
            self._ddgs = DDGS()
        return self._ddgs

    def search(self, query: str, max_results: int = 10) -> list:
        ddgs = self._get_ddgs()
        raw = ddgs.text(query, max_results=max_results)
        results = []
        for item in raw:
            title = item.get("title") or ""
            href = item.get("href") or item.get("url") or ""
            desc = item.get("body") or item.get("description") or ""
            if not title and not href:
                continue
            results.append({"title": title, "url": href, "description": desc})
            if len(results) >= max_results:
                break
        return results

    def close(self):
        self._ddgs = None


class WebScraper:
    """Fetch a page and extract clean text, with bot-filter mitigation."""

    def __init__(self, max_redirects: int = 5):
        self.client = httpx.Client(timeout=30.0, follow_redirects=False)
        self.max_redirects = max(1, int(max_redirects))

    def _allow_private(self) -> bool:
        try:
            from kairos import config
            return bool((config.load_config().get("web", {}) or {}).get(
                "allow_private_targets", False))
        except Exception:
            return False

    def fetch(self, url: str) -> dict:
        """GET a page, revalidating every redirect and retrying 403s."""
        last_status = None
        allow_private = self._allow_private()
        for headers in BROWSER_HEADER_VARIANTS:
            current = url
            for _ in range(self.max_redirects + 1):
                validate_url(current, allow_private=allow_private)
                resp = self.client.get(current, headers=headers)
                last_status = resp.status_code
                if resp.status_code == 403:
                    # Bot filter: try the next header variant before giving up.
                    break
                if resp.status_code in (301, 302, 303, 307, 308):
                    location = resp.headers.get("location")
                    if not location:
                        raise RuntimeError("Redirect without a Location header.")
                    current = urljoin(current, location)
                    continue
                resp.raise_for_status()
                resp.encoding = resp.encoding or "utf-8"
                ctype = (resp.headers.get("content-type") or "").lower()
                if "json" in ctype or ctype.startswith("text/plain"):
                    # API/JSON responses: keep the payload intact instead of
                    # running it through the HTML text extractor.
                    return {"title": current, "text": resp.text,
                            "html": resp.text, "url": current}
                soup = BeautifulSoup(resp.text, "html.parser")
                for tag in soup(["script", "style", "noscript", "iframe",
                                 "header", "footer", "nav"]):
                    tag.decompose()
                title = soup.title.get_text(strip=True) if soup.title else current
                text = soup.get_text(separator="\n", strip=True)
                return {"title": title, "text": text, "html": resp.text, "url": current}
            else:
                raise RuntimeError("Too many redirects.")
            if last_status == 403:
                continue

        raise RuntimeError(
            f"Site returned {last_status} Forbidden (blocked). "
            "Try another URL or enable Playwright rendering."
        )

    def close(self):
        self.client.close()


def summarize_with_llm(llm, text: str, max_chars: int = 6000, system_prompt: str = None) -> str:
    """Summarize text into clean, easy-to-learn bullet points using the LLM."""
    excerpt = text[:max_chars]
    prompt = (
        "Summarize the following content into clean, easy-to-learn bullet points. "
        "Use short, clear bullets (one key idea per bullet).\n\n"
        f"CONTENT:\n{excerpt}"
    )
    if system_prompt:
        return llm.generate(prompt, system_prompt=system_prompt)
    return llm.generate(prompt)
