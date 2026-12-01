"""File, URL and identity conventions shared by collection and publication."""
import contextlib
import errno
import hashlib
import html
import json
import os
import re
import shutil
import tempfile
import unicodedata
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write_json(path, data):
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def plain(value):
    return " ".join(html.unescape(re.sub(r"<[^<>]+>", " ", str(value or ""))).split())


def normalized(text):
    text = unicodedata.normalize("NFKD", text).casefold()
    return "".join(ch for ch in text if ch.isalnum())


def safe_url(value):
    url = str(value or "").strip()
    if not url or re.search(r"[\s\\\x00-\x1f]", url):
        return ""
    try:
        parsed = urlsplit(url)
        valid = parsed.scheme in {"https", "http"} and parsed.hostname and not (parsed.username or parsed.password)
        parsed.port
    except ValueError:
        return ""
    return url if valid else ""


def normal_doi(value):
    doi = str(value or "").strip()
    if re.match(r"https?://(?:dx\.)?doi\.org/", doi, re.I):
        doi = unquote(urlsplit(doi).path.lstrip("/"))
    doi = re.sub(r"^doi:\s*", "", doi, flags=re.I).strip().lower()
    return doi if re.fullmatch(r"10\.\d{4,9}/[^\s\x00-\x1f<>]+", doi) else ""


def doi_url(doi):
    return "https://doi.org/" + quote(doi, safe="/:;()._-") if doi else ""


def work_id(record):
    if record.get("doi"):
        key = "doi:" + record["doi"]
    elif record.get("url"):
        key = "url:" + record["url"]
    else:
        key = "title:" + normalized(record["title"]) + "|" + str(record.get("year") or "") + "|" + normalized(" ".join(record.get("authors", [])[:1]))
    return "W" + hashlib.sha256(key.encode()).hexdigest()[:12]


@contextlib.contextmanager
def snapshot(target):
    """Publish a complete directory. Preserve previous editions and partial failures."""
    target = Path(target).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(dir=target.parent, prefix=".atlas-stage-"))
    try:
        yield staging
        index = 1
        while True:
            dest = target if index == 1 else target.with_name(f"{target.name}-{index}")
            if not dest.exists():
                try:
                    os.rename(staging, dest)
                    break
                except OSError as exc:
                    if exc.errno not in (errno.EEXIST, errno.ENOTEMPTY):
                        raise
            index += 1
        print(dest)
    finally:
        if staging.exists():
            shutil.rmtree(staging)
