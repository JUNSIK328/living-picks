# 자취픽 — 자동 발행 생활용품 리뷰 블로그

1인 가구·자취생을 위한 **가성비 생활용품 가이드**를 매일 오전 9시에 자동으로 발행하는
GitHub Pages 정적 블로그입니다. Ruby/Jekyll 없이 파이썬 표준 라이브러리만으로 3초 안에 빌드됩니다.

- 사이트: https://junsik328.github.io/living-picks/
- 자동화: GitHub Actions (`.github/workflows/daily-blog.yml`) — 매일 09:00 KST + 수동 실행
- 글 생성: Google Gemini API (무료 티어) · 모델 폴백 `gemini-flash-lite-latest` → `gemini-3.6-flash` → `gemini-flash-latest`

## 구조

```
content/posts/        발행된 글 (마크다운 + 앞머리 메타)
content/pages/        소개·정책 같은 고정 페이지
data/topics_bank.json 주제 풀 (여기에 주제를 추가하면 자동으로 쓰입니다)
data/published_topics.json  발행 이력 (중복 주제 방지)
data/hotdeal_cache.json     핫딜봇 채널에서 읽은 최근 특가 캐시 (빌드가 자동 갱신)
scripts/generate_post.py    Gemini로 글 1편 생성
scripts/build_site.py       content → docs 정적 사이트 빌드
templates/base.html         공통 레이아웃
static/style.css            디자인 (모바일 우선, 다크모드 대응)
docs/                       빌드 결과 (GitHub Pages가 이 폴더를 배포)
```

## 로컬에서 확인하기

```bash
python3 scripts/build_site.py
python3 -m http.server 8000 --directory docs
# http://localhost:8000
```

글을 새로 만들려면:

```bash
export GEMINI_API_KEY="..."          # 본인 Gemini API 키
python3 scripts/generate_post.py                # 주제 자동 선택
python3 scripts/generate_post.py --topic "원룸 틈새 수납"   # 주제 지정
python3 scripts/generate_post.py --dry-run      # 파일 저장 없이 미리보기
python3 scripts/build_site.py
```

## 필요한 설정 (최초 1회)

1. **저장소 시크릿**: `Settings → Secrets and variables → Actions → New repository secret`
   이름 `GEMINI_API_KEY`, 값은 Gemini API 키. 코드·커밋에는 절대 넣지 않습니다.
2. **Pages 활성화**: `Settings → Pages → Build and deployment → Source: GitHub Actions`.
   (워크플로가 자동 활성화를 시도하지만, 실패하면 이 메뉴에서 직접 지정하세요.)
3. **Actions 권한**: `Settings → Actions → General → Workflow permissions`에서
   `Read and write permissions` 선택 (자동 커밋을 위해 필요).

## 수동 실행

- 저장소 → Actions → **매일 글 발행** → Run workflow (주제를 비우면 자동 선택)
- CLI: `gh workflow run daily-blog.yml -R JUNSIK328/living-picks`
- 수동 실행 권한이 없는 환경이라면 `.github/run-publish` 파일을 새로 만들어 한 줄 적고 푸시해도
  같은 워크플로가 한 번 돕니다(이 경로의 변경만 트리거로 잡습니다).

## 수익화 설정

`affiliate_config.json` 값만 채우면 다음 빌드부터 자동 적용됩니다.

```json
{
  "enabled": true,
  "coupang": {
    "lptag": "AF3359372",
    "subid": "livingpicks",
    "search_url_template": "https://www.coupang.com/np/search?q={query}",
    "partner_search_template": "https://link.coupang.com/re/AFFSRP?lptag={lptag}&pageKey={query}&subid={subid}",
    "partner_link_template": "https://link.coupang.com/a/{code}",
    "links": { "틈새 수납장": "AbCd1234" }
  },
  "disclosure": "이 포스팅은 쿠팡 파트너스 활동의 일환으로, 이에 따른 일정액의 수수료를 제공받습니다.",
  "adsense": { "client_id": "ca-pub-0000000000000000", "post_slot": "", "index_slot": "" }
}
```

