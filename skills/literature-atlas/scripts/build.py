"""Validate curation, then publish a searchable offline atlas and reference exports."""
import argparse
import csv
import json
import re
import sys
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from urllib.parse import quote

from common import doi_url, normal_doi, read_json, safe_url, snapshot, write_json

TIER = ("key", "core", "context")
BASIS = ("full_text", "abstract", "metadata")
DECISIONS = ("include", "exclude", "merge", "pending", "unresolved")
CODE = ("group", "stream", "tier", "design", "setting", "finding", "basis", "locator", "verified_by")
CITE = re.compile(r"\[\[([^\[\]]+)\]\]")
ASSETS = Path(__file__).resolve().parent.parent / "assets"


def rows_from(directory):
    rows = {}
    for path in sorted(directory.glob("batch-*.jsonl")):
        for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
            if not line.strip():
                continue
            row = json.loads(line)
            ident = row["id"]
            if ident in rows:
                raise ValueError(f"{path.name}:{number} has a duplicate review for {ident}")
            rows[ident] = row
    return rows


def checked_values(value, name):
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        raise ValueError(f"{name} must be an array of nonempty strings")
    return value


def curate(folder):
    pool = read_json(folder / "corpus.json")
    story = read_json(folder / "narrative.json")
    reviews = rows_from(folder / "review")
    originals = {w["id"]:w for w in pool["works"]}
    if any(not isinstance(wid, str) or not re.fullmatch(r"W[0-9a-f]{12}", wid) for wid in originals):
        raise ValueError("Unexpected record ID; use the stable IDs from collect.py")
    if len(originals) != len(pool["works"]) or set(originals) != set(reviews):
        raise ValueError("Review IDs must match the candidate pool once each. Check missing or extra batch rows.")
    works, trail = {}, []
    for wid, row in reviews.items():
        w = originals[wid]
        state = row["decision"]
        if state not in DECISIONS:
            raise ValueError(f"{wid}: unknown decision {state}")
        if state in ("merge","exclude","unresolved") and not row.get("reason","").strip():
            raise ValueError(f"{wid}: record the reason for {state}")
        trail.append(dict(id=wid, title=w["title"], doi=w.get("doi",""), decision=state,
                          reason=row.get("reason",""), into=row.get("into",""), queries=" | ".join(w["queries"])))
        if state != "include":
            continue
        coded = {k:str(row.get(k,"")).strip() for k in CODE}
        if any(not coded[k] for k in CODE if k != "locator"):
            raise ValueError(f"{wid}: included work has incomplete coding or source verification")
        if coded["tier"] not in TIER or coded["basis"] not in BASIS:
            raise ValueError(f"{wid}: invalid tier or evidence basis")
        if (coded["basis"] == "full_text" or (coded["basis"]=="abstract" and not w.get("abstract"))) and not coded["locator"]:
            raise ValueError(f"{wid}: give a page, section or source locator for the evidence read")
        doi = normal_doi(w.get("doi"))
        source = doi_url(doi) or safe_url(w.get("url"))
        if not source:
            raise ValueError(f"{wid}: verify a DOI or primary-source URL, or mark unresolved")
        base = {k:deepcopy(w[k]) for k in ("id","title","authors","first_family","families","year","venue","kind","queries","upstream_queries","versions") if k in w}
        base.update(coded, doi=doi, url=source, open_url=safe_url(w.get("open_url")))
        if base["open_url"] == source:
            base["open_url"] = ""
        works[wid] = base
    for row in trail:
        if row["decision"] == "merge":
            target = works.get(row["into"])
            if target is None:
                raise ValueError(f"{row['id']}: merge must point to the retained edition's included ID")
            old = originals[row["id"]]
            alternate = {k:old.get(k,"") for k in ("id","title","year","doi","url","queries")}
            if alternate not in target["versions"]:
                target["versions"].append(alternate)
            target["queries"] = list(dict.fromkeys(target["queries"] + old["queries"]))
            target["upstream_queries"] = list(dict.fromkeys(target.get("upstream_queries",[]) + old.get("upstream_queries",[])))
    if not works:
        raise ValueError("No included works with evidence and an original-source link")
    if not str(story.get("title","")).strip() or not str(story.get("scope","")).strip():
        raise ValueError("Set a title and a scope in narrative.json")
    sections = story.get("sections")
    if not isinstance(sections,list) or not sections:
        raise ValueError("Write at least one evidence section in narrative.json")
    for section in sections:
        paragraphs = checked_values(section["paragraphs"], "paragraphs")
        tokens = CITE.findall("\n".join(paragraphs))
        if not section.get("heading","").strip() or not tokens:
            raise ValueError("Each evidence section needs a heading and a citation to an included ID")
        for token in tokens:
            if token not in works:
                raise ValueError(f"Narrative citation [[{token}]] does not match an included work")
        if any("[[" in CITE.sub("", p) or "]]" in CITE.sub("",p) for p in paragraphs):
            raise ValueError("Unbalanced narrative citation brackets")
    ordered = sorted(works.values(), key=lambda w:(TIER.index(w["tier"]), -(w["year"] or 0), w["title"].casefold()))
    return dict(format_version=1, title=story["title"], language=pool.get("language","zh"), scope=story["scope"],
                generated=datetime.now(timezone.utc).date().isoformat(), limits=checked_values(story.get("limits",[]),"limits"),
                sections=sections, searches=pool["searches"], decisions=dict(Counter(r["decision"] for r in trail)),
                works=ordered), trail


