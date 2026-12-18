#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""자취픽 파이프라인 자체 점검 (표준 라이브러리만, 네트워크 없음).

    python3 tests/test_pipeline.py

2026-12-18 반응 개선 작업 검증:
- 주제 풀: 고전환 실전 아이템 추가 + 우선순위(priority) 선택
- 수익화 설정: AF3359372 · 공정위 문구 · t.me/s/hotdeal419 브리지 유지
- 새 핫딜봇 메시지(첫 줄 할인 배지 + 📦/💰 줄 + HTML 태그) 파싱 호환
- 사이트 빌드가 끝까지 돌고 공정위 문구·제휴 링크·채널 링크를 출력하는지
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_site as bs  # noqa: E402
import generate_post as gp  # noqa: E402

failures: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    if cond:
        print(f"  ok   {name}")
    else:
        failures.append(name)
        print(f"  FAIL {name} {detail}")


def test_topics_bank() -> None:
    print("[1] 주제 풀: 고전환 실전 아이템 추가·우선순위")
    bank = json.loads((ROOT / "data" / "topics_bank.json").read_text(encoding="utf-8"))
    check("주제 풀 로드", isinstance(bank, list) and len(bank) >= 55, str(len(bank)))
    check("주제 중복 없음", len({t["topic"] for t in bank}) == len(bank))
    for t in bank:
        if not (t.get("topic") and t.get("angle") and t.get("category") and t.get("keywords")):
            check(f"필드 완비: {t.get('topic')}", False)
            break
    else:
        check("모든 주제 필드 완비", True)
    check("우선순위 정수", all(isinstance(t.get("priority", 1), int) for t in bank))

    blob = " ".join(t["topic"] + " " + " ".join(t["keywords"]) for t in bank)
    for must in ("스팀다리미", "멀티쿠커", "습기제거", "방음", "선정리", "난방절약"):
        check(f"키워드 포함: {must}", must in blob)
    top = [t for t in bank if t.get("priority") == 3]
    check("신규 고전환 주제 우선순위 3", len(top) >= 10, str(len(top)))


def test_pick_topic_priority() -> None:
    print("[2] pick_topic: 우선순위 높은 미발행 주제 우선")
    bank = [
        {"topic": "일반 주제", "angle": "a", "category": "생활", "keywords": ["x"], "priority": 1},
        {"topic": "실전 주제", "angle": "b", "category": "생활", "keywords": ["y"], "priority": 2},
        {"topic": "고전환 주제", "angle": "c", "category": "생활", "keywords": ["z"], "priority": 3},
    ]
    picked = gp.pick_topic(bank, [], None)
    check("priority 3 선택", picked["topic"] == "고전환 주제", picked["topic"])
    picked2 = gp.pick_topic(bank, [{"topic": "고전환 주제"}], None)
    check("다음은 priority 2", picked2["topic"] == "실전 주제", picked2["topic"])
    picked3 = gp.pick_topic(bank, [{"topic": "고전환 주제"}, {"topic": "실전 주제"}], None)
    check("그다음 priority 1", picked3["topic"] == "일반 주제", picked3["topic"])
    forced = gp.pick_topic(bank, [], "일반 주제")
    check("직접 지정 주제", forced["topic"] == "일반 주제")

    # 실제 주제 풀로 오늘 뽑히는 주제가 최상위 우선순위인지
    real_bank = json.loads((ROOT / "data" / "topics_bank.json").read_text(encoding="utf-8"))
    pub = json.loads((ROOT / "data" / "published_topics.json").read_text(encoding="utf-8"))["posts"]
    today = gp.pick_topic(real_bank, pub, None)
    check("실제 선택도 priority 3", today.get("priority") == 3, str(today.get("topic")))

    # 프롬프트 템플릿이 intent 필드를 받아 포맷되는지
    prompt = gp.USER_TEMPLATE.format(topic=today["topic"], angle=today.get("angle", ""),
                                     category=today.get("category", "생활"),
                                     keywords=", ".join(today.get("keywords", [])),
                                     intent=today.get("intent", ""), avoid="없음")
    check("프롬프트 구매 상황 포함", today.get("intent", "") in prompt)
    check("프롬프트 구형 호환(intent 없음)", "구매 상황:" in gp.USER_TEMPLATE.format(
        topic="t", angle="a", category="생활", keywords="k", intent="자취방 상황", avoid="없음"))


def test_affiliate_and_bridge() -> None:
    print("[3] 수익화 설정·채널 브리지 유지")
    aff = json.loads((ROOT / "affiliate_config.json").read_text(encoding="utf-8"))
    check("제휴 enabled", aff.get("enabled") is True)
    check("lptag AF3359372", aff.get("coupang", {}).get("lptag") == "AF3359372")
    check("subid livingpicks", aff.get("coupang", {}).get("subid") == "livingpicks")
    check("공정위 문구", "쿠팡 파트너스" in aff.get("disclosure", ""))

    url = bs.coupang_url("스팀다리미", aff)
    check("제휴 검색 링크 lptag", "link.coupang.com/re/AFFSRP" in url and "lptag=AF3359372" in url, url)
    check("제휴 검색 링크 subid", "subid=livingpicks" in url, url)

    check("채널 hotdeal419", bs.HOTDEAL_CHANNEL == "hotdeal419")
    check("채널 미리보기 주소", bs.HOTDEAL_SOURCE == "https://t.me/s/hotdeal419", bs.HOTDEAL_SOURCE)


