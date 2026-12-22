#!/usr/bin/env python3
"""자취픽 정적 사이트 빌더.

content/posts/*.md → docs/ (index, 글 페이지, sitemap.xml, robots.txt, feed.xml, ads.txt)
표준 라이브러리만 사용하며 3초 이내에 끝난다.
"""
from __future__ import annotations

import html
import json
import math
import re
import shutil
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path
from urllib.parse import quote, quote_plus, urlparse

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
POSTS_DIR = ROOT / "content" / "posts"
PAGES_DIR = ROOT / "content" / "pages"
TPL_DIR = ROOT / "templates"
STATIC_DIR = ROOT / "static"


# ---------------------------------------------------------------- helpers

def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def post_url(base: str, slug: str) -> str:
    """한글 슬러그를 URL 인코딩한 글 주소."""
    return f"{base}/posts/{quote(slug)}/"


def cfg() -> dict:
    return load_json(ROOT / "site.config.json", {})


def template(name: str) -> str:
    return (TPL_DIR / name).read_text(encoding="utf-8")


def render(tpl: str, **ctx) -> str:
    def sub(match: re.Match) -> str:
        key = match.group(1).strip()
        return str(ctx.get(key, ""))
    return re.sub(r"\{\{\s*([a-zA-Z0-9_.]+)\s*\}\}", sub, tpl)


def esc(text: str) -> str:
    return html.escape(str(text), quote=True)


def inline(text: str) -> str:
    """인라인 마크다운(굵게, 기울임, 코드, 링크)을 HTML로."""
    codes: list[str] = []

    def keep_code(m: re.Match) -> str:
        codes.append(m.group(1))
        return f"\x00{len(codes) - 1}\x00"

    text = esc(text)
    text = re.sub(r"`([^`]+)`", keep_code, text)
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
                  r'<a href="\2" target="_blank" rel="noopener nofollow">\1</a>', text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<![\*\w])\*([^*\n]+)\*(?!\*)", r"<em>\1</em>", text)
    for idx, code in enumerate(codes):
        text = text.replace(f"\x00{idx}\x00", f"<code>{code}</code>")
    return text


def split_row(line: str) -> list[str]:
    cells = line.strip().strip("|").split("|")
    return [c.strip() for c in cells]


def md_to_html(md: str) -> str:
    lines = md.replace("\r\n", "\n").split("\n")
    out: list[str] = []
    i = 0
    n = len(lines)

    while i < n:
        raw = lines[i]
        s = raw.strip()

        if not s:
            i += 1
            continue

        # 코드 블록
        if s.startswith("```"):
            i += 1
            buf = []
            while i < n and not lines[i].strip().startswith("```"):
                buf.append(lines[i])
                i += 1
            i += 1
            out.append("<pre><code>" + esc("\n".join(buf)) + "</code></pre>")
            continue

        # 제목
        m = re.match(r"^(#{1,6})\s+(.*)$", s)
        if m:
            level = min(max(len(m.group(1)), 2), 4)
            out.append(f"<h{level}>{inline(m.group(2))}</h{level}>")
            i += 1
            continue

        # 구분선
        if re.match(r"^(-{3,}|\*{3,}|_{3,})$", s):
            out.append("<hr>")
            i += 1
            continue

        # 인용
        if s.startswith(">"):
            buf = []
            while i < n and lines[i].strip().startswith(">"):
                buf.append(lines[i].strip()[1:].strip())
                i += 1
            out.append(f"<blockquote><p>{inline(' '.join(buf))}</p></blockquote>")
            continue

        # 표
        if s.startswith("|") and i + 1 < n and re.match(r"^\|?[\s:\-|]+\|?$", lines[i + 1].strip()):
            header = split_row(s)
            i += 2
            rows = []
            while i < n and lines[i].strip().startswith("|"):
                rows.append(split_row(lines[i]))
                i += 1
            thead = "".join(f"<th>{inline(c)}</th>" for c in header)
            body = ""
            for row in rows:
                body += "<tr>" + "".join(f"<td>{inline(c)}</td>" for c in row) + "</tr>"
            out.append(
                '<div class="table-wrap"><table><thead><tr>'
                f"{thead}</tr></thead><tbody>{body}</tbody></table></div>"
            )
            continue

        # 체크리스트 / 목록
        if re.match(r"^[-*•]\s+\[[ xX]\]\s*", s) or re.match(r"^[-*•]\s+", s) or re.match(r"^\d+[.)]\s+", s):
            ordered = bool(re.match(r"^\d+[.)]\s+", s))
            items: list[tuple[str, bool]] = []
            is_checklist = False
            while i < n:
                cur = lines[i].strip()
                chk = re.match(r"^[-*•]\s+\[([ xX])\]\s*(.*)$", cur)
                if chk:
                    is_checklist = True
                    items.append((chk.group(2), chk.group(1).lower() == "x"))
                else:
                    nxt = re.match(r"^(?:[-*•]|\d+[.)])\s+(.*)$", cur)
                    if not nxt:
                        break
                    items.append((nxt.group(1), False))
                i += 1
            if is_checklist:
                lis = "".join(
                    f'<li class="check {"done" if flag else ""}">{inline(t)}</li>'
                    for t, flag in items
                )
                out.append(f'<ul class="checklist">{lis}</ul>')
            else:
                tag = "ol" if ordered else "ul"
                lis = "".join(f"<li>{inline(t)}</li>" for t, _ in items)
                out.append(f"<{tag}>{lis}</{tag}>")
            continue

        # 문단
        buf = [s]
        i += 1
        while i < n:
            cur = lines[i].strip()
            if (not cur or cur.startswith(("#", "|", ">", "```"))
                    or re.match(r"^[-*•]\s+", cur) or re.match(r"^\d+[.)]\s+", cur)
                    or re.match(r"^(-{3,}|\*{3,}|_{3,})$", cur)):
                break
            buf.append(cur)
            i += 1
        out.append(f"<p>{inline(' '.join(buf))}</p>")

    return "\n".join(out)


