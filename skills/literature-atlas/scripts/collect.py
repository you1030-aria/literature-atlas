"""Collect bibliographic candidates and create editable, ID-keyed review batches."""
import argparse
import json
import os
import re
import sys
import time
from collections import defaultdict
from datetime import date, datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from common import doi_url, normal_doi, normalized, plain, read_json, safe_url, snapshot, work_id, write_json

REVIEW_FIELDS = ("group", "stream", "tier", "design", "setting", "finding", "basis", "locator", "verified_by")


def fetch(url, params, provider):
    headers = {"Accept": "application/json", "User-Agent": "LiteratureAtlas/1.0"}
    if provider == "crossref" and os.getenv("CROSSREF_MAILTO"):
        params = dict(params, mailto=os.environ["CROSSREF_MAILTO"])
    url = url + ("?" + urlencode(params) if params else "")
    request = Request(url, headers=headers)
    if provider == "openalex" and os.getenv("OPENALEX_API_KEY"):
        request.add_unredirected_header("Authorization", "Bearer " + os.environ["OPENALEX_API_KEY"])
    for attempt in range(3):
        try:
            with urlopen(request, timeout=30) as response:
                return json.load(response)
        except (json.JSONDecodeError, UnicodeError):
            raise RuntimeError(f"{provider} returned unreadable metadata") from None
        except HTTPError as exc:
            delay = exc.headers.get("Retry-After", "")
            wait = int(delay) if delay.isdigit() else 2 ** attempt
            if attempt == 2 or exc.code not in (429, 500, 502, 503, 504) or wait > 12:
                raise RuntimeError(f"{provider} HTTP {exc.code}") from None
            time.sleep(max(1, wait))
        except (URLError, TimeoutError, OSError) as exc:
            if attempt == 2:
                raise RuntimeError(f"{provider} network error ({type(exc).__name__})") from None
            time.sleep(2 ** attempt)


def crossref(raw):
    authors, families = [], []
    for author in raw.get("author") or []:
        name = plain(author.get("name") or " ".join(filter(None, (author.get("given"), author.get("family")))))
        if name:
            authors.append(name)
            families.append(plain(author.get("family") or name))
    year = None
    for key in ("published-print", "published", "published-online", "issued"):
        parts = (raw.get(key) or {}).get("date-parts") or []
        if parts and parts[0] and parts[0][0]:
            year = parts[0][0]
            break
    title = plain(next(iter(raw.get("title") or []), ""))
    subtitle = plain(next(iter(raw.get("subtitle") or []), ""))
    if subtitle and normalized(subtitle) not in normalized(title):
        title = title.rstrip(":") + ": " + subtitle
    return dict(title=title, authors=authors, families=families, first_family=families[0] if families else "",
                year=year, doi=raw.get("DOI"), url=raw.get("URL"), venue=plain(next(iter(raw.get("container-title") or []), "")),
                kind=raw.get("type") or "", abstract=plain(raw.get("abstract")), verified_by="Crossref metadata")


def openalex(raw):
    location = raw.get("primary_location") or {}
    oa = raw.get("best_oa_location") or {}
    words = [(position, word) for word, positions in (raw.get("abstract_inverted_index") or {}).items()
             for position in positions]
    authors = [a["author"]["display_name"] for a in raw.get("authorships") or []
               if (a.get("author") or {}).get("display_name")]
    return dict(title=plain(raw.get("display_name")), authors=authors, year=raw.get("publication_year"),
                doi=raw.get("doi"), url=location.get("landing_page_url"), venue=plain((location.get("source") or {}).get("display_name")),
                kind=raw.get("type") or "", abstract=" ".join(w for _, w in sorted(words)), source_id=raw.get("id"),
                open_url=oa.get("pdf_url") or oa.get("landing_page_url"), verified_by="OpenAlex metadata")


def date_filters(task, provider):
    keys = ("from-pub-date", "until-pub-date") if provider == "crossref" else ("from_publication_date", "to_publication_date")
    filters = []
    for field, key in zip(("from", "until"), keys):
        if task.get(field):
            filters.append(key + ":" + date.fromisoformat(task[field]).isoformat())
    return ",".join(filters)