def csv_file(path, rows, fields):
    def safe_cell(value):
        s = str(value if value is not None else "")
        return "'" + s if s.lstrip().startswith(("=","+","-","@")) or s.startswith(("\t","\r")) else s
    with path.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.writer(file)
        writer.writerow(fields)
        for row in rows:
            writer.writerow([safe_cell(row.get(k)) for k in fields])


def bib_text(value):
    table = {"\\":r"\textbackslash{}", "{":r"\{", "}":r"\}", "%":r"\%", "&":r"\&", "#":r"\#",
             "_":r"\_", "$":r"\$", "~":r"\textasciitilde{}", "^":r"\textasciicircum{}"}
    return "".join(table.get(c,c) for c in " ".join(str(value).split()))


def citations_exports(stage, works):
    ris, bib, flat = [], [], []
    for w in works:
        kind = w["kind"].casefold()
        types = {"journal-article":("JOUR","article"),"article":("JOUR","article"),
                 "book":("BOOK","book"),"book-chapter":("CHAP","incollection"),"report":("RPRT","techreport"),
                 "proceedings-article":("CONF","inproceedings"),"dissertation":("THES","phdthesis")}
        rt, bt = types.get(kind, ("GEN","misc"))
        keywords = [w["group"],w["stream"],w["tier"],w["design"],w["basis"]]
        ris.append(f"TY  - {rt}")
        pairs = [("ID",w["id"]),("TI",w["title"]),*[("AU",a) for a in w["authors"]],("PY",w["year"]),
                 ("T2",w["venue"]),("DO",w["doi"]),("UR",w["url"]),*[("KW",k) for k in keywords],("N1",w["finding"])]
        ris += [f"{k}  - {' '.join(str(v).split())}" for k,v in pairs if v]
        ris.extend(["ER  - ",""])
        venue_key = {"article":"journal","book":"publisher","techreport":"institution","phdthesis":"school"}.get(bt,"booktitle")
        fields = [("author"," and ".join(w["authors"])),("title",w["title"]),("year",w["year"]),(venue_key,w["venue"]),
                  ("doi",w["doi"]),("url",w["url"]),("keywords",", ".join(keywords)),("note",w["finding"])]
        bib.append("@"+bt+"{"+w["id"]+",\n"+",\n".join("  "+k+" = {"+bib_text(v)+"}" for k,v in fields if v)+"\n}")
        flat.append(dict(w, authors=" | ".join(w["authors"]), queries=" | ".join(w["queries"]),
                         upstream_queries=" | ".join(w.get("upstream_queries",[]))))
    (stage/"library.ris").write_text("\n".join(ris)+"\n",encoding="utf-8")
    (stage/"library.bib").write_text("\n\n".join(bib)+"\n",encoding="utf-8")
    csv_file(stage/"works.csv",flat,["id","title","authors","year","venue","kind","doi","url","open_url",*CODE,"queries","upstream_queries"])


def byline_family(name):
    if "," in name:
        return name.split(",",1)[0].strip()
    if not name.isascii() and re.search(r"[\u3400-\u9fff\u3040-\u30ff\uac00-\ud7af]",name):
        return name
    if re.search(r"\b(group|team|association|university|institute|organization|organisation|consortium|council|committee|agency|ministry|bank|collaboration|centers?|centres?)\b",name,re.I):
        return name
    parts = name.split()
    if len(parts)>1 and parts[-1].rstrip(".").lower() in ("jr","sr","ii","iii","iv"):
        parts.pop()
    start = len(parts)-1
    while start>0 and parts[start-1].lower() in {"de","del","der","van","von","den","da","dos","la","le","di"}:
        start-=1
    return " ".join(parts[start:]) or name