# ---------------------------------------------------------------- posts

def parse_front_matter(text: str) -> tuple[dict, str]:
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text
    meta = {}
    for line in parts[1].strip().splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        meta[key.strip()] = value.strip()
    return meta, parts[2].strip()


def load_posts() -> list[dict]:
    posts = []
    for path in sorted(POSTS_DIR.glob("*.md")):
        meta, body = parse_front_matter(path.read_text(encoding="utf-8"))
        if not meta.get("title"):
            print(f"[warn] 제목 없음: {path.name}", file=sys.stderr)
            continue
        meta["body"] = body
        meta["body_html"] = md_to_html(body)
        meta["tags"] = [t.strip() for t in meta.get("tags", "").split("|") if t.strip()]
        meta["products"] = [t.strip() for t in meta.get("products", "").split("|") if t.strip()]
        meta["checkpoints"] = [t.strip() for t in meta.get("checkpoints", "").split("|") if t.strip()]
        meta["chars"] = len(re.sub(r"\s", "", body))
        meta["read_min"] = max(1, math.ceil(meta["chars"] / 450))
        posts.append(meta)
    posts.sort(key=lambda p: (p.get("date", ""), p.get("datetime", "")), reverse=True)
    return posts


def rfc822(value: str, fallback: str) -> str:
    """ISO 날짜 → RSS pubDate(RFC 822)."""
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return fallback
    if dt.tzinfo is None:
        return fallback
    return format_datetime(dt)


def korean_date(value: str) -> str:
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            dt = datetime.strptime(value, "%Y-%m-%d")
        except ValueError:
            return value
    return f"{dt.year}년 {dt.month}월 {dt.day}일"


# ---------------------------------------------------------------- monetization

DEFAULT_PARTNER_SEARCH = (
    "https://link.coupang.com/re/AFFSRP?lptag={lptag}&pageKey={query}&subid={subid}"
)


def coupang_url(name: str, aff: dict) -> str:
    """상품 유형명 → 쿠팡 링크.

    1) 쿠팡 파트너스에서 직접 만든 단축 링크(config 의 links[name])가 있으면 그것을 쓴다.
    2) 없으면 lptag(파트너스 ID)를 붙인 검색 랜딩 링크(AFFSRP)를 만든다.
       이 주소는 쿠팡 파트너스 검색 API가 돌려주는 landingUrl 과 같은 형식이며,
       접속하면 www.coupang.com 검색 결과로 리다이렉트되며 lptag 가 유지된다(추적 O).
    3) 제휴가 꺼져 있거나 lptag 가 비어 있으면 추적 없는 일반 검색 주소로 보낸다.
    """
    cp = aff.get("coupang", {}) or {}
    links = cp.get("links", {}) or {}
    if cp.get("partner_link_template") and name in links:
        return cp["partner_link_template"].replace("{code}", str(links[name]))

    lptag = (cp.get("lptag") or "").strip()
    if aff.get("enabled") and lptag:
        tpl = cp.get("partner_search_template") or DEFAULT_PARTNER_SEARCH
        return (
            tpl.replace("{lptag}", lptag)
            .replace("{query}", quote_plus(name))
            .replace("{subid}", (cp.get("subid") or "").strip())
        )

    tpl = cp.get("search_url_template") or "https://www.coupang.com/np/search?q={query}"
    return tpl.replace("{query}", quote_plus(name))