- **링크가 만들어지는 순서**: ① `links`에 제품명 → 파트너스 숏링크 코드가 있으면 그 링크,
  ② 없으면 `lptag`를 붙인 검색 랜딩 링크(`AFFSRP`) — 파트너스 Open API 없이도 추적되는 링크,
  ③ `enabled`가 꺼져 있거나 `lptag`가 비면 추적 없는 일반 검색 링크.
  `lptag`는 쿠팡 파트너스 가입 시 받는 ID(`AF` + 숫자)이고, `subid`는 채널 구분용 값입니다
  (예: `livingpicks` — 파트너스 리포트에서 블로그 유입을 따로 볼 수 있습니다).
- `disclosure` 문구는 CTA 박스 하단과 사이트 하단에 자동 표시됩니다.
- `adsense.client_id`를 넣으면 모든 페이지 `<head>`에 AdSense 스크립트와 `ads.txt`가 생성되고,
  `post_slot`을 채우면 글 하단에 광고 유닛이 삽입됩니다.

## 핫딜봇 연동 (통합 수익 파이프라인)

빌드할 때 텔레그램 핫딜봇 채널(`@hotdeal419`)의 공개 미리보기(`https://t.me/s/hotdeal419`)를 읽어
첫 화면에 **실시간 쿠팡 특가 3건**을 붙입니다. 블로그 유입 → 채널 → 쿠팡 구매로 이어지는 동선입니다.

- 네트워크가 막히거나 채널이 비어 있으면 마지막 성공 목록(`data/hotdeal_cache.json`)을 그대로 씁니다.
  둘 다 없으면 이 영역만 빠지고 빌드는 정상 종료합니다(글 발행을 막지 않음).
- 채널 이름을 바꿨다면 `scripts/build_site.py`의 `HOTDEAL_CHANNEL`도 함께 고치세요.
- 핫딜봇 저장소는 비공개라서 봇의 JSON 피드를 직접 읽지 않고, 봇이 실제로 공개한 채널 글을 읽습니다.

## 문구·주제 바꾸기

- 사이트 이름·소개·작성자: `site.config.json`
- 글 생성 프롬프트(말투, 구성): `scripts/generate_post.py`의 `SYSTEM_PROMPT`, `USER_TEMPLATE`
- 주제: `data/topics_bank.json`
- 디자인: `static/style.css`

### 주제 우선순위 (2026-12-18 추가)

`data/topics_bank.json` 의 각 주제에는 `priority` 가 있습니다.

- **3** — 고전환 실전 아이템 11개: 스팀다리미, 멀티쿠커, 원룸 습기제거제, 원룸 방음템,
  케이블 선정리, 겨울 난방절약템, 주방 기름때 청소, 배수구 거름망, 보온 도시락통,
  소형 전자레인지, 암막·단열 커튼 (각 항목에 `intent` 구매 상황 문구 포함)
- **2** — 가습기·온풍기·멀티탭·핸디형 청소기·방음·습기 제거·책상 정리 등 실전 생활템 13개
- **1** — 나머지 기본 주제

`scripts/generate_post.py` 의 `pick_topic` 은 아직 안 쓴 주제 중 **가장 높은 우선순위**
안에서 날짜 시드로 하나를 골라 매일 다른 글이 나오게 합니다. 새 주제를 넣을 때는
`priority` 와 `intent`(선택)를 같이 적으면 됩니다.

## 자체 점검 (테스트)

```bash
python3 tests/test_pipeline.py     # 주제 우선순위·제휴 설정·핫딜 파싱·사이트 빌드
```

네트워크 없이 돌고, 공정위 문구·`AF3359372`·`t.me/s/hotdeal419` 브리지가
그대로 유지되는지도 확인합니다.
