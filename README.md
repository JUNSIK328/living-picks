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
    "search_url_template": "https://www.coupang.com/np/search?q={query}",
    "partner_link_template": "https://link.coupang.com/a/{code}",
    "links": { "틈새 수납장": "AbCd1234" }
  },
  "disclosure": "이 글은 쿠팡 파트너스 활동의 일환으로, 이에 따른 일정액의 수수료를 제공받습니다.",
  "adsense": { "client_id": "ca-pub-0000000000000000", "post_slot": "", "index_slot": "" }
}
```

- `links`에 제품명 → 쿠팡 파트너스 숏링크 코드를 매핑하면 그 제품은 제휴 링크로 연결되고,
  매핑이 없으면 쿠팡 검색 링크로 연결됩니다.
- `disclosure` 문구는 CTA 박스 하단에 자동 표시됩니다.
- `adsense.client_id`를 넣으면 모든 페이지 `<head>`에 AdSense 스크립트와 `ads.txt`가 생성되고,
  `post_slot`을 채우면 글 하단에 광고 유닛이 삽입됩니다.

## 문구·주제 바꾸기

- 사이트 이름·소개·작성자: `site.config.json`
- 글 생성 프롬프트(말투, 구성): `scripts/generate_post.py`의 `SYSTEM_PROMPT`, `USER_TEMPLATE`
- 주제: `data/topics_bank.json`
- 디자인: `static/style.css`