def cta_html(post: dict, aff: dict, compact: bool = False) -> str:
    products = post.get("products") or []
    checks = post.get("checkpoints") or []
    if not products and not checks:
        return ""

    buttons = "".join(
        f'<a class="btn" href="{esc(coupang_url(p, aff))}" target="_blank" rel="noopener sponsored nofollow">'
        f'<span>{esc(p)}</span><span class="btn-go">쿠팡에서 찾기 →</span></a>'
        for p in products
    )
    check_list = "".join(f"<li>{inline(c)}</li>" for c in checks)
    # 파트너스 고지 문구는 글마다 한 번만, 링크가 가장 먼저 나오는 본문 중간 CTA 에 붙인다.
    disclosure = ""
    if not compact and aff.get("enabled") and aff.get("disclosure"):
        disclosure = f'<p class="cta-note">{esc(aff["disclosure"])}</p>'

    if compact:
        return (
            '<aside class="cta cta-compact">'
            '<p class="cta-kicker">최저가 확인</p>'
            '<h3>고른 유형, 지금 가격 확인하기</h3>'
            f'<div class="cta-buttons">{buttons}</div>{disclosure}</aside>'
        )

    return (
        '<aside class="cta">'
        '<p class="cta-kicker">구매 전 체크포인트</p>'
        '<h3>이 기준만 확인하고 고르세요</h3>'
        f'<ul class="cta-checks">{check_list}</ul>'
        f'<div class="cta-buttons">{buttons}</div>'
        f'<p class="cta-fine">가격·재고는 판매처와 시점에 따라 달라집니다. 아래 링크에서 현재 가격을 확인하세요.</p>'
        f'{disclosure}</aside>'
    )


def adsense_head(aff: dict) -> str:
    client = (aff.get("adsense") or {}).get("client_id", "")
    if not client:
        return ""
    return (
        f'<meta name="google-adsense-account" content="{esc(client)}">\n'
        f'<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client={esc(client)}" '
        'crossorigin="anonymous"></script>'
    )


def adsense_unit(aff: dict, slot_key: str) -> str:
    ad = aff.get("adsense") or {}
    client = ad.get("client_id", "")
    slot = ad.get(slot_key, "")
    if not (client and slot):
        return ""
    return (
        f'<div class="ad-unit"><ins class="adsbygoogle" style="display:block" '
        f'data-ad-client="{esc(client)}" data-ad-slot="{esc(slot)}" data-ad-format="auto" '
        'data-full-width-responsive="true"></ins>'
        '<script>(adsbygoogle = window.adsbygoogle || []).push({});</script></div>'
    )


def insert_mid_cta(body_html: str, block: str) -> str:
    """비교표 바로 뒤(글 중간)에 CTA를 넣는다. 표가 없으면 세 번째 </h2> 뒤."""
    if not block:
        return body_html
    anchor = body_html.find("</table></div>")
    if anchor != -1:
        pos = anchor + len("</table></div>")
        return body_html[:pos] + block + body_html[pos:]
    count, idx = 0, -1
    for m in re.finditer(r"</h2>", body_html):
        count += 1
        if count == 3:
            idx = m.end()
            break
    if idx != -1:
        return body_html[:idx] + block + body_html[idx:]
    return body_html + block


# ---------------------------------------------------------------- 핫딜 봇 연동
#
# 자취픽(이 블로그)과 텔레그램 핫딜봇(@hotdeal419)은 같은 쿠팡 파트너스 ID 를 쓰는
# 하나의 수익 파이프라인이다. 핫딜봇이 방금 발행한 특가를 첫 화면에 그대로 보여 줘
# 블로그 유입 → 텔레그램 채널 → 쿠팡 구매로 이어지게 한다.
# 핫딜봇 저장소는 비공개라서, 봇이 공개하고 있는 텔레그램 채널 미리보기(t.me/s)를
# 읽는다. 실패해도 빌드는 그대로 진행되고, 마지막 성공 목록(data/hotdeal_cache.json)을
# 대신 쓴다.
HOTDEAL_CHANNEL = "hotdeal419"
HOTDEAL_SOURCE = f"https://t.me/s/{HOTDEAL_CHANNEL}"
HOTDEAL_CACHE = ROOT / "data" / "hotdeal_cache.json"
HOTDEAL_LIMIT = 3
UA = "Mozilla/5.0 (compatible; living-picks-builder/1.0)"


