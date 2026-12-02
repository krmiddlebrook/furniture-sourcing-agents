"""Read public supplier pages for optional web discovery. One GET per reader call."""

import http.client
import ipaddress
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

DEFAULT_CATALOG = (
    Path(__file__).resolve().parent.parent / "examples" / "supplier-evidence.json"
)


def catalog(path):
    docs = json.loads(Path(path).read_text())
    if not isinstance(docs, list) or len(docs) > 50:
        raise ValueError("Use a catalog containing up to 50 supplier records.")
    seen = set()
    for doc in docs:
        if not isinstance(doc, dict) or not re.fullmatch(
            r"[a-z0-9][a-z0-9.-]{0,99}", doc.get("id", "")
        ):
            raise ValueError("Invalid supplier id in evidence catalog.")
        if doc["id"] in seen or not doc.get("name") or not doc.get("sources"):
            raise ValueError("Each supplier needs a unique id, name and sources.")
        seen.add(doc["id"])
        for source in [*doc["sources"], *doc.get("research_sources", [])]:
            if not source.get("text") or not domain(source["url"]):
                raise ValueError("Every excerpt needs text and a public HTTPS source.")
    return docs


def search(product):
    query = (
        f"China {product[:160]} furniture custom OEM manufacturer factory production"
    )
    return search_query(query)


def search_query(query):
    key = os.environ.get("BRAVE_SEARCH_API_KEY")
    if not key:
        if not shutil.which("bdata"):
            raise ValueError(
                "--web needs BRAVE_SEARCH_API_KEY or a configured Bright Data bdata CLI."
            )
        zone = os.environ.get("SOURCING_BDATA_ZONE")
        args = ["bdata", "search", query, "--json"]
        if zone:
            args.extend(["--zone", zone])
        try:
            output = subprocess.run(
                args, capture_output=True, text=True, timeout=120, check=False
            )
        except subprocess.TimeoutExpired as exc:
            raise ValueError("Bright Data search timed out.") from exc
        if output.returncode:
            raise ValueError(
                "Bright Data search failed. Check your bdata search configuration."
            )
        payload = json.loads(output.stdout)
        if not isinstance(payload, dict) or not isinstance(
            payload.get("organic"), list
        ):
            raise ValueError("Bright Data did not return organic search results.")
        return [{"url": hit["link"]} for hit in payload["organic"] if hit.get("link")]
    url = "https://api.search.brave.com/res/v1/web/search?" + urlencode(
        {"q": query, "count": 12}
    )
    req = Request(
        url, headers={"Accept": "application/json", "X-Subscription-Token": key}
    )
    with urlopen(req, timeout=25) as response:
        return json.load(response).get("web", {}).get("results", [])


class PageText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.skip = 0
        self.pieces = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript"):
            self.skip += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript") and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip and data.strip():
            self.pieces.append(" ".join(data.split()))


def page(url):
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.port not in (443, None)
    ):
        raise ValueError("Expected a public HTTPS website.")
    host = parsed.hostname
    addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    if not addresses or any(
        not ipaddress.ip_address(info[4][0]).is_global for info in addresses
    ):
        raise ValueError("Expected a public internet address.")
    # Pin this connection to the validated address, retaining TLS hostname verification.
    connection = http.client.HTTPSConnection(host, timeout=12)
    try:
        with socket.create_connection((addresses[0][4][0], 443), timeout=12) as sock:
            connection.sock = ssl.create_default_context().wrap_socket(
                sock, server_hostname=host
            )
            path = parsed.path or "/"
            if parsed.query:
                path += "?" + parsed.query
            connection.request(
                "GET",
                path,
                headers={
                    "User-Agent": "FurnitureSourcingResearch/1.0",
                    "Accept": "text/html",
                },
            )
            response = connection.getresponse()
            if response.status != 200 or "html" not in response.getheader(
                "Content-Type", ""
            ):
                raise ValueError(f"Page unavailable (HTTP {response.status})")
            parser = PageText()
            parser.feed(
                response.read(500_000).decode(
                    response.headers.get_content_charset() or "utf-8", "replace"
                )
            )
    finally:
        connection.close()
    important = [
        p
        for p in parser.pieces
        if re.search(
            r"manufactur|factory|trading|resell|production|OEM|custom|China|furniture|table|chair|sofa|cabinet|shipped|delivered|completed|lacquer|workshop|交付|工厂",
            p,
            re.I,
        )
    ]
    content = "\n".join(dict.fromkeys(parser.pieces[:8] + important))[:6500]
    if not content.strip():
        raise ValueError("Empty page")
    return {"url": url, "text": content, "observed": date.today().isoformat()}


def domain(url):
    p = urlsplit(url)
    if (
        p.scheme != "https"
        or not p.hostname
        or not re.fullmatch(r"[a-z0-9.-]+", p.hostname)
    ):
        raise ValueError("Provide a public HTTPS supplier page.")
    return p.hostname.removeprefix("www.")


def candidate_urls(results, known):
    blocked = {
        "made-in-china.com",
        "alibaba.com",
        "globalsources.com",
        "linkedin.com",
        "facebook.com",
        "youtube.com",
        "amazon.com",
        "aliexpress.com",
        "pinterest.com",
    }
    seen = {
        urlsplit(s["url"]).hostname.removeprefix("www.")
        for d in known
        for s in d["sources"]
    }
    for r in results:
        url = r.get("url", "")
        p = urlsplit(url)
        if p.scheme != "https" or not p.hostname:
            continue
        host = p.hostname.removeprefix("www.")
        if host in seen or any(host == b or host.endswith("." + b) for b in blocked):
            continue
        seen.add(host)
        yield host, url