def author_labels(works, zh):
    col = defaultdict(list)
    labels = {}
    for w in works:
        authors = w.get("authors") or []
        families = w.get("families") or []
        names = [families[i] if i<len(families) and families[i] else byline_family(a) for i,a in enumerate(authors)]
        first = w.get("first_family") or (names[0] if names else w["title"][:28])
        short = first
        if len(names)==2:
            short += (" 与 " if zh else " & ") + names[1]
        elif len(names)>2:
            short += " 等" if zh else " et al."
        col[(short,str(w["year"] or ("年代未详" if zh else "n.d.")))].append(w)
    for (short, year), rows in col.items():
        for n,w in enumerate(sorted(rows,key=lambda x:x["title"].casefold())):
            suffix = ""
            if len(rows)>1:
                counter=n+1
                while counter:
                    counter, ix=divmod(counter-1,26)
                    suffix=chr(97+ix)+suffix
            labels[w["id"]] = f"{short}, {year}{suffix}"
    return labels


def render(data):
    works = data["works"]
    zh = data["language"].lower().startswith("zh")
    def tr(c,e):
        return c if zh else e
    def h(s):
        return escape(str(s if s is not None else ""),quote=True)
    text = dict(source=tr("论文原文","Original source"),open=tr("开放全文","Open full text"),
                reset=tr("清除筛选","Reset filters"),search=tr("检索题名、作者、DOI 或研究发现","Search titles, authors, DOI or findings"),
                group=tr("主题组","Group"),stream=tr("研究主题","Stream"),tier=tr("重要性","Priority"),design=tr("研究设计","Design"),
                basis=tr("阅读依据","Evidence basis"),all=tr("全部","All"),library=tr("文献库","Library"),overview=tr("综述","Synthesis"),
                years=tr("发表年份","Publication years"),method=tr("制作方法","Methods"),resetcite=tr("返回引文","Back to citation"),
                count=tr("显示 {n} / {total} 项","Showing {n} of {total} works"),empty=tr("没有符合当前条件的文献。","No works match these filters."),
                works=tr("收录文献","Included works"),key=tr("重点文献","Key works"),groups=tr("主题组","Groups"),
                sort=tr("排序","Sort"),by_tier=tr("重要性","Priority"),by_new=tr("年份从新到旧","Newest first"),by_old=tr("年份从旧到新","Oldest first"))
    levels = dict(zip(TIER,["关键","核心","背景"] if zh else ["Key","Core","Context"]))
    bases = dict(zip(BASIS,["全文","摘要","书目信息"] if zh else ["Full text","Abstract","Metadata"]))
    labels = author_labels(works,zh)
    urls = {w["id"]: w["url"] for w in works}
    refs = 0
    sections = []
    def anchor(match):
        nonlocal refs
        refs += 1
        wid = match.group(1)
        jump = f'<a class="cite" id="cite-{refs}" href="#work-{wid}">{h(labels[wid])}</a>'
        source_label = h(text["source"] + " · " + labels[wid])
        return (jump + f'<a class="cite-source" target="_blank" rel="noopener noreferrer" '
                f'href="{h(urls[wid])}" aria-label="{source_label}" title="{source_label}">↗</a>')
    for section in data["sections"]:
        paragraphs = "".join("<p>"+CITE.sub(anchor,h(p))+"</p>" for p in section["paragraphs"])
        sections.append("<section><h3>"+h(section["heading"])+"</h3>"+paragraphs+"</section>")
    cards=[]
    for w in works:
        attr = " ".join("data-"+k+'="'+h(w[k])+'"' for k in ("group","stream","tier","design","basis","year","doi"))
        author = ", ".join(w["authors"])
        source = f'<a class="out" target="_blank" rel="noopener noreferrer" href="{h(w["url"])}">{text["source"]} ↗</a>'
        if w["open_url"]:
            source += f' <a class="out" target="_blank" rel="noopener noreferrer" href="{h(w["open_url"])}">{text["open"]} ↗</a>'
        badges = "".join("<span>"+h(s)+"</span>" for s in (w["group"],w["stream"],levels[w["tier"]],w["design"],bases[w["basis"]]))
        bibliog = " · ".join(filter(None,(author,str(w["year"] or ""),w["venue"])))
        loc = (f'<p class="detail">{h(w["locator"])}</p>' if w["locator"] else "")
        cards.append(f'<article class="work" tabindex="-1" id="work-{w["id"]}" {attr}><p class="bib">{h(bibliog)}</p>'
                     f'<h3><a href="{h(w["url"])}" target="_blank" rel="noopener noreferrer">{h(w["title"])}</a></h3>'
                     f'<div class="tags">{badges}</div><p>{h(w["finding"])}</p><p class="detail">{h(w["setting"])}</p>{loc}<div>{source}</div></article>')
    year_counts=Counter(w["year"] for w in works if w["year"])
    maximum=max(year_counts.values(),default=1)
    bars="".join(f'<div class="bar"><span>{y}</span><i style="width:{n/maximum*100:.2f}%"></i><strong>{n}</strong></div>' for y,n in sorted(year_counts.items()))
    unknown=len(works)-sum(year_counts.values())
    if unknown:
        bars+=f'<p>{tr("年代未详","Undated")} · {unknown}</p>'
    filters=[]
    for k in ("group","stream","tier","design","basis"):
        opts=TIER if k=="tier" else BASIS if k=="basis" else sorted({w[k] for w in works})
        options="".join(f'<option value="{h(v)}">{h(levels[v] if k=="tier" else bases[v] if k=="basis" else v)}</option>'
                        for v in opts if any(w[k]==v for w in works))
        filters.append(f'<label>{text[k]}<select name="{k}"><option value="">{text["all"]}</option>{options}</select></label>')
    statuses={"complete":tr("完成","complete"),"partial":tr("部分完成","partial"),"capped":tr("达到设定上限","capped"),"failed":tr("失败","failed")}
    def source_row(q):
        name=q.get("query") or q.get("doi") or q.get("label") or q.get("issn") or ""
        details=[str(q[k]) for k in ("issn","from","until") if q.get(k) and str(q[k])!=name]
        if q.get("note"):
            details.append(q["note"])
        return "<tr>"+"".join("<td>"+h(v)+"</td>" for v in (q["id"]+" · "+q["source"]," · ".join([name,*details]),
                  q.get("date",""),q["retrieved"],q["new_unique"],statuses.get(q["status"],q["status"])))+"</tr>"
    search_table = "".join(source_row(q) for q in data["searches"])
    def preceding(entries,prefix=""):
        for log in entries:
            root = prefix + log["id"] + "/"
            for item in log.get("upstream_searches",[]):
                yield source_row(dict(item,id=root+item["id"]))
            yield from preceding(log.get("upstream_searches",[]),root)
    prior_rows="".join(preceding(data["searches"]))
    earlier = ""
    if prior_rows:
        earlier=("<details><summary>"+tr("导入文献库的原检索记录","Source searches inherited from imports")+
                 '</summary><div class="scroll"><table><tbody>'+prior_rows+"</tbody></table></div></details>")
    decision_names={"include":tr("纳入","Included"),"exclude":tr("排除","Excluded"),"merge":tr("合并版本","Merged versions"),
                    "pending":tr("待筛","Pending"),"unresolved":tr("待核实","Unresolved")}
    disposition=" · ".join(h(decision_names[k])+" "+str(data["decisions"].get(k,0)) for k in DECISIONS)
    packing=dict(lang="zh-CN" if zh else "en",title=h(data["title"]),scope=h(data["scope"]),date=h(data["generated"]),
                 overview_html="".join(sections),cards="".join(cards),bars=bars,filters="".join(filters),size=str(len(works)),
                 keys=str(sum(w["tier"]=="key" for w in works)),group_count=str(len({w["group"] for w in works})),disposition=disposition,
                 limits="".join("<li>"+h(s)+"</li>" for s in data["limits"]),search_rows=search_table,earlier=earlier,
                 columns="".join("<th>"+v+"</th>" for v in (["来源","检索式或补充来源","日期","取回","新增","状态"] if zh else ["Source","Query or import","Date","Fetched","New","Status"])),
                 css=(ASSETS/"atlas.css").read_text(encoding="utf-8"),js=(ASSETS/"atlas.js").read_text(encoding="utf-8"),**text)
    template=(ASSETS/"atlas.html").read_text(encoding="utf-8")
    return re.sub(r"@@(\w+)@@",lambda m:packing[m.group(1)],template)


def run(folder, destination):
    data, trail = curate(folder)
    with snapshot(destination) as stage:
        write_json(stage/"atlas-data.json",data)
        write_json(stage/"search-log.json",data["searches"])
        csv_file(stage/"screening.csv",trail,["id","title","doi","decision","reason","into","queries"])
        citations_exports(stage,data["works"])
        (stage/"index.html").write_text(render(data),encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("collection",type=Path)
    parser.add_argument("--out",type=Path,required=True)
    args = parser.parse_args()
    try:
        run(args.collection,args.out)
    except (ValueError,KeyError,OSError) as exc:
        sys.exit(str(exc))
