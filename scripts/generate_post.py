#!/usr/bin/env python3
"""자취픽 글 생성기.

Gemini API로 '자취·가성비 생활용품' 글 1편을 만들고 content/posts/*.md 로 저장한다.
표준 라이브러리만 사용한다(추가 설치 없음).

글은 구조화된 JSON(intro / sections[표·체크리스트 포함])으로 받아 마크다운으로 조립한다.
모델이 제목과 본문을 한 줄에 붙여 쓰는 문제를 막고, 표·체크리스트 형식을 보장하기 위해서다.

사용:
    GEMINI_API_KEY=... python scripts/generate_post.py
    python scripts/generate_post.py --topic "원룸 틈새 수납" --dry-run
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KST = timezone(timedelta(hours=9))
API_ROOT = "https://generativelanguage.googleapis.com/v1beta/models"

# 2026-11-30 기준 gemini-flash-latest 가 간헐적 503 을 내서 lite 를 1순위로 둔다.
MODEL_CHAIN = ("gemini-flash-lite-latest", "gemini-3.6-flash", "gemini-flash-latest")

MIN_CHARS = 1500      # 공백 제외 글자 수 기준
MAX_ATTEMPTS = 3      # 모델당 시도 횟수

SYSTEM_PROMPT = """너는 1인 가구 자취 8년차 생활용품 리뷰어다. 서울의 좁은 원룸·고시원에서
실제로 물건을 사고 버려 본 경험을 바탕으로, 과장 없이 담백하고 실용적인 한국어 가이드를 쓴다.

지켜야 할 것:
- 광고 문구 같은 최상급('최고', '완벽', '무조건')을 남발하지 않고, 구체적인 상황과 수치로 설명한다.
- 확인하지 않은 실제 판매가를 단정하지 않는다. 가격은 '보통 1만~2만 원대' 같은 범위로만 쓴다.
- 특정 브랜드를 편들지 않고 유형별 장단점을 공평하게 비교한다.
- 의료·안전 효능(살균, 알레르기 완치 등)을 단정하지 않는다.
- 직접 써 보지 않은 제품의 후기처럼 꾸미지 않는다. '실사용 기준으로 보면' 같은 관점으로 쓴다.
- 각 문단은 2~4문장. '~습니다/~해요' 체로 읽기 편하게 쓴다.
- 이모지와 느낌표 남발을 쓰지 않는다.
"""

USER_TEMPLATE = """오늘 쓸 글 주제: {topic}
접근 각도: {angle}
분류: {category}
함께 다룰 검색 키워드: {keywords}
구매 상황: {intent}

아래 구조대로 작성한다. 모든 문장은 한국어.

- title: 검색 의도가 드러나는 28~45자 제목(따옴표 없이).
- description: 70~120자 요약. 낚시 금지.
- tags: 짧은 한국어 태그 3~5개.
- products: 글에서 다룬 제품 유형의 일반 명칭 3~4개(브랜드명 금지, 쿠팡 검색에 쓸 이름).
- checkpoints: 구매 전에 확인할 점 4개, 각 25자 이내.
- intro: 도입 문단 2~3개. 위의 '구매 상황'에서 시작해 이 주제를 찾게 되는 실제 이유를 짚는다.
- sections: 정확히 5개, 아래 순서와 제목 그대로.
  1) heading "고르는 기준" — paragraphs 3개(기준 3가지를 각각 한 문단씩, 왜 중요한지 포함).
  2) heading "유형별 비교" — paragraphs 1개(비교 관점 설명) + table.
     table.headers = ["유형", "장점", "아쉬운 점", "이런 사람에게"], table.rows 4~5행, 각 칸 25자 이내.
  3) heading "실제로 쓸 때 주의할 점" — paragraphs 3개(설치·크기, 소음·전기, 관리·안전 같은 함정).
  4) heading "자취방에 맞는 선택 순서" — paragraphs 2개(예산과 공간에 따른 단계별 순서).
  5) heading "마지막 체크리스트" — paragraphs 1개 + checklist 4~5개(짧은 확인 문장).
- 전체 분량: intro와 sections의 문단을 합쳐 공백 포함 1,900~2,300자가 되도록 충분히 쓴다.
  각 문단은 2~4문장, 구체적인 예시와 수치를 넣어 추상적으로 끝내지 않는다.

