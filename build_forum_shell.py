"""Synchronize the self-contained Pages shell with its overlay sources."""

from base64 import b64encode
from hashlib import sha256
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
BEGIN = "// BEGIN GENERATED FORUM OVERLAYS"
END = "// END GENERATED FORUM OVERLAYS"
SOURCES = ("manual-events.js", "verified-schedule.js", "verified-future-schedule.js")


def rebuild() -> None:
    page = ROOT / "index.html"
    html = page.read_bytes().decode("utf-8")
    sources = [(ROOT / name).read_bytes().decode("utf-8").rstrip() for name in SOURCES]
    if any(re.search(r"</script", source, re.IGNORECASE) for source in sources):
        raise ValueError("Inline source must not contain a closing script tag")
    block = "\n".join((BEGIN, "function installForumOverlays(){", *sources, "}", END))
    html, count = re.subn(re.escape(BEGIN) + r".*?" + re.escape(END),
                          lambda _: block, html, flags=re.S)
    if count != 1:
        raise ValueError("Expected exactly one generated overlay block")
    script, = re.findall(r"<script>(.*?)</script>", html, re.S)
    digest = b64encode(sha256(script.encode("utf-8")).digest()).decode("ascii")
    html, count = re.subn(r"(script-src 'self' 'sha256-)[^']+", lambda m: m[1] + digest, html)
    if count != 1:
        raise ValueError("Expected exactly one inline script hash")
    page.write_bytes(html.encode("utf-8"))


if __name__ == "__main__":
    rebuild()
