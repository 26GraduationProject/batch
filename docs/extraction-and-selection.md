# 제한 추출과 분포 기반 피드 선택

> 2026-11-11: 이 문서는 현재 오프라인 구현의 계약이다. 새 top-M DB 저장·작성자 기반 프로필 설계는 [저장 스키마](storage-schema.md)를 따른다. 이번에는 runtime·대시보드를 전환하지 않았다.


기준일: 2026-11-07. REC-003의 page source 인터페이스·합성 exporter와 REC-006의 선호 분포 생성·피드 선택 분리를 구현했다. GPU 검증은 제외했다. 실제 DB adapter·원천 업무 의미 변환·LightGBM·E0 재현은 미완료다.

## 실행

```bash
python3.12 -m inpose_batch export-fixture \
  --source tests/fixtures/source/normalized.json \
  --output-dir artifacts/export-example \
  --snapshot-id export-example-v1 --cluster-version synthetic-k3-v1 --k 3 \
  --window-start 2026-11-01T00:00:00Z --cutoff 2026-11-07T00:00:00Z \
  --page-size 2

python3.12 -m inpose_batch build-preference \
  --snapshot artifacts/export-example/manifest.json --viewer-id 1 \
  --output artifacts/export-example/preference-1.json

python3.12 -m inpose_batch select-feeds \
  --snapshot artifacts/export-example/manifest.json \
  --preference artifacts/export-example/preference-1.json --limit 8 \
  --output artifacts/export-example/selection-1.json
```

기존 디렉터리·분포 파일·결과 파일을 덮어쓰지 않는다. 재실행에는 새 경로를 쓴다. `select-feeds`는 stdout에도 결과를 반환한다. `build-preference`는 균등 규칙만 구현했으며, 가중 p를 받는 selector가 학습 모델을 실행하는 것은 아니다.

v2 snapshot은 기존 `validate-snapshot`, `recommend-offline`, `run-offline`에서도 읽는다. `run-offline`은 기존 uniform bundle 정책을 유지한다. 외부 가중 p의 선택 결과는 별도 JSON reference이며 현재 bundle 등록·run의 새 실행 모드로 연결하지 않았다.

## 제한 추출 계약

`PageSource`는 동일한 view에서 정규화된 feeds·viewers를 페이지로 반환하는 인터페이스다. 구현체는 `FrozenFixtureSource`뿐이다. fixture에는 readAt·consistencyToken, 원천별 completeThrough, rowId·occurredAt·committedAt·value 레코드를 둔다. value는 기존 snapshot reader가 받는 feed/viewer 형식이며 원본 행동 로그 집계가 아니다.

범위는 `windowStart ≤ occurredAt < cutoff`, `committedAt ≤ readAt`이다. cursor는 `(occurredAt, 숫자 rowId)`이며 같은 timestamp에서도 ID로 다음 행을 구분한다. PK 순서를 commit 순서로 간주하지 않는다. 재시도는 같은 view·cursor를 사용하고 성공한 페이지를 받은 뒤에만 cursor를 옮긴다.

completeThrough는 해당 시각 **미만**의 입력이 완전하다는 fixture의 선언이다. 생성 시각·마지막 행·최대 PK로 계산하지 않는다. fixture의 해당 watermark 이전 레코드가 readAt 이후에 commit된다면 잘못된 완전성 선언으로 거절한다. 실제 원천은 CDC·고정 snapshot·원천 watermark 등 별도의 증거가 필요하다.

| 제한 | 기본값 | 적용 |
| --- | --- | --- |
| page_size | 100 | 한 요청의 최대 반환행. 남은 row 예산에 맞춰 요청 limit부터 줄임 |
| max_rows | 10,000 | 원천별 누적 반환행. 더 남아 있으면 부분 발행 없이 실패 |
| max_requests | 200 | 원천별 호출 횟수. timeout 재시도 포함 |
| max_retries | 2 | 페이지당 최초 요청 외 재시도. TimeoutError에만 적용 |
| request_timeout_seconds | 5 | adapter에 전달하고 반환 후에도 초과 검사 |
| max_duration_seconds | 60 | 원천 하나의 수집·재시도 누적 시간 |

옵션 이름을 하이픈으로 바꾼 CLI 인자로 조정한다. 최대 허용값은 ExportLimits에 고정했다. 예산은 원천별이며 전체 exporter의 단일 deadline이 아니다. fixture 읽기·인덱스 구성·파일 쓰기는 별도다. fixture는 최대 16MiB·원천별 100,000행을 메모리에 읽어 정렬한다. 이 제한은 운영 DB 스캔량·메모리·성능 검증값이 아니다.

page 크기·시간창·ID 위반, 정지/역행 cursor, 빈 미완료 page, view token·원천 메타데이터 변경을 거절한다. 실제 I/O timeout은 향후 DB driver가 강제해야 한다. 사후 시간 검사만으로 멈춘 driver 호출을 중단할 수는 없다.

## v2 manifest와 실패

기존 v1은 계속 읽는다. `synthetic-snapshot-v2`는 extraction에 sourceSha256·windowStart·readAt·consistencyToken·limits·원천별 rowCount/requests/retries/pages/exhausted를 추가한다. sourceSha256은 입력 fixture의 원본 바이트 해시다. 이 필드들은 manifest hash에 포함되어 run 입력 보존에도 따라간다.

원천별 completeThrough는 그대로 유지하고 extractedAt은 고정 view의 readAt, createdAt은 manifest 생성 시각이다. 모든 원천의 exhausted=true·행 수/통계·동일 view·payload 검증이 통과한 뒤 `manifest.json`을 마지막에 공개한다. 실패 시 일부 파일과 `.export-failed.json`만 남을 수 있다. 자동 resume이나 디렉터리 재사용은 없으며 새 경로로 재실행한다. 강제 종료·디스크 오류로 실패 marker가 없을 수도 있으므로 완성 manifest를 검증해서 판정한다.

