"""네이버 카페 검색 결과와 게시글 본문을 내 로그인 세션으로 가져오는 모듈.

사용 예:
    from naver_cafe import NaverCafeClient, load_cookies

    client = NaverCafeClient(load_cookies())
    items = client.search_all(26898423, "관리", max_pages=2)
    client.save_json(items, "search.json")

    detail = client.get_article(items[0]["cafeId"], items[0]["articleId"], art=items[0]["art"])
    print(detail["text"])

CLI 사용법은 README.md를 보세요.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import random
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Iterable

import requests

SEARCH_URL = "https://apis.cafe.naver.com/search/v2/cafes/{cafe_id}/search/articles"
ARTICLE_URL = "https://article.cafe.naver.com/gw/v4/cafes/{cafe_id}/articles/{article_id}"
COMMENTS_URL = "https://article.cafe.naver.com/gw/v4/cafes/{cafe_id}/articles/{article_id}/comments/pages/{page}"

# 댓글 페이지를 끝없이 넘기는 일을 막는 안전장치입니다.
MAX_COMMENT_PAGES = 100

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36"
)

KST = timezone(timedelta(hours=9))

# 로그인 판정에 쓰는 쿠키. 이 두 개가 없으면 비로그인 상태로 요청이 나갑니다.
LOGIN_COOKIES = ("NID_AUT", "NID_SES")


# ---------------------------------------------------------------------------
# 쿠키 불러오기
# ---------------------------------------------------------------------------

class CookieLoadError(RuntimeError):
    pass


def parse_cookie_text(text: str) -> dict[str, str]:
    """개발자 도구에서 복사한 쿠키 문자열을 dict로 바꿉니다.

    두 형식을 모두 받습니다.
      - 한 줄짜리 헤더 값:  "NID_AUT=...; NID_SES=...; NNB=..."
      - HTTP/2 요청에서 복사한 여러 줄:  "cookie: NID_AUT=..." (줄마다 하나)
    """
    cookies: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.lower().startswith("cookie:"):
            line = line[len("cookie:"):].strip()
        for part in line.split(";"):
            part = part.strip()
            if "=" not in part:
                continue
            name, value = part.split("=", 1)
            cookies[name.strip()] = value.strip()
    return cookies


def _load_from_chrome() -> dict[str, str]:
    """크롬 프로필에서 .naver.com 쿠키를 직접 읽습니다.

    rookiepy를 먼저 쓰고, 없으면 browser_cookie3을 씁니다.
    Windows용 크롬 127 이상은 쿠키를 App-Bound Encryption으로 암호화하기 때문에
    두 라이브러리 모두 복호화에 실패할 수 있습니다. 그때는 쿠키 파일 방식을 쓰세요.
    """
    errors: list[str] = []

    try:
        import rookiepy  # type: ignore

        raw = rookiepy.chrome(["naver.com"])
        cookies = {c["name"]: c["value"] for c in raw if c.get("value")}
        if cookies:
            return cookies
        errors.append("rookiepy: 쿠키를 하나도 읽지 못했습니다")
    except ImportError:
        errors.append("rookiepy: 설치되어 있지 않습니다")
    except Exception as exc:  # 라이브러리마다 예외 종류가 다릅니다
        errors.append(f"rookiepy: {exc}")

    try:
        import browser_cookie3  # type: ignore

        jar = browser_cookie3.chrome(domain_name="naver.com")
        cookies = {c.name: c.value for c in jar if c.value}
        if cookies:
            return cookies
        errors.append("browser_cookie3: 쿠키를 하나도 읽지 못했습니다")
    except ImportError:
        errors.append("browser_cookie3: 설치되어 있지 않습니다")
    except Exception as exc:
        errors.append(f"browser_cookie3: {exc}")

    raise CookieLoadError("크롬에서 쿠키를 읽지 못했습니다.\n  " + "\n  ".join(errors))


def load_cookies(source: str = "auto", cookie_file: str | os.PathLike | None = None) -> dict[str, str]:
    """네이버 쿠키를 불러옵니다.

    source:
      "chrome" - 크롬 프로필에서 읽습니다.
      "file"   - cookie_file(기본값 cookie.txt)에서 읽습니다.
      "env"    - 환경변수 NAVER_COOKIE에서 읽습니다.
      "auto"   - env → file → chrome 순서로 시도합니다.
    """
    cookie_path = Path(cookie_file) if cookie_file else Path(__file__).with_name("cookie.txt")

    def from_env() -> dict[str, str]:
        value = os.environ.get("NAVER_COOKIE", "")
        if not value:
            raise CookieLoadError("환경변수 NAVER_COOKIE가 비어 있습니다")
        return parse_cookie_text(value)

    def from_file() -> dict[str, str]:
        if not cookie_path.exists():
            raise CookieLoadError(f"쿠키 파일이 없습니다: {cookie_path}")
        return parse_cookie_text(cookie_path.read_text(encoding="utf-8"))

    loaders = {"env": [from_env], "file": [from_file], "chrome": [_load_from_chrome]}
    loaders["auto"] = [from_env, from_file, _load_from_chrome]
    if source not in loaders:
        raise ValueError(f"알 수 없는 source: {source}")

    errors: list[str] = []
    for loader in loaders[source]:
        try:
            cookies = loader()
        except CookieLoadError as exc:
            errors.append(str(exc))
            continue
        missing = [name for name in LOGIN_COOKIES if name not in cookies]
        if missing:
            print(f"[경고] 로그인 쿠키 {', '.join(missing)}가 없습니다. 비로그인 상태로 요청합니다.",
                  file=sys.stderr)
        return cookies

    raise CookieLoadError("쿠키를 불러오지 못했습니다.\n" + "\n".join(errors))


# ---------------------------------------------------------------------------
# HTML → 텍스트
# ---------------------------------------------------------------------------

class _SmartEditorTextParser(HTMLParser):
    """스마트에디터 ONE 본문에서 문단 텍스트와 링크를 뽑습니다."""

    BLOCK_TAGS = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "blockquote"}
    SKIP_TAGS = {"script", "style"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._skip_depth = 0
        self.links: list[str] = []
        self.images: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr = dict(attrs)
        if tag in self.SKIP_TAGS:
            self._skip_depth += 1
        elif tag == "a" and attr.get("href"):
            self.links.append(attr["href"])
        elif tag == "img":
            src = attr.get("data-lazy-src") or attr.get("src")
            if src:
                self.images.append(src)
        if tag in self.BLOCK_TAGS:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.SKIP_TAGS and self._skip_depth:
            self._skip_depth -= 1
        if tag in self.BLOCK_TAGS:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip_depth:
            self._parts.append(data)

    def text(self) -> str:
        raw = "".join(self._parts)
        lines = [re.sub(r"[ \t\u00a0]+", " ", line).strip() for line in raw.splitlines()]
        return "\n".join(line for line in lines if line)


def html_to_text(content_html: str) -> tuple[str, list[str], list[str]]:
    """본문 HTML을 (텍스트, 링크 목록, 이미지 목록)으로 바꿉니다."""
    parser = _SmartEditorTextParser()
    parser.feed(content_html or "")
    parser.close()
    return parser.text(), _dedupe(parser.links), _dedupe(parser.images)


def strip_tags(value: str) -> str:
    """검색 결과의 <b> 강조 태그를 지우고 HTML 엔티티를 풉니다."""
    return html.unescape(re.sub(r"<[^>]+>", "", value or ""))


def _dedupe(values: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(values))


def _check_range(name: str, value: tuple[float, float]) -> tuple[float, float]:
    low, high = value
    if low < 0 or high < low:
        raise ValueError(f"{name}는 0 이상이고 (최소, 최대) 순서여야 합니다: {value}")
    return float(low), float(high)


def _ms_to_kst(ms: int | None) -> str | None:
    if not ms:
        return None
    return datetime.fromtimestamp(ms / 1000, KST).isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# 클라이언트
# ---------------------------------------------------------------------------

class NaverCafeError(RuntimeError):
    def __init__(self, message: str, status: int | None = None, body: Any = None) -> None:
        super().__init__(message)
        self.status = status
        self.body = body


class NaverCafeClient:
    """내 로그인 쿠키로 카페 검색 API와 게시글 API를 호출합니다."""

    def __init__(
        self,
        cookies: dict[str, str],
        *,
        delay: tuple[float, float] = (2.0, 6.0),
        batch_size: int = 30,
        batch_pause: tuple[float, float] = (120.0, 180.0),
        timeout: float = 15.0,
        user_agent: str = DEFAULT_USER_AGENT,
        verbose: bool = True,
    ) -> None:
        """
        delay:       요청 사이 대기 시간 범위(초). 요청마다 이 범위에서 랜덤하게 고릅니다.
        batch_size:  게시글을 이만큼 조회할 때마다 한 번 길게 쉽니다. 0이면 쉬지 않습니다.
        batch_pause: 묶음 사이 대기 시간 범위(초). 기본값은 2~3분입니다.
        """
        self.delay = _check_range("delay", delay)
        self.batch_pause = _check_range("batch_pause", batch_pause)
        if batch_size < 0:
            raise ValueError("batch_size는 0 이상이어야 합니다")
        self.batch_size = batch_size
        self.timeout = timeout
        self.verbose = verbose
        self._last_request = 0.0
        self._articles_in_batch = 0
        self.session = requests.Session()
        for name, value in cookies.items():
            self.session.cookies.set(name, value, domain=".naver.com", path="/")
        self.session.headers.update({
            "user-agent": user_agent,
            "accept": "application/json, text/plain, */*",
            "accept-language": "ko,ko-KR;q=0.9,en-US;q=0.8,en;q=0.7",
            "origin": "https://cafe.naver.com",
            "x-cafe-product": "pc",
        })

    # -- 내부 -----------------------------------------------------------------

    def _log(self, message: str) -> None:
        if self.verbose:
            print(message, file=sys.stderr, flush=True)

    def _sleep(self, seconds: float) -> None:
        time.sleep(seconds)

    def _wait_between_requests(self) -> None:
        # 요청마다 간격을 랜덤하게 정합니다. 직전 요청 이후 이미 지난 시간은 빼고 기다립니다.
        if not self._last_request:
            return
        target = random.uniform(*self.delay)
        wait = target - (time.monotonic() - self._last_request)
        if wait > 0:
            self._sleep(wait)

    def _count_article_request(self) -> None:
        # 게시글을 batch_size개 조회했으면 다음 글을 열기 전에 길게 쉽니다.
        if self.batch_size and self._articles_in_batch >= self.batch_size:
            pause = random.uniform(*self.batch_pause)
            self._log(f"[대기] 게시글 {self._articles_in_batch}개를 조회했습니다. {pause:.0f}초 쉬고 이어서 조회합니다.")
            self._sleep(pause)
            self._articles_in_batch = 0
            self._last_request = time.monotonic()
        self._articles_in_batch += 1

    def _get(self, url: str, params: dict[str, Any], referer: str) -> dict[str, Any]:
        self._wait_between_requests()
        try:
            resp = self.session.get(url, params=params, headers={"referer": referer}, timeout=self.timeout)
        finally:
            self._last_request = time.monotonic()

        try:
            body = resp.json()
        except ValueError:
            body = resp.text[:500]

        if resp.status_code != 200:
            raise NaverCafeError(f"HTTP {resp.status_code}: {url}", resp.status_code, body)
        if not isinstance(body, dict) or "result" not in body:
            raise NaverCafeError(f"예상과 다른 응답입니다: {url}", resp.status_code, body)
        return body["result"]

    # -- 검색 -----------------------------------------------------------------

    def search_articles_raw(
        self,
        cafe_id: int,
        query: str,
        *,
        page: int = 1,
        per_page: int = 15,
        menu_id: int = 0,
    ) -> dict[str, Any]:
        """검색 API 응답의 result를 그대로 돌려줍니다."""
        params = {
            "query": query,
            "perPage": per_page,
            "page": page,
            "menuId": menu_id,
            "views": "MEMBER_LEVEL,COUNT,SALE_INFO,CAFE_MENU",
        }
        referer = (
            f"https://cafe.naver.com/f-e/cafes/{cafe_id}/menus/{menu_id}"
            f"?q={requests.utils.quote(query)}&t={int(time.time() * 1000)}"
        )
        return self._get(SEARCH_URL.format(cafe_id=cafe_id), params, referer)

    def search_articles(self, cafe_id: int, query: str, **kwargs: Any) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """검색 결과 한 페이지를 (정리된 글 목록, pageInfo)로 돌려줍니다."""
        result = self.search_articles_raw(cafe_id, query, **kwargs)
        items = [
            simplify_search_item(entry["item"])
            for entry in result.get("articleList", [])
            if entry.get("type") == "ARTICLE" and "item" in entry
        ]
        return items, result.get("pageInfo", {})

    def search_all(
        self,
        cafe_id: int,
        query: str,
        *,
        max_pages: int = 1,
        per_page: int = 15,
        menu_id: int = 0,
    ) -> list[dict[str, Any]]:
        """여러 페이지를 차례로 가져와 하나의 목록으로 합칩니다."""
        collected: list[dict[str, Any]] = []
        for page in range(1, max_pages + 1):
            items, page_info = self.search_articles(
                cafe_id, query, page=page, per_page=per_page, menu_id=menu_id
            )
            collected.extend(items)
            total = page_info.get("totalArticleCount", 0)
            if not items or page * per_page >= total:
                break
        return collected

    # -- 게시글 -----------------------------------------------------------------

    def get_article_raw(self, cafe_id: int, article_id: int, *, art: str | None = None, query: str = "") -> dict[str, Any]:
        """게시글 API 응답의 result를 그대로 돌려줍니다.

        art는 검색 결과의 각 글에 붙어 오는 토큰입니다. 없어도 요청은 보내지만,
        서버가 검색 경유 요청이 아니라고 보고 다르게 응답할 수 있습니다.
        """
        params: dict[str, Any] = {"query": query, "useCafeId": "true", "requestFrom": "A"}
        if art:
            params["art"] = art
        referer = f"https://cafe.naver.com/ca-fe/cafes/{cafe_id}/articles/{article_id}"
        self._count_article_request()
        return self._get(ARTICLE_URL.format(cafe_id=cafe_id, article_id=article_id), params, referer)

    def get_article(
        self,
        cafe_id: int,
        article_id: int,
        *,
        art: str | None = None,
        query: str = "",
        include_comments: bool = True,
    ) -> dict[str, Any]:
        """게시글 하나를 정리된 dict로 돌려줍니다.

        본문은 text 필드에 텍스트로 들어갑니다. include_comments가 True이고 댓글이 있으면
        댓글 API로 모든 페이지의 댓글을 받아 comments 필드에 넣습니다.
        """
        detail = simplify_article(self.get_article_raw(cafe_id, article_id, art=art, query=query))
        if include_comments and detail.get("commentCount"):
            detail["comments"] = self.get_comments(cafe_id, article_id)
        return detail

    # -- 댓글 -----------------------------------------------------------------

    def get_comments_page_raw(self, cafe_id: int, article_id: int, page: int = 1, *, order: str = "asc") -> dict[str, Any]:
        """댓글 API 응답 한 페이지의 result를 그대로 돌려줍니다. order는 asc(등록순) 또는 desc입니다."""
        params = {"requestFrom": "A", "orderBy": order}
        referer = f"https://cafe.naver.com/ca-fe/cafes/{cafe_id}/articles/{article_id}"
        url = COMMENTS_URL.format(cafe_id=cafe_id, article_id=article_id, page=page)
        return self._get(url, params, referer)

    def get_comments(self, cafe_id: int, article_id: int, *, order: str = "asc") -> list[dict[str, Any]]:
        """글 하나의 댓글을 마지막 페이지까지 모두 가져옵니다."""
        comments: list[dict[str, Any]] = []
        seen: set[Any] = set()
        for page in range(1, MAX_COMMENT_PAGES + 1):
            result = self.get_comments_page_raw(cafe_id, article_id, page, order=order)
            items = (result.get("comments") or {}).get("items", [])
            for raw in items:
                if raw.get("id") in seen:
                    continue
                seen.add(raw.get("id"))
                comments.append(simplify_comment(raw))
            if not result.get("hasNext") or not items:
                break
            self._log(f"        댓글 {page + 1}페이지를 이어서 가져옵니다")
        return comments

    def get_articles(self, search_items: Iterable[dict[str, Any]], *, include_comments: bool = True) -> list[dict[str, Any]]:
        """검색 결과 목록의 글을 모두 상세 조회합니다. 실패한 글은 error 필드에 이유를 적습니다."""
        items = list(search_items)
        details: list[dict[str, Any]] = []
        for index, item in enumerate(items, 1):
            self._log(f"[조회] {index}/{len(items)}  글 {item['articleId']}")
            try:
                details.append(self.get_article(item["cafeId"], item["articleId"], art=item.get("art"),
                                                include_comments=include_comments))
            except NaverCafeError as exc:
                details.append({
                    "cafeId": item["cafeId"],
                    "articleId": item["articleId"],
                    "error": str(exc),
                    "status": exc.status,
                })
        return details

    # -- 저장 -----------------------------------------------------------------

    @staticmethod
    def save_json(data: Any, path: str | os.PathLike) -> Path:
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return out


# ---------------------------------------------------------------------------
# 응답 정리
# ---------------------------------------------------------------------------

def simplify_search_item(item: dict[str, Any]) -> dict[str, Any]:
    writer = item.get("writerInfo", {})
    return {
        "cafeId": item.get("cafeId"),
        "menuId": item.get("menuId"),
        "articleId": item.get("articleId"),
        "subject": strip_tags(item.get("subject", "")),
        "summary": strip_tags(item.get("summary", "")),
        "addDate": item.get("addDate"),
        "readCount": item.get("readCount"),
        "commentCount": item.get("commentCount"),
        "likeCount": item.get("likeCount"),
        "imageAttachCount": item.get("imageAttachCount"),
        "cafeMenuReadLevel": item.get("cafeMenuReadLevel"),
        "writer": {
            "nickname": writer.get("nickname"),
            "memberKey": writer.get("memberKey"),
            "memberLevel": writer.get("memberLevel"),
            "memberLevelName": writer.get("memberLevelName"),
            "staff": writer.get("staff"),
            "manager": writer.get("manager"),
        },
        "url": f"https://cafe.naver.com/ca-fe/cafes/{item.get('cafeId')}/articles/{item.get('articleId')}",
        "art": item.get("art"),
    }


def simplify_comment(c: dict[str, Any]) -> dict[str, Any]:
    writer = c.get("writer") or {}
    comment_id, ref_id = c.get("id"), c.get("refId")
    return {
        "id": comment_id,
        # refId가 자기 id와 다르면 다른 댓글에 단 답글로 보고, 원래 댓글 id를 적습니다.
        "replyTo": ref_id if ref_id and ref_id != comment_id else None,
        "nickname": writer.get("nick"),
        "memberKey": writer.get("memberKey"),
        "memberLevel": c.get("memberLevel"),
        "memberLevelName": c.get("memberLevelName"),
        "content": c.get("content"),
        "date": _ms_to_kst(c.get("updateDate")),
        "isArticleWriter": c.get("isArticleWriter"),
        "isDeleted": c.get("isDeleted"),
        "bestComment": c.get("bestComment"),
    }


def simplify_article(result: dict[str, Any]) -> dict[str, Any]:
    article = result.get("article", {})
    writer = article.get("writer", {})
    menu = article.get("menu", {})
    text, links, images = html_to_text(article.get("contentHtml", ""))

    # 본문 API에 댓글이 들어 있으면 일단 담아 둡니다. get_article()이 댓글 API 결과로 바꿉니다.
    comments = [simplify_comment(c) for c in (result.get("comments") or {}).get("items", [])]

    return {
        "cafeId": result.get("cafeId"),
        "articleId": article.get("id"),
        "menu": {"id": menu.get("id"), "name": menu.get("name")},
        "subject": article.get("subject"),
        "writeDate": _ms_to_kst(article.get("writeDate")),
        "readCount": article.get("readCount"),
        "commentCount": article.get("commentCount"),
        "writer": {
            "nickname": writer.get("nick"),
            "memberKey": writer.get("memberKey"),
            "memberLevel": writer.get("memberLevel"),
            "memberLevelName": writer.get("memberLevelName"),
            "currentPopularMember": writer.get("currentPopularMember"),
        },
        "text": text,
        "links": links,
        "images": images,
        "tags": result.get("tags", []),
        "comments": comments,
        "url": f"https://cafe.naver.com/ca-fe/cafes/{result.get('cafeId')}/articles/{article.get('id')}",
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _build_client(args: argparse.Namespace) -> NaverCafeClient:
    cookies = load_cookies(args.cookie_source, args.cookie_file)
    return NaverCafeClient(
        cookies,
        delay=(args.delay_min, args.delay_max),
        batch_size=args.batch_size,
        batch_pause=(args.batch_pause_min, args.batch_pause_max),
    )


def _cmd_search(args: argparse.Namespace) -> None:
    client = _build_client(args)
    items = client.search_all(args.cafe_id, args.query, max_pages=args.pages, per_page=args.per_page,
                              menu_id=args.menu_id)
    out = client.save_json(items, args.out)
    print(f"검색 결과 {len(items)}건을 저장했습니다: {out}")
    for i, item in enumerate(items):
        print(f"[{i:>3}] {item['articleId']}  {item['addDate']}  {item['subject']}  - {item['writer']['nickname']}")

    if args.with_detail:
        details = client.get_articles(items, include_comments=not args.no_comments)
        detail_out = client.save_json(details, args.detail_out)
        print(f"게시글 {len(details)}건의 본문을 저장했습니다: {detail_out}")


def _cmd_article(args: argparse.Namespace) -> None:
    cafe_id, article_id, art = args.cafe_id, args.article_id, args.art

    if args.from_search:
        items = json.loads(Path(args.from_search).read_text(encoding="utf-8"))
        if args.index is not None:
            item = items[args.index]
        else:
            item = next((x for x in items if x["articleId"] == article_id), None)
            if item is None:
                raise SystemExit(f"{args.from_search}에 articleId {article_id}가 없습니다")
        cafe_id, article_id, art = item["cafeId"], item["articleId"], item.get("art")

    if cafe_id is None or article_id is None:
        raise SystemExit("--cafe-id와 --article-id를 주거나, --from-search와 --index를 주세요")

    client = _build_client(args)
    detail = client.get_article(cafe_id, article_id, art=art, include_comments=not args.no_comments)
    if args.out:
        print(f"저장했습니다: {client.save_json(detail, args.out)}")
    else:
        print(json.dumps(detail, ensure_ascii=False, indent=2))


def _ask(prompt: str, default: str | None = None) -> str:
    suffix = f" [{default}]" if default else ""
    while True:
        value = input(f"{prompt}{suffix}: ").strip()
        if value:
            return value
        if default is not None:
            return default
        print("  값을 입력해 주세요.")


def _parse_cafe_id(value: str) -> int | None:
    """카페 번호나 카페 주소(…/cafes/26898423/…)에서 카페 번호를 꺼냅니다."""
    match = re.search(r"cafes/(\d+)", value) or re.fullmatch(r"\s*(\d+)\s*", value)
    return int(match.group(1)) if match else None


def _cmd_menu(args: argparse.Namespace) -> None:
    """질문에 답하면서 검색과 본문 저장을 진행하는 대화형 모드입니다."""
    print("=" * 60)
    print(" 네이버 카페 글 수집 프로그램")
    print("=" * 60)
    client = _build_client(args)

    last_cafe = ""
    while True:
        print()
        cafe_id = None
        while cafe_id is None:
            cafe_id = _parse_cafe_id(_ask("카페 번호 또는 카페 주소", last_cafe or None))
            if cafe_id is None:
                print("  카페 번호를 찾지 못했습니다. 주소창의 cafes/ 뒤 숫자를 넣어 주세요.")
        last_cafe = str(cafe_id)

        query = _ask("검색어")
        pages_text = _ask("몇 페이지까지 가져올까요? (1페이지 = 15개)", "1")
        pages = int(pages_text) if pages_text.isdigit() and int(pages_text) > 0 else 1
        with_detail = _ask("글 본문도 모두 저장할까요? (y/n)", "y").lower().startswith("y")
        with_comments = with_detail and _ask("댓글도 함께 저장할까요? (y/n)", "y").lower().startswith("y")

        stamp = datetime.now(KST).strftime("%Y%m%d_%H%M%S")
        safe_query = re.sub(r'[\\/:*?"<>|\s]+', "_", query)[:40]
        out_dir = Path("결과") / f"{stamp}_{safe_query}"

        print(f"\n검색 중입니다: '{query}' ({pages}페이지)")
        items = client.search_all(cafe_id, query, max_pages=pages)
        client.save_json(items, out_dir / "search.json")
        print(f"글 {len(items)}개를 찾았습니다.")
        for i, item in enumerate(items):
            print(f"  [{i:>3}] {item['addDate'][:10]}  {item['subject']}  - {item['writer']['nickname']}")

        if with_detail and items:
            minutes = len(items) * 4 / 60 + (len(items) - 1) // max(client.batch_size or len(items), 1) * 2.5
            print(f"\n본문을 저장합니다. 예상 소요 시간은 약 {max(minutes, 1):.0f}분입니다. 창을 닫지 마세요.")
            details = client.get_articles(items, include_comments=with_comments)
            client.save_json(details, out_dir / "articles.json")
            failed = sum(1 for d in details if "error" in d)
            if failed:
                print(f"  {failed}개 글은 가져오지 못했습니다. articles.json의 error 항목을 확인하세요.")

        print(f"\n저장한 폴더: {out_dir.resolve()}")
        if not _ask("다른 검색어로 계속할까요? (y/n)", "n").lower().startswith("y"):
            break


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="네이버 카페 검색·게시글 조회 (내 로그인 세션 사용)")
    parser.add_argument("--cookie-source", choices=["auto", "chrome", "file", "env"], default="auto",
                        help="쿠키를 어디서 읽을지 고릅니다 (기본값 auto: env → file → chrome)")
    parser.add_argument("--cookie-file", help="쿠키 파일 경로 (기본값: 이 스크립트 옆의 cookie.txt)")
    parser.add_argument("--delay-min", type=float, default=2.0, help="요청 사이 최소 대기(초), 기본값 2")
    parser.add_argument("--delay-max", type=float, default=6.0, help="요청 사이 최대 대기(초), 기본값 6")
    parser.add_argument("--batch-size", type=int, default=30,
                        help="게시글을 이만큼 조회할 때마다 길게 쉽니다. 0이면 쉬지 않습니다 (기본값 30)")
    parser.add_argument("--batch-pause-min", type=float, default=120.0, help="묶음 사이 최소 대기(초), 기본값 120")
    parser.add_argument("--batch-pause-max", type=float, default=180.0, help="묶음 사이 최대 대기(초), 기본값 180")
    sub = parser.add_subparsers(dest="command", required=True)

    p_search = sub.add_parser("search", help="카페 안에서 검색하고 결과를 JSON으로 저장합니다")
    p_search.add_argument("cafe_id", type=int)
    p_search.add_argument("query")
    p_search.add_argument("--pages", type=int, default=1, help="가져올 페이지 수 (기본값 1)")
    p_search.add_argument("--per-page", type=int, default=15)
    p_search.add_argument("--menu-id", type=int, default=0, help="게시판 ID, 0이면 전체 (기본값 0)")
    p_search.add_argument("--out", default="search.json")
    p_search.add_argument("--with-detail", action="store_true", help="검색된 글의 본문도 모두 가져옵니다")
    p_search.add_argument("--detail-out", default="articles.json")
    p_search.add_argument("--no-comments", action="store_true", help="본문만 저장하고 댓글은 가져오지 않습니다")
    p_search.set_defaults(func=_cmd_search)

    p_article = sub.add_parser("article", help="게시글 하나의 본문을 가져옵니다")
    p_article.add_argument("--cafe-id", type=int)
    p_article.add_argument("--article-id", type=int)
    p_article.add_argument("--art", help="검색 결과에서 받은 art 토큰")
    p_article.add_argument("--from-search", help="search 명령이 저장한 JSON 파일")
    p_article.add_argument("--index", type=int, help="--from-search 파일 안에서 몇 번째 글인지 (0부터)")
    p_article.add_argument("--out", help="저장할 파일. 생략하면 화면에 출력합니다")
    p_article.add_argument("--no-comments", action="store_true", help="댓글은 가져오지 않습니다")
    p_article.set_defaults(func=_cmd_article)

    p_menu = sub.add_parser("menu", help="질문에 답하면서 진행하는 대화형 모드 (실행하기.bat이 이 모드를 엽니다)")
    p_menu.set_defaults(func=_cmd_menu)

    args = parser.parse_args(argv)
    try:
        args.func(args)
    except KeyboardInterrupt:
        raise SystemExit("\n중단했습니다.")
    except CookieLoadError as exc:
        raise SystemExit(f"[쿠키 오류] {exc}")
    except NaverCafeError as exc:
        detail = json.dumps(exc.body, ensure_ascii=False)[:500] if exc.body is not None else ""
        raise SystemExit(f"[요청 오류] {exc}\n{detail}")


if __name__ == "__main__":
    main()
