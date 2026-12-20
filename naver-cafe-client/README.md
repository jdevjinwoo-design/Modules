# naver-cafe-client

내가 로그인한 네이버 계정의 쿠키를 써서 카페 안에서 검색하고, 검색 결과와 게시글 본문을 JSON으로 저장하는 파이썬 모듈입니다.

- 검색: `apis.cafe.naver.com/search/v2/cafes/{cafeId}/search/articles`
- 본문: `article.cafe.naver.com/gw/v4/cafes/{cafeId}/articles/{articleId}`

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

공통 옵션: `--cookie-source {auto,chrome,file,env}`, `--cookie-file 경로`, `--delay 초`(요청 간격, 기본값 1초)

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
| `client.get_article(cafe_id, article_id, art=)` | 제목·작성자·본문 텍스트·링크·이미지·댓글을 담은 dict |
| `client.get_articles(items)` | 검색 결과 전체의 본문 목록 (실패한 글은 `error`에 이유 기록) |
| `*_raw(...)` | 정리하지 않은 API 응답의 `result` |

## 사용 시 주의

- 네이버 이용약관은 자동화된 수집을 제한합니다. 내가 회원인 카페의 글을 개인적으로 읽는 정도로만 쓰고, 많은 페이지를 한꺼번에 긁지 마세요.
- 요청 간격(`--delay`)을 1초보다 줄이지 않는 편이 좋습니다. 짧은 시간에 요청이 몰리면 계정이 보호 조치를 받을 수 있습니다.
- 수집한 글에는 다른 회원의 닉네임과 글이 들어 있습니다. 결과 파일을 외부에 공개하지 마세요.