def test_parse_new_hotdeal_format() -> None:
    print("[4] 새 핫딜봇 메시지(HTML 굵게 + 첫 줄 할인 배지) 파싱 호환")
    page = (
        '<div class="tgme_widget_message " data-post="hotdeal419/999">'
        '<div class="tgme_widget_message_text js-message_text" dir="auto">'
        '🔥 쿠팡 실시간 핫딜<br/><br/>'
        '🔥 <b>50% 할인</b> · <b>15,000원</b> · 무료배송<br/>'
        '📦 테스트 정수기 필터 3개<br/>'
        '💰 15,000원 · 무료배송 · 정가 <s>30,000원</s> (15,000원↓)<br/>'
        '💳 네이버페이 5% 적립 → 체감 <b>약 14,250원</b><br/><br/>'
        '👉 <a href="https://link.coupang.com/re/AFFSDP?lptag=AF3359372&amp;pageKey=123&amp;subid=hotdeal">'
        'https://link.coupang.com/re/AFFSDP?lptag=AF3359372&amp;pageKey=123&amp;subid=hotdeal</a><br/><br/>'
        '<i>이 게시물은 쿠팡 파트너스 활동의 일환으로, 이에 따른 일정액의 수수료를 제공받습니다.</i>'
        '</div><time datetime="2026-12-18T12:00:00+00:00"></time></div>'
        '<div class="tgme_widget_message " data-post="hotdeal419/998">'
        '<div class="tgme_widget_message_text js-message_text" dir="auto">'
        '🔥 쿠팡 실시간 핫딜<br/><br/>'
        '💰 <b>20,000원</b> · 무료배송<br/>'
        '📦 크리넥스 3겹 24롤 휴지<br/><br/>'
        '👉 <a href="https://link.coupang.com/re/AFFSDP?lptag=AF3359372&amp;pageKey=456&amp;subid=hotdeal">'
        'https://link.coupang.com/re/AFFSDP?lptag=AF3359372&amp;pageKey=456&amp;subid=hotdeal</a>'
        '</div><time datetime="2026-12-18T11:00:00+00:00"></time></div>'
    )
    deals = bs.parse_hotdeals(page, limit=3)
    check("2건 파싱", len(deals) == 2, str(len(deals)))
    # 채널 미리보기는 오래된 글 → 최신 글 순으로 뒤집히므로 [0] 이 평범한 딜
    d_plain, d_disc = deals[0], deals[1]
    check("할인 딜 제목", d_disc["title"] == "테스트 정수기 필터 3개", d_disc["title"])
    check("할인 딜 가격", d_disc["price"].startswith("15,000원 · 무료배송"), d_disc["price"])
    check("할인 딜 링크", "pageKey=123" in d_disc["url"] and d_disc["sponsored"] is True, d_disc["url"])
    check("일반 딜 제목", d_plain["title"] == "크리넥스 3겹 24롤 휴지", d_plain["title"])
    check("일반 딜 가격", d_plain["price"] == "20,000원 · 무료배송", d_plain["price"])
    check("일반 딜 링크", "pageKey=456" in d_plain["url"], d_plain["url"])


def test_build_site() -> None:
    print("[5] 사이트 빌드: 공정위 문구·제휴 링크·채널 브리지 출력")
    real_docs = bs.DOCS
    fake_deals = [{
        "id": "999",
        "title": "테스트 정수기 필터 3개",
        "price": "15,000원 · 무료배송",
        "url": "https://link.coupang.com/re/AFFSDP?lptag=AF3359372&pageKey=123&subid=hotdeal",
        "post_url": "https://t.me/hotdeal419/999",
        "sponsored": True,
        "published": "2026-12-18T12:00:00+00:00",
    }]
    orig_fetch = bs.fetch_hotdeals
    with tempfile.TemporaryDirectory() as tmp:
        bs.DOCS = Path(tmp) / "docs"
        bs.fetch_hotdeals = lambda: fake_deals  # type: ignore[assignment]
        try:
            bs.build()
        finally:
            bs.fetch_hotdeals = orig_fetch  # type: ignore[assignment]
            bs.DOCS = real_docs
        index = (Path(tmp) / "docs" / "index.html").read_text(encoding="utf-8")
        check("홈 생성", (Path(tmp) / "docs" / "index.html").exists())
        check("채널 브리지 링크", "https://t.me/hotdeal419" in index)
        check("미리보기 주소", "t.me/hotdeal419" in index)
        check("제휴 링크 lptag", "lptag=AF3359372" in index)
        check("공정위 문구(홈)", "쿠팡 파트너스" in index)
        check("sitemap 생성", (Path(tmp) / "docs" / "sitemap.xml").exists())
        check("feed 생성", (Path(tmp) / "docs" / "feed.xml").exists())
        posts = list((Path(tmp) / "docs" / "posts").glob("*/index.html"))
        check("모든 글 페이지 생성", len(posts) == len(list((ROOT / "content" / "posts").glob("*.md"))),
              f"{len(posts)}개")
        sample = posts[0].read_text(encoding="utf-8")
        check("글 페이지 제휴 링크", "lptag=AF3359372" in sample)
        check("글 페이지 공정위 문구", "쿠팡 파트너스" in sample)


def main() -> int:
    for fn in (test_topics_bank, test_pick_topic_priority, test_affiliate_and_bridge,
               test_parse_new_hotdeal_format, test_build_site):
        fn()
    print()
    if failures:
        print(f"실패 {len(failures)}건: {failures}")
        return 1
    print("전체 통과")
    return 0


if __name__ == "__main__":
    sys.exit(main())