def strip_tags(text: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", text))).strip()


def parse_hotdeals(page: str, limit: int = HOTDEAL_LIMIT) -> list[dict]:
    """텔레그램 채널 미리보기 HTML → 최신 특가 목록(최신순)."""
    deals: list[dict] = []
    for block in page.split('class="tgme_widget_message ')[1:]:
        post = re.search(r'data-post="([^"]+)"', block)
        body = re.search(r'<div class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', block, re.S)
        if not (post and body):
            continue
        chunks = [strip_tags(c) for c in re.split(r"<br\s*/?>", body.group(1))]
        title = next((c for c in chunks if c.startswith("\U0001F4E6")), "")
        price = next((c for c in chunks if c.startswith("\U0001F4B0")), "")
        link = next((c for c in chunks if "link.coupang.com" in c), "")
        if not title:
            continue
        m = re.search(r"https://link\.coupang\.com/\S+", link)
        when = re.search(r'<time[^>]*datetime="([^"]+)"', block)
        deals.append({
            "id": post.group(1).split("/")[-1],
            "title": title.lstrip("\U0001F4E6 ").strip(),
            "price": price.lstrip("\U0001F4B0 ").strip(),
            "url": m.group(0) if m else f"https://t.me/{post.group(1)}",
            "post_url": f"https://t.me/{post.group(1)}",
            "sponsored": bool(m),
            "published": when.group(1) if when else "",
        })
    deals.reverse()  # 채널 미리보기는 오래된 글 → 최신 글 순서
    return deals[:limit]


def fetch_hotdeals() -> list[dict]:
    """채널 미리보기를 읽고, 실패하면 마지막 성공분을 돌려준다."""
    page = None
    req = urllib.request.Request(HOTDEAL_SOURCE, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            if resp.status == 200:
                page = resp.read().decode("utf-8", "replace")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        print(f"[warn] 핫딜 채널 읽기 실패({exc}) → 캐시 사용", file=sys.stderr)

    if page:
        deals = parse_hotdeals(page)
        if deals:
            HOTDEAL_CACHE.parent.mkdir(parents=True, exist_ok=True)
            HOTDEAL_CACHE.write_text(json.dumps({
                "source": HOTDEAL_SOURCE,
                "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "deals": deals,
            }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            return deals
        print("[warn] 핫딜 채널에서 특가를 찾지 못했습니다 → 캐시 사용", file=sys.stderr)

    cached = load_json(HOTDEAL_CACHE, {})
    return (cached.get("deals") or [])[:HOTDEAL_LIMIT]


def hotdeals_html(deals: list[dict], disclosure: str = "") -> str:
    if not deals:
        return ""
    items = "".join(
        '<li><a href="' + esc(d["url"]) + '" target="_blank" rel="noopener sponsored nofollow">'
        '<span class="hd-title">' + esc(d.get("title", "")) + '</span>'
        '<span class="hd-price">' + esc(d.get("price", "")) + '</span></a></li>'
        for d in deals
    )
    # 카드 중 하나라도 쿠팡 파트너스 링크면 같은 고지 문구를 이 영역에도 붙인다.
    note = ""
    if disclosure and any(d.get("sponsored") for d in deals):
        note = f'<p class="hd-note">{esc(disclosure)}</p>'
    return (
        '<section class="hot-deals" aria-label="실시간 쿠팡 핫딜">'
        '<p class="hd-kicker">핫딜봇이 방금 올린</p>'
        '<h2>실시간 쿠팡 특가</h2>'
        f'<ul class="hd-list">{items}</ul>'
        f'{note}'
        f'<p class="hd-more"><a href="https://t.me/{HOTDEAL_CHANNEL}">텔레그램 채널에서 더 보기 →</a></p>'
        '</section>'
    )


# ---------------------------------------------------------------- pages

def base_page(site: dict, aff: dict, *, title, description, canonical, rel, content,
              og_type="website", jsonld="", extra_head="", body_class="", robots="index,follow"):
    disclosure = ""
    if aff.get("enabled") and aff.get("disclosure"):
        disclosure = f'<p class="foot-disclosure">{esc(aff["disclosure"])}</p>'
    return render(
        template("base.html"),
        lang=esc(site.get("lang", "ko")),
        home=rel or "./",
        site_name=esc(site["site_name"]),
        tagline=esc(site.get("site_tagline", "")),
        title=esc(title),
        description=esc(description),
        robots=robots,
        canonical=esc(canonical),
        og_type=og_type,
        rel=rel,
        content=content,
        jsonld=jsonld,
        adsense_head=adsense_head(aff),
        extra_head=extra_head,
        body_class=body_class,
        year=datetime.now().year,
        author=esc(site.get("author", "")),
        author_note=esc(site.get("author_note", "")),
        disclosure=disclosure,
    )


def post_card(post: dict) -> str:
    tags = "".join(f'<span class="tag">{esc(t)}</span>' for t in post["tags"][:3])
    return (
        '<li class="card">'
        f'<a class="card-link" href="posts/{post["slug"]}/">'
        f'<div class="card-meta"><span class="chip">{esc(post.get("category", "생활"))}</span>'
        f'<time datetime="{esc(post.get("date", ""))}">{korean_date(post.get("date", ""))}</time>'
        f'<span class="dot">·</span><span>{post["read_min"]}분</span></div>'
        f'<h3>{esc(post["title"])}</h3>'
        f'<p>{esc(post.get("description", ""))}</p>'
        f'<div class="tags">{tags}</div></a></li>'
    )


def build() -> None:
    site = cfg()
    aff = load_json(ROOT / "affiliate_config.json", {})
    base = site["base_url"].rstrip("/")
    posts = load_posts()

    if DOCS.exists():
        shutil.rmtree(DOCS)
    DOCS.mkdir(parents=True)
    (DOCS / ".nojekyll").write_text("", encoding="utf-8")

    # 정적 파일
    assets = DOCS / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    for item in STATIC_DIR.glob("*"):
        shutil.copy(item, assets / item.name)

    per_page = int(site.get("posts_per_page", 10))
    # 핫딜봇(@hotdeal419)이 방금 올린 특가 — 실패해도 빌드는 계속된다.
    hot_deals = fetch_hotdeals()
    print(f"[ok] 핫딜 연동: {len(hot_deals)}건")
    # 첫 화면 상단에 최신 글을 크게 보여주므로 목록에서는 제외해 중복을 없앤다.
    list_posts = posts[1:] if posts else []
    total_pages = max(1, math.ceil(len(list_posts) / per_page))

    # ---- 글 페이지
    featured = None
    for idx, post in enumerate(posts):
        rel = "../../"
        url = post_url(base, post["slug"])
        title = f"{post['title']} | {site['site_name']}"
        mid = cta_html(post, aff)
        bottom = adsense_unit(aff, "post_slot") + cta_html(post, aff, compact=True)

        related = [p for p in posts if p is not post and p.get("category") == post.get("category")][:2]
        if len(related) < 3:
            related += [p for p in posts if p is not post and p not in related][: 3 - len(related)]
        related_html = ""
        if related:
            items = "".join(
                f'<li><a href="../{r["slug"]}/"><span class="rel-cat">{esc(r.get("category", ""))}</span>'
                f'<span class="rel-title">{esc(r["title"])}</span></a></li>'
                for r in related
            )
            related_html = (
                '<section class="related"><h2>같이 보면 좋은 글</h2>'
                f'<ul class="related-list">{items}</ul></section>'
            )

        tags = "".join(f'<span class="tag">{esc(t)}</span>' for t in post["tags"])
        article = (
            '<article class="post">'
            '<header class="post-head">'
            f'<a class="chip" href="{rel}">{esc(post.get("category", "생활"))}</a>'
            f'<h1>{esc(post["title"])}</h1>'
            f'<p class="lede">{esc(post.get("description", ""))}</p>'
            '<div class="post-meta">'
            f'<time datetime="{esc(post.get("date", ""))}">{korean_date(post.get("date", ""))}</time>'
            f'<span class="dot">·</span><span>읽는 데 약 {post["read_min"]}분</span>'
            f'<span class="dot">·</span><span>{esc(site.get("author", ""))}</span>'
            '</div></header>'
            f'<div class="post-body">{insert_mid_cta(post["body_html"], mid)}</div>'
            f'{bottom}'
            f'<div class="post-tags">{tags}</div>'
            f'{related_html}'
            '<div class="author-box">'
            f'<div><strong>{esc(site.get("author", ""))}</strong>'
            f'<p>{esc(site.get("author_note", ""))}</p></div>'
            '</div>'
            '</article>'
        )

        jsonld = json.dumps({
            "@context": "https://schema.org",
            "@type": "Article",
            "headline": post["title"],
            "description": post.get("description", ""),
            "datePublished": post.get("datetime") or post.get("date"),
            "dateModified": post.get("datetime") or post.get("date"),
            "author": {"@type": "Person", "name": site.get("author", "")},
            "publisher": {"@type": "Organization", "name": site["site_name"]},
            "mainEntityOfPage": {"@type": "WebPage", "@id": url},
            "keywords": ", ".join(post["tags"]),
            "inLanguage": "ko-KR",
        }, ensure_ascii=False)

        page = base_page(
            site, aff,
            title=title,
            description=post.get("description", ""),
            canonical=url,
            rel=rel,
            content=article,
            og_type="article",
            jsonld=jsonld,
            body_class="page-post",
        )
        out = DOCS / "posts" / post["slug"] / "index.html"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(page, encoding="utf-8")

        if idx == 0:
            featured = post

    # ---- 목록 페이지(페이지네이션)
    for page_no in range(1, total_pages + 1):
        chunk = list_posts[(page_no - 1) * per_page: page_no * per_page]
        rel = "" if page_no == 1 else "../../"
        prefix = "" if page_no == 1 else "../../"
        cards = "".join(post_card(p).replace('href="posts/', f'href="{prefix}posts/') for p in chunk)

        hero = ""
        if page_no == 1:
            top = featured
            hero = (
                f'<section class="hero"><p class="hero-kicker">{esc(site.get("site_tagline", ""))}</p>'
                f'<h1>{esc(site["site_name"])}</h1>'
                f'<p class="hero-sub">{esc(site.get("site_description", ""))}</p></section>'
            )
            if top:
                hero += (
                    '<a class="featured" href="posts/' + top["slug"] + '/">'
                    '<span class="featured-label">최신 글</span>'
                    f'<h2>{esc(top["title"])}</h2>'
                    f'<p>{esc(top.get("description", ""))}</p>'
                    '<span class="featured-more">읽어보기 →</span></a>'
                )

        pager = ""
        if total_pages > 1:
            prev_link = ""
            next_link = ""
            if page_no > 1:
                prev_href = "../../" if page_no == 2 else f"../{page_no - 1}/"
                prev_link = f'<a class="pg" href="{prev_href}">← 이전</a>'
            if page_no < total_pages:
                next_href = f"page/{page_no + 1}/" if page_no == 1 else f"../{page_no + 1}/"
                next_link = f'<a class="pg" href="{next_href}">다음 →</a>'
            pager = f'<nav class="pager">{prev_link}<span>{page_no} / {total_pages}</span>{next_link}</nav>'

        list_section = ""
        if chunk:
            list_section = (
                f'<section class="list-head"><h2>전체 글 <span class="count">{len(posts)}</span></h2></section>'
                f'<ul class="cards">{cards}</ul>'
            )

        listing = f'{hero}{list_section}{pager}'

        # 첫 화면 상단에 핫딜봇의 오늘 특가를 붙인다. (글 목록보다 위에 두어 클릭이 먼저 일어나게)
        if page_no == 1:
            listing = f"{hero}{hotdeals_html(hot_deals, aff.get('disclosure', '') if aff.get('enabled') else '')}{list_section}{pager}"

        page_title = site["site_name"] if page_no == 1 else f"{site['site_name']} · {page_no}페이지"
        canonical = base + "/" if page_no == 1 else f"{base}/page/{page_no}/"
        jsonld = json.dumps({
            "@context": "https://schema.org",
            "@type": "Blog",
            "name": site["site_name"],
            "description": site.get("site_description", ""),
            "url": base + "/",
            "inLanguage": "ko-KR",
        }, ensure_ascii=False)

        page = base_page(
            site, aff,
            title=page_title,
            description=site.get("site_description", ""),
            canonical=canonical,
            rel=rel,
            content=listing,
            jsonld=jsonld,
            extra_head="",
        )
        out = DOCS / "index.html" if page_no == 1 else DOCS / "page" / str(page_no) / "index.html"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(page, encoding="utf-8")

    # ---- 고정 페이지 (소개/정책)
    for md_path in sorted(PAGES_DIR.glob("*.md")):
        meta, body = parse_front_matter(md_path.read_text(encoding="utf-8"))
        slug = meta.get("slug") or md_path.stem
        rel = "../"
        url = f"{base}/{slug}/"
        content = (
            f'<article class="post page"><header class="post-head"><h1>{esc(meta.get("title", slug))}</h1>'
            f'<p class="lede">{esc(meta.get("description", ""))}</p></header>'
            f'<div class="post-body">{md_to_html(body)}</div></article>'
        )
        page = base_page(
            site, aff,
            title=f'{meta.get("title", slug)} | {site["site_name"]}',
            description=meta.get("description", site.get("site_description", "")),
            canonical=url,
            rel=rel,
            content=content,
        )
        out = DOCS / slug / "index.html"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(page, encoding="utf-8")

    # ---- 404
    base_path = (urlparse(base).path.rstrip("/") or "") + "/"
    page404 = base_page(
        site, aff,
        title=f"페이지를 찾을 수 없습니다 | {site['site_name']}",
        description="요청한 페이지가 없습니다.",
        canonical=f"{base}/404.html",
        rel=base_path,
        content=(
            '<section class="hero"><h1>페이지를 찾을 수 없어요</h1>'
            '<p class="hero-sub">주소가 바뀌었거나 글이 내려갔을 수 있습니다.</p>'
            f'<p><a class="btn" href="{base_path}">홈으로 가기</a></p></section>'
        ),
        robots="noindex,follow",
    )
    (DOCS / "404.html").write_text(page404, encoding="utf-8")

    # ---- sitemap / robots / rss
    urls = [f"{base}/"]
    urls += [f"{base}/page/{i}/" for i in range(2, total_pages + 1)]
    urls += [post_url(base, p["slug"]) for p in posts]
    urls += [f"{base}/{md.stem}/" for md in sorted(PAGES_DIR.glob("*.md"))]

    today = datetime.now().strftime("%Y-%m-%d")
    body = ['<?xml version="1.0" encoding="UTF-8"?>',
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for u in urls:
        lastmod = today
        for p in posts:
            if p["slug"] and u == post_url(base, p["slug"]):
                lastmod = p.get("date", today)
        prio = "1.0" if u == f"{base}/" else ("0.8" if "/posts/" in u else "0.5")
        body.append(f"<url><loc>{u}</loc><lastmod>{lastmod}</lastmod><priority>{prio}</priority></url>")
    body.append("</urlset>")
    (DOCS / "sitemap.xml").write_text("\n".join(body), encoding="utf-8")

    (DOCS / "robots.txt").write_text(
        "User-agent: *\nAllow: /\n\n"
        f"Sitemap: {base}/sitemap.xml\n",
        encoding="utf-8",
    )

    now_rfc = format_datetime(datetime.now(timezone.utc))

    items = ""
    for p in posts[:30]:
        items += (
            "<item>"
            f"<title>{esc(p['title'])}</title>"
            f"<link>{post_url(base, p['slug'])}</link>"
            f"<guid isPermaLink=\"true\">{post_url(base, p['slug'])}</guid>"
            f"<description>{esc(p.get('description', ''))}</description>"
            f"<pubDate>{rfc822(p.get('datetime', ''), now_rfc)}</pubDate>"
            "</item>"
        )
    feed = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom"><channel>'
        f"<title>{esc(site['site_name'])}</title>"
        f"<link>{base}/</link>"
        f"<description>{esc(site.get('site_description', ''))}</description>"
        "<language>ko</language>"
        f'<atom:link href="{base}/feed.xml" rel="self" type="application/rss+xml"/>'
        f"{items}</channel></rss>"
    )
    (DOCS / "feed.xml").write_text(feed, encoding="utf-8")

    client = (aff.get("adsense") or {}).get("client_id", "")
    if client.startswith("ca-pub-"):
        (DOCS / "ads.txt").write_text(
            f"google.com, {client.replace('ca-', '')}, DIRECT, f08c47fec0942fa0\n", encoding="utf-8"
        )

    print(f"[ok] 빌드 완료: 글 {len(posts)}개, 페이지 {total_pages}개 → docs/")


if __name__ == "__main__":
    build()