def retrieve(task, audit, accept):
    provider = task["source"]
    query = task.get("query", "").strip()
    if provider not in ("crossref", "openalex"):
        raise ValueError("source must be crossref or openalex")
    if task.get("doi"):
        doi = normal_doi(task["doi"])
        if provider != "crossref" or not doi:
            raise ValueError("exact doi uses Crossref and requires a valid DOI")
        envelope = fetch("https://api.crossref.org/works/" + quote(doi, safe=""), {}, provider)
        data = envelope.get("message") if isinstance(envelope,dict) else None
        if not isinstance(data,dict):
            raise RuntimeError("Crossref returned no bibliographic record")
        if normal_doi(data.get("DOI")) != doi:
            raise RuntimeError("Crossref returned a different DOI")
        accept(crossref(data))
        audit.update(status="complete", pages_read=1, provider_total=1)
        return
    issn = task.get("issn", "")
    if not query and not issn:
        raise ValueError("specify a topic query or a journal ISSN")
    if issn and (provider != "crossref" or not re.fullmatch(r"\d{4}-\d{3}[\dXx]", issn)):
        raise ValueError("journal sweeps require Crossref and an ISSN")
    limit, per = int(task.get("pages", 2)), int(task.get("per_page", 50))
    if limit < 1 or not 1 <= per <= (100 if provider == "openalex" else 1000):
        raise ValueError("invalid page budget or page size")
    filters = date_filters(task, provider)
    cursor = "*"
    seen_pages = set()
    for number in range(1, limit + 1):
        params = {"cursor": cursor}
        if filters:
            params["filter"] = filters
        if provider == "crossref":
            url = "https://api.crossref.org/" + (f"journals/{issn}/works" if issn else "works")
            if query:
                params["query.bibliographic"] = query
            envelope = fetch(url, dict(params, rows=per), provider)
            payload = envelope.get("message") if isinstance(envelope,dict) else None
            if not isinstance(payload,dict) or not isinstance(payload.get("items"),list):
                raise RuntimeError("Crossref returned no item list")
            rows, total, cursor = payload["items"], payload.get("total-results"), payload.get("next-cursor")
            convert = crossref
        else:
            params.update({"search.title_and_abstract": query, "per_page": per})
            payload = fetch("https://api.openalex.org/works", params, provider)
            if not isinstance(payload,dict) or not isinstance(payload.get("meta"),dict) or not isinstance(payload.get("results"),list):
                raise RuntimeError("OpenAlex returned no results list")
            rows, total, cursor = payload["results"], payload["meta"].get("count"), payload["meta"].get("next_cursor")
            convert = openalex
        signature = tuple(str(r.get("DOI") or r.get("id") or r.get("title")) for r in rows)
        if rows and signature in seen_pages:
            audit.update(status="partial", note="provider repeated a page")
            return
        seen_pages.add(signature)
        for raw in rows:
            accept(convert(raw))
        audit.update(pages_read=number, provider_total=total)
        if not cursor or len(rows) < per or (isinstance(total, int) and audit["retrieved"] >= total):
            audit["status"] = "complete"
            return
        if number < limit and provider == "openalex" and not os.getenv("OPENALEX_API_KEY"):
            audit.update(status="partial", note="first public cursor page retained; further cursor pages need an OpenAlex key")
            return
    audit["status"] = "capped"


def record(raw):
    authors = raw.get("authors") or []
    if not isinstance(authors, list) or not all(isinstance(a, str) for a in authors):
        raise ValueError("authors must be a list of names")
    families = raw.get("families") or []
    if not isinstance(families, list) or not all(isinstance(s, str) for s in families):
        raise ValueError("families must be a list of names")
    title = plain(raw.get("title"))
    if not title:
        return None
    doi = normal_doi(raw.get("doi") or raw.get("url"))
    year = raw.get("year")
    year = int(year) if str(year or "").isdigit() and len(str(year)) == 4 else None
    result = {k: plain(raw.get(k)) for k in ("first_family", "venue", "kind", "abstract", "verified_by")}
    result.update(title=title, authors=[plain(a) for a in authors], families=[plain(s) for s in families], year=year, doi=doi,
                  url=doi_url(doi) or safe_url(raw.get("url")), open_url=safe_url(raw.get("open_url")),
                  queries=[], upstream_queries=[], prior_coding={}, versions=[])
    if doi and safe_url(raw.get("open_url")) == doi_url(doi):
        result["open_url"] = ""
    result["id"] = work_id(result)
    if raw.get("finding"):
        result["prior_coding"] = {k: raw.get(k, "") for k in REVIEW_FIELDS}
    result["versions"] = [dict(v) for v in raw.get("versions", []) if isinstance(v, dict) and v.get("title")]
    return result


def add(pool, raw, audit):
    audit["retrieved"] += 1
    candidate = record(raw)
    if not candidate:
        audit["without_title"] += 1
        return
    wid = candidate["id"]
    prior = pool.get(wid)
    if prior is None:
        pool[wid] = candidate
        prior = candidate
        audit["new_unique"] += 1
    else:
        for field in ("authors", "first_family", "families", "year", "venue", "kind", "url", "open_url", "verified_by", "prior_coding"):
            if not prior.get(field) and candidate.get(field):
                prior[field] = candidate[field]
        if len(candidate["abstract"]) > len(prior["abstract"]):
            prior["abstract"] = candidate["abstract"]
        for alt in candidate["versions"]:
            if alt not in prior["versions"]:
                prior["versions"].append(alt)
        if normalized(prior["title"]) != normalized(candidate["title"]):
            entry = {"source": audit["id"], "title": candidate["title"]}
            if entry not in prior.setdefault("title_variants", []):
                prior["title_variants"].append(entry)
    if audit["id"] not in prior["queries"]:
        prior["queries"].append(audit["id"])
    if audit["source"] == "import":
        for key in ("queries","upstream_queries"):
            ids = raw.get(key, [])
            if isinstance(ids, list):
                for source_id in ids:
                    item = audit["id"] + "/" + str(source_id)
                    if item not in prior["upstream_queries"]:
                        prior["upstream_queries"].append(item)


