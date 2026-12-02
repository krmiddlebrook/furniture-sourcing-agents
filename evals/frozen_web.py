"""In-memory search index and HTTP fixtures. The production scout/reader still run."""

import io
import json
import re
from contextlib import ExitStack, contextmanager
from email.message import Message
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlsplit

from sourcing import discovery

STOP = set("china furniture custom oem manufacturer factory production".split())


class FrozenWeb:
    def __init__(self, documents):
        self.docs = {d["url"]: d for d in documents}
        self.queries, self.reads = [], []

    def search(self, req, **kwargs):
        url = urlsplit(req.full_url)
        if url.hostname != "api.search.brave.com":
            raise ValueError("Unexpected search provider in frozen eval")
        query = parse_qs(url.query)["q"][0]
        self.queries.append(query)
        site = re.search(r"(?:^|\s)site:([\w.-]+)", query)
        query = re.sub(r"(?:^|\s)site:[\w.-]+", "", query)
        words = set(re.findall(r"\w+", query.lower())) - STOP
        hits = []
        for doc in self.docs.values():
            if site and discovery.domain(doc["url"]) != site[1]:
                continue
            terms = set(re.findall(r"\w+", doc["title"].lower()))
            score = len(words & terms)
            if score:
                hits.append((score, doc["url"]))
        hits.sort(key=lambda pair: -pair[0])
        return io.BytesIO(
            json.dumps({"web": {"results": [{"url": u} for _, u in hits]}}).encode()
        )

    def connection(self, host, **kwargs):
        conn = MagicMock()

        def request(method, path, **kwargs):
            url = "https://" + host + path
            self.reads.append(url)
            body = io.BytesIO(self.docs[url]["html"].encode())
            body.status = 200
            body.headers = Message()
            body.headers["Content-Type"] = "text/html; charset=utf-8"
            body.getheader = body.headers.get
            conn.getresponse.return_value = body

        conn.request.side_effect = request
        return conn

    @contextmanager
    def installed(self):
        # Substitute only discovery's own transport references. Local Ollama keeps its real socket.
        with ExitStack() as stack:
            stack.enter_context(
                patch.dict(
                    discovery.os.environ,
                    {"BRAVE_SEARCH_API_KEY": "offline-placeholder"},
                )
            )
            stack.enter_context(patch.object(discovery, "urlopen", self.search))
            stack.enter_context(
                patch.object(
                    discovery,
                    "http",
                    SimpleNamespace(
                        client=SimpleNamespace(HTTPSConnection=self.connection)
                    ),
                )
            )
            sock = MagicMock()
            sock.getaddrinfo.return_value = [(None, None, None, None, ("8.8.8.8", 443))]
            stack.enter_context(patch.object(discovery, "socket", sock))
            stack.enter_context(patch.object(discovery, "ssl", MagicMock()))
            yield


@contextmanager
def offline_boundary(local_inference=False):
    """Fail the eval even if the workflow catches an attempted external lookup."""
    import sys

    active = True
    violations = []

    def audit(event, args):
        if not active:
            return
        if event == "socket.connect":
            address = args[1]
            allowed = local_inference and address in (
                ("127.0.0.1", 11434),
                ("::1", 11434, 0, 0),
            )
        elif event == "socket.getaddrinfo":
            allowed = (
                local_inference and args[0] in ("127.0.0.1", "::1") and args[1] == 11434
            )
        elif event in (
            "socket.gethostbyname",
            "socket.gethostbyaddr",
            "socket.sendto",
            "subprocess.Popen",
            "os.system",
            "os.posix_spawn",
            "os.exec",
            "http.client.connect",
        ):
            allowed = (
                event == "http.client.connect"
                and local_inference
                and args[1:3] == ("127.0.0.1", 11434)
            )
        else:
            return
        if not allowed:
            violations.append(event)
            raise PermissionError("External I/O disabled in frozen eval: " + event)

    sys.addaudithook(audit)
    try:
        yield violations
    finally:
        active = False
