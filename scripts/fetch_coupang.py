#!/usr/bin/env python3
"""쿠팡 파트너스 공식 Open API → coupang_live.json 실시간 갱신 스크립트.

규칙
- 자격증명(COUPANG_ACCESS_KEY / COUPANG_SECRET_KEY)은 환경변수에서만 읽는다.
  키 값을 파일·로그·에러 메시지·커밋에 절대 쓰지 않는다 (GitHub Actions Secrets 전용).
- goldbox 전체 + bestcategories 5개 카테고리(각 limit=10)를 가져온다.
- 모든 요청이 성공하고 검증을 통과한 경우에만 출력 파일을 원자적으로 교체한다.
  실패하면 기존 coupang_live.json 을 그대로 둔다 (깨진 채로 덮어쓰지 않음).
- 저장 직전에 access key / secret key 원문이 출력 JSON 안에 없는지 검증한다.
- 리조트·숙박·입장권 등 비생활(여행/행사) 상품에는 isTravelOrEvent=true 플래그를 단다.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

API_HOST = "https://api-gateway.coupang.com"
GOLDBOX_PATH = "/v2/providers/affiliate_open_api/apis/openapi/products/goldbox"
BEST_PATH = "/v2/providers/affiliate_open_api/apis/openapi/products/bestcategories/{cid}"
BEST_QUERY = "limit=10"

# (categoryId, 표시 이름)
BEST_CATEGORIES = [
    ("1012", "식품"),
    ("1013", "생활용품"),
    ("1010", "뷰티"),
    ("1014", "출산/유아동"),
    ("1015", "가전디지털"),
]

DISCLOSURE = "이 포스팅은 쿠팡 파트너스 활동의 일환으로, 이에 따른 일정액의 수수료를 제공받습니다."
KST = timezone(timedelta(hours=9))
DEFAULT_OUT = "coupang_live.json"
USER_AGENT = "hotdeal-live-data-feed/1.0 (+https://github.com/yoseph1676-commits/hotdeal-live-data)"

# --- 여행·행사(비생활) 상품 판별 -------------------------------------------
# 1) 제휴 링크가 체험/여행 전용(AFFTDP)이면 무조건 해당
TRAVEL_URL_MARKERS = ("afftdp",)
# 2) 상품명에 아래 키워드가 있으면 해당 (생활용품 오탐 방지를 위해 좁게 유지)
TRAVEL_KEYWORDS = (
    # 숙박
    "레스트리", "리조트", "호텔", "펜션", "콘도", "숙박", "민박", "게스트하우스",
    "글램핑", "캠핑", "휴양림", "객실", "체크인", "호캉스",
    # 입장권·티켓·레저
    "입장권", "이용권", "종일권", "자유이용권", "1인권", "대인권", "소인권",
    "티켓", "레저", "테마파크", "놀이공원", "아쿠아리움", "워터파크",
    "롯데월드", "경주월드", "스노우빌리지", "스키장", "리프트권",
    "체험권", "공연", "전시회",
    # 여행
    "여행", "항공", "크루즈", "렌터카", "골프",
)


class FetchError(RuntimeError):
    pass


def is_travel_or_event(product_name: str, product_url: str) -> bool:
    """리조트·숙박·입장권 같은 비생활 상품이면 True."""
    url = (product_url or "").lower()
    if any(marker in url for marker in TRAVEL_URL_MARKERS):
        return True
    name = product_name or ""
    return any(keyword in name for keyword in TRAVEL_KEYWORDS)


def _signed_get(access_key: str, secret_key: str, path: str, query: str = "", attempts: int = 3, timeout: int = 20):
    """쿠팡 파트너스 Open API GET (CEA HMAC-SHA256 서명). 실패 시 최대 attempts 회 재시도."""
    last_error = None
    for attempt in range(1, attempts + 1):
        try:
            signed_date = datetime.now(timezone.utc).strftime("%y%m%dT%H%M%SZ")
            message = f"{signed_date}GET{path}{query}"
            signature = hmac.new(
                secret_key.encode("utf-8"), message.encode("utf-8"), hashlib.sha256
            ).hexdigest()
            authorization = (
                "CEA algorithm=HmacSHA256, "
                f"access-key={access_key}, signed-date={signed_date}, signature={signature}"
            )
            url = API_HOST + path + (("?" + query) if query else "")
            request = urllib.request.Request(
                url,
                headers={
                    "Authorization": authorization,
                    "Content-Type": "application/json;charset=UTF-8",
                    "User-Agent": USER_AGENT,
                },
                method="GET",
            )
            with urllib.request.urlopen(request, timeout=timeout) as response:
                status = getattr(response, "status", 200)
                body = response.read().decode("utf-8")
            if status != 200:
                raise FetchError(f"HTTP {status}")
            payload = json.loads(body)
            return payload
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", "replace")[:180]
            except Exception:
                pass
            last_error = f"HTTP {exc.code} on {path} {detail}".strip()
        except Exception as exc:  # noqa: BLE001 - 어떤 실패든 기존 JSON 보존이 우선
            last_error = f"{type(exc).__name__}: {exc} on {path}"
        if attempt < attempts:
            time.sleep(2 * attempt)
    raise FetchError(f"{last_error} (after {attempts} attempts)")


def _data_rows(payload, path: str):
    if not isinstance(payload, dict):
        raise FetchError(f"unexpected response type on {path}: {type(payload).__name__}")
    r_code = payload.get("rCode")
    if r_code not in (None, 0, "0"):
        raise FetchError(f"API rCode={r_code!r} rMessage={str(payload.get('rMessage'))[:120]!r} on {path}")
    rows = payload.get("data")
    if not isinstance(rows, list):
        raise FetchError(f"response has no data list on {path}")
    return rows


def _to_int(value) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def slim(item: dict, source: str, category: str) -> dict:
    """오늘핫딜이 쓰는 최소 필드만 남긴다."""
    name = str(item.get("productName") or "").strip()
    url = str(item.get("productUrl") or "")
    return {
        "source": source,
        "category": category,
        "productId": item.get("productId"),
        "productName": name,
        "productPrice": _to_int(item.get("productPrice")),
        "productImage": item.get("productImage"),
        "productUrl": url,
        "isRocket": bool(item.get("isRocket")),
        "isFreeShipping": bool(item.get("isFreeShipping")),
        "rank": item.get("rank"),
        "isTravelOrEvent": is_travel_or_event(name, url),
    }


def build_feed(access_key: str, secret_key: str) -> dict:
    goldbox_payload = _signed_get(access_key, secret_key, GOLDBOX_PATH, "")
    goldbox_rows = _data_rows(goldbox_payload, GOLDBOX_PATH)
    if not goldbox_rows:
        raise FetchError("goldbox returned 0 items; keeping existing file")

    goldbox = []
    for index, item in enumerate(goldbox_rows, 1):
        row = slim(item, "goldbox", "골드박스")
        row["rank"] = index
        goldbox.append(row)

    bestcategories: dict[str, list] = {}
    for category_id, category_name in BEST_CATEGORIES:
        path = BEST_PATH.format(cid=category_id)
        payload = _signed_get(access_key, secret_key, path, BEST_QUERY)
        rows = _data_rows(payload, path)
        if not rows:
            raise FetchError(f"bestcategories {category_id} ({category_name}) returned 0 items; keeping existing file")
        items = []
        for index, item in enumerate(rows, 1):
            row = slim(item, f"best_{category_id}", category_name)
            row["rank"] = index
            items.append(row)
        bestcategories[category_name] = items

    now_kst = datetime.now(KST)
    all_rows = goldbox + [row for rows in bestcategories.values() for row in rows]
    travel_count = sum(1 for row in all_rows if row.get("isTravelOrEvent"))

    return {
        "updatedAt": now_kst.strftime("%Y-%m-%d %H:%M KST"),
        "updatedAtIso": now_kst.isoformat(timespec="seconds"),
        "disclosure": DISCLOSURE,
        "counts": {
            "goldbox": len(goldbox),
            "bestTotal": len(all_rows) - len(goldbox),
            "total": len(all_rows),
            "travelOrEvent": travel_count,
        },
        "goldbox": goldbox,
        "bestcategories": bestcategories,
    }


def assert_no_secrets(text: str, access_key: str, secret_key: str) -> None:
    """출력 JSON 안에 키 원문이 들어갔는지 저장 직전에 확인한다."""
    for name, value in (("COUPANG_ACCESS_KEY", access_key), ("COUPANG_SECRET_KEY", secret_key)):
        if value and len(value) >= 4 and value in text:
            raise FetchError(f"{name} value would be written to the output; aborting")
    lowered = text.lower()
    if "authorization" in lowered and "cea algorithm" in lowered:
        raise FetchError("Authorization header text would be written to the output; aborting")


def atomic_write(path: str, text: str) -> None:
    directory = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(directory, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".coupang_live.", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Fetch Coupang Partners official API live feed.")
    parser.add_argument("--out", default=DEFAULT_OUT, help="output JSON path (default: coupang_live.json)")
    args = parser.parse_args(argv)

    access_key = (os.environ.get("COUPANG_ACCESS_KEY") or "").strip()
    secret_key = (os.environ.get("COUPANG_SECRET_KEY") or "").strip()
    missing = [
        name
        for name, value in (("COUPANG_ACCESS_KEY", access_key), ("COUPANG_SECRET_KEY", secret_key))
        if not value
    ]
    if missing:
        print(
            "ERROR: missing environment variable(s): "
            + ", ".join(missing)
            + ". Set them as GitHub Actions secrets (or export them locally). "
            f"Existing {args.out} was not touched.",
            file=sys.stderr,
        )
        return 2

    try:
        feed = build_feed(access_key, secret_key)
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: fetch failed; existing {args.out} left untouched: {exc}", file=sys.stderr)
        return 1

    text = json.dumps(feed, ensure_ascii=False, indent=2) + "\n"
    try:
        assert_no_secrets(text, access_key, secret_key)
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: secret leak guard tripped; {args.out} not written: {exc}", file=sys.stderr)
        return 3

    atomic_write(args.out, text)
    counts = feed["counts"]
    print(
        f"OK wrote {args.out} | updatedAt={feed['updatedAt']} | goldbox={counts['goldbox']} "
        f"| bestTotal={counts['bestTotal']} | total={counts['total']} | travelOrEvent={counts['travelOrEvent']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