def prior_searches(entries):
    allowed=("id","source","query","issn","doi","from","until","pages","per_page","label","date","retrieved",
             "new_unique","without_title","pages_read","provider_total","status","note")
    out=[]
    for entry in entries:
        if not isinstance(entry,dict) or not all(k in entry for k in ("id","source","status","retrieved","new_unique")):
            continue
        clean={k:entry[k] for k in allowed if k in entry}
        if entry.get("upstream_searches"):
            clean["upstream_searches"]=prior_searches(entry["upstream_searches"])
        out.append(clean)
    return out


def candidates_to_check(works):
    bins = defaultdict(list)
    for w in works:
        title = normalized(w["title"])
        if len(title) >= 12:
            bins[title[:12]].append((title, w["id"]))
    matches = []
    for group in bins.values():
        for i, (a, first) in enumerate(group):
            for b, second in group[i+1:]:
                if abs(len(a)-len(b)) <= 35 and SequenceMatcher(None, a, b).ratio() >= .90:
                    matches.append([first, second])
    return matches


def run(planfile, destination, batch_size):
    plan = read_json(planfile)
    if not str(plan.get("topic", "")).strip() or batch_size < 1:
        raise ValueError("a topic and a positive batch size are required")
    tasks = plan.get("queries", [])
    imports = plan.get("imports", [])
    ids = [t["id"] for t in [*tasks, *imports]]
    if not ids or len(ids) != len(set(ids)) or not all(isinstance(x, str) and x.strip() for x in ids):
        raise ValueError("supply at least one search or import, each with a unique nonempty id")
    pool, logs = {}, []
    for task in [*tasks, *imports]:
        imported = "file" in task
        fields = ("id", "source", "query", "issn", "doi", "from", "until", "pages", "per_page", "label")
        audit = {k:task[k] for k in fields if k in task}
        audit.update(date=datetime.now(timezone.utc).date().isoformat(), retrieved=0, new_unique=0, without_title=0, pages_read=0)
        if imported:
            audit.update(source="import", label=task.get("label") or Path(task["file"]).name)
            payload = read_json(planfile.parent / task["file"])
            works = payload["works"] if isinstance(payload, dict) else payload
            if isinstance(payload,dict) and payload.get("searches"):
                audit["upstream_searches"]=prior_searches(payload["searches"])
            if not isinstance(works, list):
                raise ValueError("import must be a record list or an atlas-data.json containing works")
            for item in works:
                add(pool, item, audit)
            audit["status"] = "complete"
        else:
            if not task.get("doi"):
                audit.setdefault("pages", 2)
                audit.setdefault("per_page", 50)
            try:
                retrieve(task, audit, lambda raw: add(pool, raw, audit))
            except (RuntimeError, TimeoutError, OSError) as exc:
                audit.update(status="partial" if audit["retrieved"] else "failed", note=str(exc))
        logs.append(audit)
        print(f"{audit['id']}  {audit['status']}  {audit['retrieved']} retrieved", file=sys.stderr)
    works = sorted(pool.values(), key=lambda x: x["id"])
    with snapshot(destination) as stage:
        write_json(stage / "corpus.json", {"topic": plan["topic"], "language": plan.get("language","zh"),
                   "scope": plan.get("scope",""), "searches": logs, "works": works,
                   "possible_versions": candidates_to_check(works)})
        review = stage / "review"
        review.mkdir()
        for begin in range(0, len(works), batch_size):
            with (review / f"batch-{begin//batch_size+1:03}.jsonl").open("w",encoding="utf-8") as out:
                for item in works[begin:begin+batch_size]:
                    row = {k:item[k] for k in ("id","title","year","authors","venue","doi","url","abstract","kind","queries")}
                    row.update(decision="pending", reason="", into="")
                    row.update({k:item["prior_coding"].get(k, "") for k in REVIEW_FIELDS})
                    row["verified_by"] = row.get("verified_by") or item["verified_by"]
                    out.write(json.dumps(row,ensure_ascii=False)+"\n")
        write_json(stage / "narrative.json", {"title":plan["topic"],"scope":plan.get("scope",""),"limits":[],"sections":[]})
    return bool(works)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--batch-size", type=int, default=60)
    args = parser.parse_args()
    try:
        if not run(args.plan, args.out, args.batch_size):
            sys.exit("No candidates; inspect the saved search log before changing the plan.")
    except (ValueError, KeyError, OSError) as exc:
        sys.exit(str(exc))
