# 일정관리 캘린더 (calendar-app)

가벼운 웹 기반 일정관리 캘린더입니다. 서버에 일정을 저장하기 때문에 폰·PC 등 **여러 기기에서 일정이 공유**됩니다. (v0.2.0)

## 특징

- 월간 / 주간 보기 (주간은 왼쪽 요일 행 · 위쪽 09:00~18:00 시간 열)
- 카테고리(아이콘·색·이름·설명)와 일정 종류(일간일정 / 시간일정 / 반복일정)
- 반복일정(매일·매주·매월·매년, 선택 종료일), 월간 시간일정 가로 막대(09:00~18:00 비율)
- 서버 공유 저장소 — 일정·카테고리 기기 공유, 10초 자동 동기화
- JSON 내보내기 / 가져오기
- 다크(charcoal) / 라이트(beige) 테마, 반응형 (모바일 지원)
- 파비콘, 설정 화면(테마·내보내기·가져오기)

## 실행 방법

### 방법 1: Python으로 직접 실행 (의존성 없음)

```bash
cd calendar-app/app
DATA_DIR=$PWD/../data PORT=3300 python3 server.py
```

http://localhost:3300 접속

### 방법 2: Docker (GHCR 이미지 — NAS 권장)

빌드된 공개 이미지를 받아 실행합니다. `amd64`·`arm64` 지원.

```bash
docker compose -f docker-compose.image.yml up -d
```

- 이미지: `ghcr.io/hataeing/calendar-app-web:v0.2.0` (`0.2.0`, `latest` 태그도 있음)
- 다른 태그를 쓰려면 `CALENDAR_IMAGE=ghcr.io/hataeing/calendar-app-web:latest docker compose -f docker-compose.image.yml up -d`
- 데이터는 `./data`에 저장됩니다.

### 방법 2-1: Docker (소스에서 직접 빌드)

```bash
docker compose up -d --build
```

http://localhost:3300 접속

### 방법 3: Synology NAS (Container Manager)

1. 폴더 전체를 NAS에 복사 (예: `/volume1/docker/calendar/`)
2. Container Manager → 프로젝트 → 만들기 → 해당 경로 지정
3. `docker-compose.image.yml`을 사용하면 GHCR 이미지를 바로 받아 실행합니다. (소스 빌드는 `docker-compose.yml`)
4. `http://NAS-IP:3300` 접속

## API

| Method | Path | 설명 |
|--------|------|------|
| GET | `/` | 캘린더 페이지 |
| GET | `/api/events` | 일정 전체 조회 (JSON 배열) |
| POST | `/api/events` | 일정 전체 저장/대체 (JSON 배열) |
| GET | `/api/categories` | 카테고리 전체 조회 (기본 카테고리 항상 포함) |
| POST | `/api/categories` | 카테고리 전체 저장/대체 (기본 카테고리 필수) |
| GET | `/favicon.svg` | 파비콘 |

## 일정 형식

```json
{
  "id": "abc123",
  "title": "일정 제목",
  "date": "2026-09-27",
  "time": "09:00",
  "color": "#4f8cff"
}
```

선택 필드: `start`/`end`(기간 일정), `categoryId`(카테고리), `type`(`allday`/`timed`), `startTime`/`endTime`(`HH:MM`). `type`이 없는 기존 일정은 그대로 동작합니다.

- 일간일정은 시간 입력이 없으며 저장 시 `startTime`/`endTime`을 저장하지 않습니다(수정 저장 시 기존 값 정리). 서버는 예전 데이터 호환을 위해 `type="allday"`의 `startTime`/`endTime`(둘 다 있거나 둘 다 없음)을 계속 읽고 검증하지만, 달력 표시는 저장된 시간을 무시하고 항상 하루/기간 전체 폭으로 그립니다.
- 시간일정은 여러 날에 걸칠 수 있습니다. `date`·`start`는 시작일, `end`는 종료일이며 `startTime`/`endTime`을 저장합니다(단일일은 `start`/`end` 없이 `date`만). 같은 날은 종료시간 > 시작시간, 여러 날은 종료시간이 시작시간보다 이르거나 같아도 됩니다.
- 월간 보기의 시간일정은 09:00=왼쪽 끝, 18:00=오른쪽 끝 비율의 가로 막대로 표시합니다(범위 밖은 클램프, 0폭은 최소 2px). 월간에서는 시간 라벨 없이 아이콘+제목만 표시합니다. 다일 시간일정은 날짜별 조각으로 이어집니다. 주간 보기는 왼쪽 요일 행·위쪽 09:00~18:00 시간 열 위에 가로 막대로 표시하고, 다일 시간일정은 날짜별 슬라이스(시작일 시작시간~18:00, 중간일 09:00~18:00, 종료일 09:00~종료시간)로 표시합니다.
- 반복일정은 `type="allday"`와 `recurrence`(`daily`/`weekly`/`monthly`/`yearly`), 선택 `repeatUntil`(`YYYY-MM-DD`, 포함)로 저장합니다. 하루짜리·종일이며 회차는 저장하지 않고 화면 표시 시 계산합니다.
- 카테고리 `type`은 `allday`/`timed`/`recurring`이며 `default`는 `allday` 고정입니다. `type`이 없는 기존 카테고리는 `allday`로 정규화됩니다.

## 업데이트 후 새로고침 안내

새 버전 배포 전에 열어 둔 **구버전 탭은 반드시 새로고침**해 주세요. 구버전 탭에서 저장하면 새 필드(`categoryId`·`type`·시간 필드·카테고리 `type`·`recurrence`·`repeatUntil`)이 사라질 수 있습니다. 배포 후 새로고침 전까지는 편집을 자제해 주세요.

## 라이선스

MIT
