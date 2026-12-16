#!/usr/bin/env python3
"""Add papers to index.html from DOIs listed in dois.txt (metadata from Crossref).

Normal run:  adds DOIs that are not on the page yet (existing entries untouched).
--rebuild:   regenerates every entry whose DOI is in dois.txt, so all papers are
             formatted the same way. Entries with no DOI (added by hand) are kept.
An entry with the same title but no DOI is replaced by the Crossref version.

dois.txt lines:   DOI | tag=Label | joint=2
"""
import html, json, re, sys, unicodedata, urllib.request, urllib.parse
from pathlib import Path

ME = "mercad"            # matches Mercadé-Besora / Mercade-Besora
HERE = Path(__file__).resolve().parent          # the papers/ folder
PAGE = HERE.parent / "index.html"                  # site root, one folder up
DOIS = HERE / "dois.txt"                           # next to this script
START, END = "<!-- PUBS:START", "<!-- PUBS:END -->"
MAX_AUTHORS = 6

def fetch(doi):
    url = "https://api.crossref.org/works/" + urllib.parse.quote(doi)
    req = urllib.request.Request(url, headers={"User-Agent": "personal-site-updater (mailto:nmercade147@gmail.com)"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)["message"]

def plain(t):
    t = html.unescape(re.sub(r"<[^>]+>", "", t or ""))
    return re.sub(r"\s+", " ", t).strip()

def norm(t):
    t = unicodedata.normalize("NFKD", plain(t).lower())
    return re.sub(r"[^a-z0-9]", "", t)

def initials(given):
    parts = re.split(r"[\s\-]+", given or "")
    return "".join(p[0] for p in parts if p)

def fmt_author(a):
    fam = a.get("family") or a.get("name", "")
    name = f"{fam} {initials(a.get('given'))}".strip()
    mine = norm(fam).startswith(ME)
    return (f'<span class="me">{html.escape(name)}</span>' if mine else html.escape(name)), mine

def build_li(m, doi, opts=None, new=True):
    opts = opts or {}
    title = html.escape(plain((m.get("title") or [""])[0]))
    authors = [fmt_author(a) for a in m.get("author", [])]
    shown = authors[:MAX_AUTHORS]
    if not any(x[1] for x in shown):
        mine = [x for x in authors if x[1]]
        if mine: shown.append(mine[0])
    labels = [x[0] for x in shown]
    joint = int(opts.get("joint", 0) or 0)
    for k in range(min(joint, len(labels))):
        labels[k] += "*"
    names = ", ".join(labels) + (", et al." if len(authors) > len(shown) else "")
    if joint > 1:
        names += " (*joint first authors)"
    year = (m.get("issued") or m.get("published") or {}).get("date-parts", [[None]])[0][0]
    journal = plain((m.get("container-title") or [""])[0]) or plain(m.get("publisher", ""))
    bits = [html.escape(journal)] if journal else []
    if m.get("volume"):
        v = m["volume"] + (f"({m['issue']})" if m.get("issue") else "")
        bits.append(html.escape(v) + (":" + html.escape(m["page"]) if m.get("page") else ""))
    j = " ".join(bits)
    j = f"{j}, {year}." if j and year else (j + "." if j else "")
    preprint = ' <span class="tag">Preprint</span>' if m.get("type") == "posted-content" else ""
    if opts.get("tag"):
        preprint += f' <span class="tag">{html.escape(opts["tag"])}</span>'
    cls = ' class="new"' if new else ""
    li = (f'    <li{cls}><span class="t">{title}{preprint}</span>\n'
          f'      <span class="a">{names}</span>\n'
          f'      <span class="j">{j} <a href="https://doi.org/{html.escape(doi)}">doi:{html.escape(doi)}</a></span></li>')
    return li, year

def parse_blocks(body):
    blocks = {}
    for y, ul in re.findall(r'<h3>(\d{4})</h3>\s*<ul class="pubs">(.*?)</ul>', body, flags=re.S):
        blocks[int(y)] = [x.rstrip() for x in re.findall(r'(    <li.*?</li>)', ul, flags=re.S)]
    return blocks

def render(blocks):
    out = []
    for y in sorted(blocks, reverse=True):
        if blocks[y]:
            out.append(f'  <h3>{y}</h3>\n  <ul class="pubs">\n' + "\n".join(blocks[y]) + "\n  </ul>\n")
    return "\n".join(out)

def title_of(li):
    mt = re.search(r'<span class="t">(.*?)(?: <span class="tag">|</span>)', li, re.S)
    return norm(mt.group(1)) if mt else ""

def update(page_text, entries, fetcher=fetch, rebuild=False):
    """entries: list of (doi, opts). Returns (new_text, added_dois)."""
    i = page_text.index(START); i = page_text.index("\n", i) + 1
    j = page_text.index(END)
    blocks = parse_blocks(page_text[i:j])
    added, fresh = [], {}
    for doi, opts in entries:
        if not rebuild and any(doi.lower() in li.lower() for lis in blocks.values() for li in lis):
            continue
        try:
            m = fetcher(doi)
        except Exception as e:
            print(f"! {doi}: {e}", file=sys.stderr); continue
        li, year = build_li(m, doi, opts, new=not rebuild)
        if rebuild:                             # drop the old version only once the lookup has worked
            for y in blocks:
                blocks[y] = [x for x in blocks[y] if doi.lower() not in x.lower()]
        t = norm((m.get("title") or [""])[0])
        for y, lis in blocks.items():           # replace a hand-written entry (same title, no DOI)
            for k, old in enumerate(lis):
                if "doi.org" not in old and t and title_of(old) == t:
                    lis.pop(k); break
        year = year or 0
        if rebuild:
            fresh.setdefault(year, []).append(li)   # keep dois.txt order
        else:
            blocks.setdefault(year, []).insert(0, li)
        added.append(doi)
    for y, lis in fresh.items():
        blocks.setdefault(y, []).extend(lis)         # hand-written entries stay first in their year
    return page_text[:i] + render(blocks) + "\n  " + page_text[j:], added

def read_entries(text):
    out = []
    for line in text.splitlines():
        line = line.split("#")[0].strip()
        if not line: continue
        doi, *rest = [x.strip() for x in line.split("|")]
        opts = dict(r.split("=", 1) for r in rest if "=" in r)
        out.append((doi.replace("https://doi.org/", ""), opts))
    return out

if __name__ == "__main__":
    rebuild = "--rebuild" in sys.argv
    entries = read_entries(DOIS.read_text())
    old = PAGE.read_text(encoding="utf-8")
    new, added = update(old, entries, rebuild=rebuild)
    if added and new != old:
        PAGE.write_text(new, encoding="utf-8")
    print("Processed:" if rebuild else "Added:", added or "nothing new")
