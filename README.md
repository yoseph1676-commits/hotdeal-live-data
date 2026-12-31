# hotdeal-live-data

쿠팡 파트너스 **공식 Open API**로 받아온 실시간 핫딜 목록을 GitHub Actions(무료)로 **2시간마다 자동 갱신**해
`coupang_live.json` 한 파일로 배포하는 공개 데이터 저장소입니다.
[`onilab-tools/hotdeal`](https://onilab-tools.github.io/hotdeal/) 의 **오늘핫딜** 페이지가 이 파일을 읽어 갑니다.

- API 키(Secrets)는 저장소 어디에도 저장되지 않습니다 (GitHub Actions Secrets에만 존재).
- 이 저장소의 상품 링크는 모두 쿠팡 파트너스 제휴 링크입니다.

## 오늘핫딜에서 읽는 주소

| 용도 | URL |
|---|---|
| **Raw JSON (권장)** | `https://raw.githubusercontent.com/yoseph1676-commits/hotdeal-live-data/main/coupang_live.json` |
| GitHub Pages (활성화 시) | `https://yoseph1676-commits.github.io/hotdeal-live-data/coupang_live.json` |
| 저장소 | `https://github.com/yoseph1676-commits/hotdeal-live-data` |

`raw.githubusercontent.com`은 CORS(`Access-Control-Allow-Origin: *`)를 허용하므로 브라우저 `fetch()`로 바로 읽을 수 있습니다.

```js
const res = await fetch(
  "https://raw.githubusercontent.com/yoseph1676-commits/hotdeal-live-data/main/coupang_live.json",
  { cache: "no-store" }
);
const feed = await res.json();
// feed.goldbox / feed.bestcategories[카테고리명] — 항목마다 isTravelOrEvent 로 여행·행사 상품 분리
const livingDeals = feed.goldbox.filter((x) => !x.isTravelOrEvent);
```

## GitHub Secrets 등록 — 1분 경로 (대표님 1회만)

API 키 2개를 저장소 Secrets에 넣으면 끝입니다. **값은 쿠팡 파트너스 콘솔에서만 확인**하고, 채팅·파일·커밋에는 절대 남기지 마세요.

1. 아래 링크를 엽니다 (로그인된 `yoseph1676-commits` 계정):
   **https://github.com/yoseph1676-commits/hotdeal-live-data/settings/secrets/actions**
   (저장소 → `Settings` → `Secrets and variables` → `Actions` → `New repository secret`)
2. **Name**: `COUPANG_ACCESS_KEY` · **Secret**: 쿠팡 파트너스 Open API Access Key → `Add secret`
3. **Name**: `COUPANG_SECRET_KEY` · **Secret**: 쿠팡 파트너스 Open API Secret Key → `Add secret`
4. `Actions` 탭 → **Update Coupang live feed** → **Run workflow** → `Run workflow` 한 번 누르면 즉시 첫 갱신됩니다.
   (CLI: `gh workflow run update-coupang.yml -R yoseph1676-commits/hotdeal-live-data`)

> Secrets가 아직 없으면 예약 실행은 실패하지 않고 로그에 안내(`::notice`)만 남긴 채 건너뜁니다. 실패 알림 스팸이 쌓이지 않습니다.

## 갱신 스케줄

- `.github/workflows/update-coupang.yml`
  - `schedule: '17 */2 * * *'` — UTC 기준 매 2시간 :17분 (KST도 :17분, 2시간 간격)
  - `workflow_dispatch` — 수동 즉시 실행 버튼
  - `permissions: contents: write` — 봇 커밋에만 필요한 최소 권한
- 변경 사항이 있을 때만 `github-actions[bot]` 이름으로 `coupang_live.json`을 커밋·push 합니다.
  (`updatedAt`이 매 실행마다 갱신되므로 정상 실행이면 실행당 1커밋이 생깁니다.)
- API 호출 실패·빈 응답이면 스크립트가 **0이 아닌 종료코드**로 끝나고 기존 `coupang_live.json`을 그대로 둡니다(깨진 파일로 덮어쓰지 않음).

## `coupang_live.json` 구조

```jsonc
{
  "updatedAt": "2026-12-31 12:42 KST",          // KST 기준 마지막 갱신 시각
  "updatedAtIso": "2026-12-31T12:42:05+09:00",  // ISO 8601 (기계 판독용)
  "disclosure": "이 포스팅은 쿠팡 파트너스 활동의 일환으로, 이에 따른 일정액의 수수료를 제공받습니다.",
  "counts": { "goldbox": 28, "bestTotal": 50, "total": 78, "travelOrEvent": 9 },
  "goldbox": [ /* 골드박스 전체 (보통 28건) */ ],
  "bestcategories": {
    "식품": [ /* 1012, 10건 */ ],
    "생활용품": [ /* 1013, 10건 */ ],
    "뷰티": [ /* 1010, 10건 */ ],
    "출산/유아동": [ /* 1014, 10건 */ ],
    "가전디지털": [ /* 1015, 10건 */ ]
  }
}
```

상품 항목 하나:

```jsonc
{
  "source": "goldbox",             // "goldbox" 또는 "best_1012" 등
  "category": "골드박스",           // "골드박스" 또는 카테고리 표시명
  "productId": 8261290138,
  "productName": "깨끗한나라 순수 프리미엄 ...",
  "productPrice": 21500,           // 원 (API 응답값 그대로)
  "productImage": "https://image12.coupangcdn.com/...",
  "productUrl": "https://link.coupang.com/re/AFFSD...",   // 쿠팡 파트너스 제휴 링크
  "isRocket": true,
  "isFreeShipping": false,
  "rank": 1,
  "isTravelOrEvent": false        // true = 리조트·숙박·입장권 등 여행/행사 상품 (오늘핫딜에서 분리 표시용)
}
```

### `isTravelOrEvent` 판별 기준

- `productUrl`이 체험·여행 전용 제휴 링크(`AFFTDP`)이면 `true`
- 또는 상품명에 숙박/입장권/여행 키워드(레스트리·리조트·호텔·펜션·콘도·숙박·객실·입장권·이용권·종일권·티켓·아쿠아리움·롯데월드·경주월드·워터파크·스키장·공연·여행·항공·크루즈 등)가 있으면 `true`
- 키워드 목록은 `scripts/fetch_coupang.py`의 `TRAVEL_KEYWORDS` 한 곳에서 관리합니다.

## 쿠팡 파트너스 필수 대가성 문구

페이지에 쿠팡 파트너스 링크를 노출할 때 아래 문구를 **눈에 보이게** 표시해야 합니다. JSON의 `disclosure` 값을 그대로 렌더링하세요.

> 이 포스팅은 쿠팡 파트너스 활동의 일환으로, 이에 따른 일정액의 수수료를 제공받습니다.

## 로컬에서 직접 실행 (선택)

```bash
export COUPANG_ACCESS_KEY="..."   # 채팅·파일에 남기지 말 것
export COUPANG_SECRET_KEY="..."
python3 scripts/fetch_coupang.py --out coupang_live.json
# 성공: OK wrote coupang_live.json | updatedAt=... | goldbox=28 | bestTotal=50 | total=78 | travelOrEvent=9
# 키 누락: 종료코드 2 / API 실패: 종료코드 1 (기존 파일 보존) / 비밀값 누출 감지: 종료코드 3 (파일 미기록)
```

## 보안 장치

- 스크립트는 `COUPANG_ACCESS_KEY` / `COUPANG_SECRET_KEY`를 **환경변수에서만** 읽습니다.
- 저장 직전, 출력 JSON 문자열에 Access/Secret Key 원문(및 `Authorization: CEA ...` 헤더 문자열)이 없는지 검증하고, 있으면 **파일을 쓰지 않고 중단**합니다.
- 출력 파일은 임시 파일에 쓴 뒤 `os.replace`로 원자적 교체합니다.
- API 호출은 타임아웃 20초, 실패 시 최대 3회(2초·4초 간격) 재시도합니다.