fixture의 feed 113은 11월 6일 발생·11월 8일 commit이다. 11월 7일 view에서는 제외되고 11월 9일 view에서 **겹치는 범위**를 다시 읽으면 포함된다. feed 114는 첫 cutoff 정각에 발생하여 첫 추출에서 제외된다. 빈 정상 원천과 오래된 watermark를 가진 수집 중단 원천은 행 수가 같아도 구분된다. 이는 합성 검증이며 임의의 지연을 자동 복구하는 운영 incremental extractor가 아니다.

추출 결과는 지정한 시간창의 후보 부분집합이다. 전체 서비스의 완전한 최신 상태라고 주장하지 않는다. 실제 현재 상태 snapshot과 증분 로그를 조합하는 방식은 원천 adapter 계약에서 결정해야 한다.

## 실제 SQL 연결 전 확인

현재 CLI에는 DB credentials·SQL 실행 경로가 없다. 원천별로 다음을 확인한 뒤 구체적인 SQL·범위·조회량을 검토하고 실행 승인을 받아야 한다.

| 원천 | 매핑·일관성 확인 | 쿼리 검토 범위 |
| --- | --- | --- |
| feed·viewer | 공개·차단·미디어 revision, normalized payload, 상태 snapshot | 승인 컬럼·timestamp·tie-breaker PK·인덱스·bounded hydration |
| userActionLog 등 행동 | 시간 의미, 늦은 입력·취소·중복, watermark 근거 | `(location, createdAt)` 인덱스 기반 범위 가능성, PK 권한의 필요·최소 범위 |
| 메시지·업무 상태 | 최초 요청·수락·답장, rollback·commit, 관찰 기간 | 제한 사용자/시간 범위, 전역 GROUP BY 방지, timeout·재시도 |

미확인 컬럼으로 실행 SQL을 확정하지 않았다. 실제 DB 추출과 원천 로그 변환은 미완료이며 전체 조회 fallback은 없다.

## p 생성과 selector

UniformPreferenceScorer는 p artifact를 생성하고 FeedSelector는 snapshot·p만 받아 후보를 고른다. 기존 recommend는 두 함수를 조합하며 uniform fixture의 JSON SHA-256 `c362a68300f765687dfa21de8fb9b8e096293ddb09cae247024d00c8f07f1b4a`를 유지한다.

`local-preference-v1`에는 kind=p, userId, clusterVersion·K, inputSnapshotSha256, status, source·sourceCount·confidence, missingReason, 전체 비영 coordinates를 저장한다. ready의 weight는 유한한 양수이며 합계 오차는 1e-6 이내다. 중복·범위 밖 clusterId, 명시적 0좌표, 다른 snapshot·K·clusterVersion, h를 p로 전달하는 입력은 거절한다. 균등 scorer는 sourceCount=0·confidence=0으로 합성 출처를 명시한다.

missing은 빈 coordinates·missingReason으로 표현한다. ready의 빈 배열이나 합 0을 missing으로 바꾸지 않는다. missing 입력에서는 검색 없이 빈 결과·shortfall·fallbackReason=missing-preference를 반환한다. 기존 목록 fallback은 REC-013의 책임이다.

가중 selector 정책은 `synthetic-weighted-feed-v1`이다.

1. weight 내림차순·clusterId 오름차순으로 최대 50개를 검색하고 원래 질량을 retainedMass로 보고한다. 전체 p artifact는 변경하지 않는다.
2. 검색 가중치를 재정규화해 최대 나머지 방식으로 슬롯을 배분한다. 나머지 동률은 clusterId 오름차순이다. Python이 읽은 weight의 십진 문자열을 유리수로 변환해 나머지를 비교한다. backend 이식은 fixture와 숫자 처리 규칙을 함께 검증해야 한다.
3. 클러스터별 최신순·숫자 feedId 내림차순 최대 100행을 받은 뒤 자격·revision·본인/제외 대상·작성자당 2개 상한을 적용한다. 검색 반환행 상한은 5,000이다.
4. 부족분은 가중치 내림차순·clusterId 오름차순으로 기존 후보에서 보충한다. `(i+0.5)/클러스터 선택 개수` 위치로 섞고 위치 동률은 clusterId 오름차순이다. 명시적인 새 정책이며 E0의 우연한 정렬 순서까지 재현한다고 주장하지 않는다.

`tests/fixtures/selection/weighted-preference.json`은 p=(0.6, 0.3, 0.1), limit=5의 입력이다. 요청 슬롯은 (3, 2, 0), 결과는 `101, 104, 102, 112, 110`이며 weighted-expected.json에 고정했다. Python reference 검증이지 backend 구현·추천 품질 검증이 아니다.

## 검증과 후속

기존 51개와 exporter 17개·selector 10개를 합친 **78개 테스트가 통과**했다. DB 환경변수 없이 CLI 추출→p 생성→선택→기존 run 기록도 검사했다. 기존 결과 보존, 가중 슬롯·동률, 전체 p·top-50, sparse/missing, 같은 timestamp·늦은 commit·watermark, 예산·재시도·시간·실패 처리를 검증했다.

REC-003의 실제 SQL·원천 변환·운영 수집과 REC-006의 LegacyClusterMixScorer·legacy feature·LightGBM·E0는 미완료다. GPU 없이 진행할 다음 작업은 REC-007의 포트폴리오 h·프로필 후보 계약과 합성 reference다.
