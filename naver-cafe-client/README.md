# naver-cafe-client

내가 로그인한 네이버 계정의 쿠키를 써서 카페 안에서 검색하고, 검색 결과와 게시글 본문을 JSON으로 저장하는 파이썬 모듈입니다.

- 검색: `apis.cafe.naver.com/search/v2/cafes/{cafeId}/search/articles`
- 본문: `article.cafe.naver.com/gw/v4/cafes/{cafeId}/articles/{articleId}`
- 댓글: `article.cafe.naver.com/gw/v4/cafes/{cafeId}/articles/{articleId}/comments/pages/{page}?requestFrom=A&orderBy=asc` (`hasNext`가 false가 될 때까지 페이지를 넘깁니다)

두 API 모두 네이버가 공개 문서를 내지 않은 내부 API입니다. 네이버가 API를 바꾸면 이 코드도 고쳐야 합니다.

## 설치

```bash
pip install -r requirements.txt
```

## 쿠키 준비

이 모듈은 쿠키를 세 군데에서 읽을 수 있습니다. `--cookie-source auto`(기본값)는 환경변수 → 파일 → 크롬 순서로 시도합니다.

| 방식 | 방법 |
|---|---|
| `file` | 크롬 개발자 도구(F12) → Network 탭 → 카페 요청 하나 선택 → Request Headers의 `cookie` 값을 복사해서 이 폴더의 `cookie.txt`에 붙여 넣습니다. `cookie: ...`가 여러 줄인 형식도 그대로 붙여 넣으면 됩니다. |
| `env` | 환경변수 `NAVER_COOKIE`에 같은 문자열을 넣습니다. |
| `chrome` | `rookiepy` 또는 `browser_cookie3`로 크롬 프로필에서 직접 읽습니다. |

`chrome` 방식은 Windows에서 실패할 수 있습니다. 크롬 127부터 Windows용 크롬이 쿠키를 App-Bound Encryption으로 암호화하기 때문입니다.
(https://security.googleblog.com/2024/07/improving-security-of-chrome-cookies-on.html)
실패하면 `file` 방식을 쓰세요.

`cookie.txt`에는 로그인 세션(`NID_AUT`, `NID_SES`)이 들어갑니다. 이 파일은 `.gitignore`에 들어 있으니 다른 사람과 공유하지 마세요.

## 더블클릭으로 쓰기 (Windows)

`1_설치하기.bat`으로 패키지를 설치하고, `2_실행하기.bat`을 실행하면 질문에 답하면서 진행하는 대화형 모드(`python naver_cafe.py menu`)가 열립니다. 결과는 `결과/날짜_시각_검색어/` 폴더에 저장됩니다. 비실무자용 안내는 `사용설명서.md`를 보세요.

## 명령줄 사용법

검색 결과를 `search.json`으로 저장합니다.

```bash
python naver_cafe.py search 26898423 관리 --pages 2
```

검색된 글의 본문까지 모두 `articles.json`으로 저장합니다.

```bash
python naver_cafe.py search 26898423 관리 --with-detail
```

`search.json`의 0번째 글 본문만 가져옵니다.

```bash
python naver_cafe.py article --from-search search.json --index 0
```

글 번호로 바로 가져옵니다. 이때는 `art` 토큰이 없습니다.

```bash
python naver_cafe.py article --cafe-id 26898423 --article-id 269190
```

공통 옵션: `--cookie-source {auto,chrome,file,env}`, `--cookie-file 경로`

## 요청 간격

프로그램은 사람이 글을 하나씩 열어 보는 속도에 맞춰 요청을 보냅니다.

- 검색 페이지와 게시글을 하나 조회할 때마다 **2~6초 사이에서 랜덤하게** 고른 시간만큼 기다립니다.
- 게시글을 **30개** 조회할 때마다 **2~3분 사이에서 랜덤하게** 고른 시간만큼 쉬고 나서 다음 묶음을 조회합니다.
- 대기 중에는 화면에 `[대기] ... 초 쉬고 이어서 조회합니다.`가 표시됩니다.

| 옵션 | 기본값 | 의미 |
|---|---|---|
| `--delay-min`, `--delay-max` | 2, 6 | 요청 사이 대기 시간 범위(초) |
| `--batch-size` | 30 | 게시글을 이만큼 조회할 때마다 길게 쉽니다. 0이면 쉬지 않습니다 |
| `--batch-pause-min`, `--batch-pause-max` | 120, 180 | 묶음 사이 대기 시간 범위(초) |

예를 들어 글 100개를 조회하면 30개, 60개, 90개를 조회한 뒤 한 번씩 쉬므로 전체 시간이 대략 10~15분 걸립니다.

파이썬에서는 같은 값을 생성자에 넘깁니다.

```python
client = NaverCafeClient(cookies, delay=(2, 6), batch_size=30, batch_pause=(120, 180))
```

## 파이썬에서 함수로 쓰기

```python
from naver_cafe import NaverCafeClient, load_cookies

client = NaverCafeClient(load_cookies("file"))

items = client.search_all(26898423, "관리", max_pages=2)   # 검색 결과 목록
client.save_json(items, "search.json")

first = items[0]
detail = client.get_article(first["cafeId"], first["articleId"], art=first["art"])
print(detail["subject"])
print(detail["text"])        # 본문 텍스트
print(detail["links"])       # 본문 안 링크

details = client.get_articles(items)                         # 검색된 글 전부
client.save_json(details, "articles.json")
```

| 함수 | 돌려주는 값 |
|---|---|
| `load_cookies(source, cookie_file)` | 쿠키 dict |
| `client.search_articles(cafe_id, query, page=, per_page=, menu_id=)` | (정리된 글 목록, pageInfo) |
| `client.search_all(cafe_id, query, max_pages=)` | 여러 페이지를 합친 글 목록 |
| `client.get_article(cafe_id, article_id, art=, include_comments=True)` | 제목·작성자·본문 텍스트·링크·이미지·댓글을 담은 dict. 댓글이 있으면 댓글 API로 모든 페이지를 가져옵니다 |
| `client.get_articles(items, include_comments=True)` | 검색 결과 전체의 본문 목록 (실패한 글은 `error`에 이유 기록) |
| `client.get_comments(cafe_id, article_id)` | 글 하나의 댓글 전체 (모든 페이지) |
| `*_raw(...)` | 정리하지 않은 API 응답의 `result` |

## 사용 시 주의

- 네이버 이용약관은 자동화된 수집을 제한합니다. 내가 회원인 카페의 글을 개인적으로 읽는 정도로만 쓰고, 많은 페이지를 한꺼번에 긁지 마세요.
- 요청 간격을 기본값보다 줄이지 않는 편이 좋습니다. 짧은 시간에 요청이 몰리면 계정이 보호 조치를 받을 수 있습니다.
- 수집한 글에는 다른 회원의 닉네임과 글이 들어 있습니다. 결과 파일을 외부에 공개하지 마세요.