기존 글과 겹치지 않게: {avoid}
"""

RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "title": {"type": "STRING"},
        "description": {"type": "STRING"},
        "tags": {"type": "ARRAY", "items": {"type": "STRING"}},
        "products": {"type": "ARRAY", "items": {"type": "STRING"}},
        "checkpoints": {"type": "ARRAY", "items": {"type": "STRING"}},
        "intro": {"type": "ARRAY", "items": {"type": "STRING"}},
        "sections": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "heading": {"type": "STRING"},
                    "paragraphs": {"type": "ARRAY", "items": {"type": "STRING"}},
                    "table": {
                        "type": "OBJECT",
                        "properties": {
                            "headers": {"type": "ARRAY", "items": {"type": "STRING"}},
                            "rows": {"type": "ARRAY", "items": {"type": "ARRAY", "items": {"type": "STRING"}}},
                        },
                        "required": ["headers", "rows"],
                    },
                    "checklist": {"type": "ARRAY", "items": {"type": "STRING"}},
                },
                "required": ["heading", "paragraphs"],
            },
        },
    },
    "required": ["title", "description", "tags", "products", "checkpoints", "intro", "sections"],
}


# ---------------------------------------------------------------- utilities

def load_json(path: Path, default):
    try:
        with path.open(encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return default
    except json.JSONDecodeError as exc:
        print(f"[warn] {path} 파싱 실패: {exc}", file=sys.stderr)
        return default


def save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def korean_slug(text: str) -> str:
    """제목에서 URL 슬러그를 만든다. 한글·영문·숫자를 살려 검색에 유리하게 둔다."""
    value = text.lower()
    value = re.sub(r"[^0-9a-z가-힣\s-]", " ", value)
    slug = re.sub(r"[\s-]+", "-", value).strip("-")
    if len(slug) > 48:
        cut = slug[:48]
        slug = cut.rsplit("-", 1)[0] if "-" in cut else cut
    return slug.strip("-")


def sanitize_line(value: str) -> str:
    return re.sub(r"\s+", " ", str(value)).strip()


def char_count(text: str) -> int:
    return len(re.sub(r"\s", "", text))


# ---------------------------------------------------------------- topic pick

def pick_topic(bank: list[dict], published: list[dict], forced: str | None) -> dict:
    """주제 선택. 우선순위(priority)가 높은 미발행 주제를 먼저 쓴다.

    새 고전환 주제(priority 3) → 실전 생활템(2) → 기본(1) 순. 같은 우선순위
    안에서는 날짜 시드로 결정적으로 섞어 매일 다른 주제가 나오게 한다.
    """
    used_topics = {sanitize_line(p.get("topic", "")) for p in published}

    if forced:
        for item in bank:
            if sanitize_line(item["topic"]) == sanitize_line(forced):
                return item
        return {"topic": forced, "angle": "직접 지정한 주제", "category": "생활", "keywords": [],
                "priority": 99}

    candidates = [t for t in bank if sanitize_line(t["topic"]) not in used_topics]
    if not candidates:
        print("[info] 주제 풀이 모두 소진되어 처음부터 다시 순환합니다.")
        candidates = list(bank)

    top_priority = max(int(t.get("priority", 1) or 1) for t in candidates)
    pool = [t for t in candidates if int(t.get("priority", 1) or 1) == top_priority]
    print(f"[topic] 우선순위 {top_priority} 주제 {len(pool)}개 중에서 선택")

    # 날짜 기반으로 결정적으로 섞어, 매일 다른 주제가 나오면서도 재실행 시 결과가 같게 한다.
    seed = datetime.now(KST).strftime("%Y-%m-%d")
    rng = random.Random(hashlib.sha256(seed.encode()).hexdigest())
    rng.shuffle(pool)
    return pool[0]


# ---------------------------------------------------------------- markdown

def clean_cell(text: str) -> str:
    return sanitize_line(str(text)).replace("|", "/")


def compose_markdown(result: dict) -> str:
    """구조화된 JSON → 읽기 좋은 마크다운."""
    blocks: list[str] = []

    for para in result.get("intro", []):
        if para.strip():
            blocks.append(para.strip())

    for section in result.get("sections", []):
        heading = sanitize_line(section.get("heading", ""))
        if not heading:
            continue
        blocks.append(f"## {heading}")

        for para in section.get("paragraphs", []):
            if para.strip():
                blocks.append(para.strip())

        table = section.get("table") or {}
        headers = [clean_cell(h) for h in table.get("headers", []) if str(h).strip()]
        rows = [r for r in table.get("rows", []) if r and any(str(c).strip() for c in r)]
        if headers and rows:
            lines = ["| " + " | ".join(headers) + " |",
                     "| " + " | ".join(["---"] * len(headers)) + " |"]
            for row in rows:
                cells = [clean_cell(c) for c in list(row)[:len(headers)]]
                cells += [""] * (len(headers) - len(cells))
                lines.append("| " + " | ".join(cells) + " |")
            blocks.append("\n".join(lines))

        checklist = [sanitize_line(c) for c in section.get("checklist", []) if sanitize_line(c)]
        if checklist:
            blocks.append("\n".join(f"- [ ] {item}" for item in checklist))

    return "\n\n".join(blocks).strip() + "\n"


def quality_problems(markdown: str, result: dict) -> list[str]:
    problems = []
    count = char_count(markdown)
    if count < MIN_CHARS:
        problems.append(f"본문이 짧음({count}자)")
    if len(re.findall(r"^## ", markdown, re.M)) < 4:
        problems.append("소제목 4개 미만")
    if not re.search(r"^\|.+\|\s*$", markdown, re.M) or not re.search(r"^\|[\s:\-|]+\|\s*$", markdown, re.M):
        problems.append("비교표 누락")
    if "- [ ]" not in markdown:
        problems.append("체크리스트 누락")
    if not result.get("title") or not result.get("description"):
        problems.append("제목/요약 누락")
    return problems


# ---------------------------------------------------------------- gemini call

def call_gemini(model: str, api_key: str, prompt: str, timeout: int = 180) -> dict:
    payload = {
        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.9,
            "topP": 0.95,
            "maxOutputTokens": 8192,
            "responseMimeType": "application/json",
            "responseSchema": RESPONSE_SCHEMA,
        },
    }
    req = urllib.request.Request(
        f"{API_ROOT}/{model}:generateContent",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def extract_json(data: dict) -> dict:
    candidates = data.get("candidates") or [{}]
    parts = candidates[0].get("content", {}).get("parts", []) or []
    text = "".join(p.get("text", "") for p in parts).strip()
    if not text:
        raise ValueError("빈 응답")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        fenced = re.search(r"\{.*\}", text, re.S)
        if not fenced:
            raise
        return json.loads(fenced.group(0))


def generate(api_key: str, prompt: str) -> tuple[dict, str, str]:
    """모델 폴백 체인을 돌며 형식·분량을 통과한 글을 얻는다. (결과, 마크다운, 모델)"""
    errors: list[str] = []
    best: tuple[int, dict, str, str] | None = None

    for model in MODEL_CHAIN:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                note = ""
                if best and best[0] < MIN_CHARS:
                    note = ("\n\n[중요] 이전 시도는 분량이 부족했다. 각 문단을 3문장 이상으로 늘리고, "
                            "구체적인 예시·수치·상황을 넣어 전체 2,000자 이상으로 다시 쓴다.")
                print(f"[gen] {model} 시도 {attempt}/{MAX_ATTEMPTS}")
                result = extract_json(call_gemini(model, api_key, prompt + note))
                markdown = compose_markdown(result)

                count = char_count(markdown)
                if best is None or count > best[0]:
                    best = (count, result, markdown, model)

                problems = quality_problems(markdown, result)
                if not problems:
                    print(f"[gen] {model} 통과 ({count}자)")
                    return result, markdown, model
                print(f"[warn] {model} 검수 미달: {', '.join(problems)}", file=sys.stderr)
                time.sleep(1.5)
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", "replace")[:300]
                errors.append(f"{model}#{attempt} HTTP {exc.code}: {detail}")
                print(f"[warn] {model} HTTP {exc.code}", file=sys.stderr)
                if exc.code in (400, 403, 404):
                    break
                time.sleep(3 * attempt)
            except (urllib.error.URLError, TimeoutError, ValueError, json.JSONDecodeError) as exc:
                errors.append(f"{model}#{attempt} {type(exc).__name__}: {exc}")
                print(f"[warn] {model} 실패: {exc}", file=sys.stderr)
                time.sleep(2 * attempt)

    if best:
        print(f"[warn] 검수 통과 실패 — 가장 긴 결과 사용({best[0]}자)", file=sys.stderr)
        return best[1], best[2], best[3]
    raise RuntimeError("모든 모델 호출 실패:\n" + "\n".join(errors))


# ---------------------------------------------------------------- post write

def build_front_matter(meta: dict) -> str:
    lines = ["---"]
    for key in ("title", "slug", "date", "datetime", "description", "tags", "products",
                "checkpoints", "topic", "category", "model"):
        value = meta.get(key)
        if value is None:
            continue
        if isinstance(value, list):
            value = " | ".join(sanitize_line(v) for v in value if sanitize_line(v))
        lines.append(f"{key}: {sanitize_line(value)}")
    lines.append("---")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--topic", help="주제를 직접 지정")
    parser.add_argument("--dry-run", action="store_true", help="파일을 쓰지 않고 결과만 출력")
    parser.add_argument("--force", action="store_true", help="오늘 글이 있어도 새로 생성")
    args = parser.parse_args()

    # 같은 날짜 글 중복 방지: 배포만 실패해 워크플로를 다시 돌리면
    # 이미 쓴 글 위에 또 한 편이 쌓이던 문제를 막는다.
    # 주제를 직접 지정한 실행(--topic)은 사람이 의도한 추가 발행이므로 건너뛰지 않는다.
    today = datetime.now(KST).strftime("%Y-%m-%d")
    existing_posts = sorted((ROOT / "content" / "posts").glob(f"{today}-*.md"))
    if existing_posts and not (args.force or args.topic or args.dry_run):
        print(f"[skip] {today} 글 {len(existing_posts)}편이 이미 있습니다 "
              f"({existing_posts[0].name}) — 새로 생성하지 않습니다.")
        return 0

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        print("[error] GEMINI_API_KEY 환경변수가 없습니다.", file=sys.stderr)
        return 1

    bank = load_json(ROOT / "data" / "topics_bank.json", [])
    published_path = ROOT / "data" / "published_topics.json"
    published_doc = load_json(published_path, {"posts": []})
    published = published_doc.get("posts", [])

    topic = pick_topic(bank, published, args.topic)
    avoid = ", ".join(p.get("topic", "") for p in published[-15:]) or "없음(첫 글)"
    prompt = USER_TEMPLATE.format(
        topic=topic["topic"],
        angle=topic.get("angle", ""),
        category=topic.get("category", "생활"),
        keywords=", ".join(topic.get("keywords", [])) or topic["topic"],
        intent=topic.get("intent") or "자취방에서 이 제품을 실제로 사야 하는 상황",
        avoid=avoid,
    )

    result, body, model = generate(api_key, prompt)

    now = datetime.now(KST)
    title = sanitize_line(result["title"]).strip(" \"'")
    slug = korean_slug(title) or korean_slug(topic["topic"]) or f"post-{now:%Y%m%d}"
    date = now.strftime("%Y-%m-%d")

    base_slug, n = slug, 1
    while slug in {p.get("slug") for p in published}:
        n += 1
        slug = f"{base_slug}-{n}"

    meta = {
        "title": title,
        "slug": slug,
        "date": date,
        "datetime": now.isoformat(timespec="seconds"),
        "description": sanitize_line(result["description"]),
        "tags": result.get("tags", [])[:5],
        "products": result.get("products", [])[:4],
        "checkpoints": result.get("checkpoints", [])[:4],
        "topic": topic["topic"],
        "category": topic.get("category", "생활"),
        "model": model,
    }
    content = f"{build_front_matter(meta)}\n\n{body}"

    print(f"[ok] {title} ({char_count(body)}자, {model})")

    if args.dry_run:
        print(content[:1500])
        return 0

    post_path = ROOT / "content" / "posts" / f"{date}-{slug}.md"
    post_path.parent.mkdir(parents=True, exist_ok=True)
    post_path.write_text(content, encoding="utf-8")

    published.append({
        "date": date,
        "datetime": meta["datetime"],
        "topic": meta["topic"],
        "title": title,
        "slug": slug,
        "tags": meta["tags"],
        "category": meta["category"],
    })
    published_doc["posts"] = published
    published_doc["updated_at"] = now.isoformat(timespec="seconds")
    save_json(published_path, published_doc)
    print(f"[ok] 저장: {post_path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
