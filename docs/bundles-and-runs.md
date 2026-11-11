# 로컬 bundle과 run 계약

> 2026-11-11: 이 문서는 현재 오프라인 구현의 계약이다. 새 top-M DB 저장·작성자 기반 프로필 설계는 [저장 스키마](storage-schema.md)를 따른다. 이번에는 runtime·대시보드를 전환하지 않았다.


기준일: 2026-11-07. REC-004의 로컬 저장 adapter를 구현했다. GPU 검증은 이번 작업 범위에서 제외했다. DB migration·운영 발행·backend 연결은 수행하지 않았다.

## 명령

Python 3.12 이상에서 외부 런타임 패키지 없이 실행한다. 예제의 데이터·클러스터 중심점·모델 ID는 모두 합성값이다.

```bash
# 파일 무결성과 선언된 호환성, snapshot의 K·clusterVersion·필수 원천 검사
python3.12 -m inpose_batch validate-bundle \
  --bundle tests/fixtures/bundle/manifest.json \
  --snapshot tests/fixtures/synthetic/manifest.json

# 불변 bundle 등록 및 feature schema 버전 예약
python3.12 -m inpose_batch register-bundle \
  --bundle tests/fixtures/bundle/manifest.json \
  --registry-dir artifacts/bundle-registry

# 등록본에서 실행. run ID를 생략하면 UUID를 발급한다.
python3.12 -m inpose_batch run-offline \
  --bundle artifacts/bundle-registry/bundles/synthetic-uniform-k3-v1/payload/manifest.json \
  --snapshot tests/fixtures/synthetic/manifest.json \
  --viewer-id 1 --limit 8 --runs-dir runs \
  --dependency-lock requirements.lock --run-id smoke-001

python3.12 -m inpose_batch inspect-run --runs-dir runs --run-id smoke-001
```

등록은 같은 bundle·같은 해시로 재시도하면 성공한다. run은 동일 ID의 재실행을 항상 거절하며, 다시 실행하려면 새 ID를 사용한다. 기존 `recommend-offline`에 `--bundle`을 추가하면 저장 없이 동일한 호환성 검사를 수행한다. 명령의 import·도움말은 파일 조회나 네트워크 접근을 하지 않는다.

## Bundle v1

실행 가능한 schema 예시는 `tests/fixtures/bundle/manifest.json`과 같은 디렉터리의 JSON artifact다. validator는 미정의·누락 필드, placeholder 이름, 절대 경로·루트 밖 경로·외부 symlink, artifact 경로 중복을 거절한다. 파일당 최대 16MiB로 제한 읽기하며, 현재는 큰 실제 모델을 운용하는 loader가 아니다.

| 계약 | 검사 |
| --- | --- |
| schemaVersion·bundleId·kind·surface | `local-bundle-v1`, 명시적인 ID, `rules` 또는 `trained`, feed/profile 구분 |
| feedAiModelId·userFeedAiModelId | 양의 십진 문자열. DB에 실제 존재하는지와 두 모델 관계는 아직 조회하지 않음 |
| encoder | 이름·checkpointRevision·preprocessVersion·dimension, trained의 weights 파일 SHA-256. rules의 weights는 null |
| cluster | version·K·dimension·fitDatasetVersion, 중심점 JSON 해시. 실제 행 수=K, 벡터 길이=dimension, 유한 숫자·encoder 선언 일치 |
| featureSchema | version, 순서 있는 name·meaning 목록, normalization·missingPolicy, JSON 전체 SHA-256 |
| ranker | kind·version, artifact의 clusterVersion·K·dimension·featureSchemaVersion·featureSchemaSha256·featureOrder 일치 |
| ranker.model | trained는 로컬 파일 SHA-256, rules는 null. uniform-rule에는 학습 feature를 선언할 수 없음 |
| inputContract | 필수 원천과 원천별 최대 지연의 키 일치·양의 초 단위 지연, snapshot의 원천 존재 |
| policyVersion·servingPolicyVersion | 명시적 버전. CLI의 지원 정책은 현재 `synthetic-uniform-feed-v1` 하나이며 feed에만 적용 |
| distributionFormat·codeCommit | `full-nonzero-v1`, trained는 40자리 commit SHA. 커밋 전 rules fixture는 null을 허용 |

규칙 bundle의 합성 중심점은 K·차원 계약을 검사하기 위한 값이다. 이미지 인코딩·군집 할당을 실행하지 않는다. 실제 모델의 `codeCommit` 역시 선언값이며 원격 Git 검증은 하지 않는다. run은 실제 실행 패키지의 소스 해시를 별도로 기록한다.

학습 모델 검증은 **opaque 모델 파일 해시와 sidecar가 선언한 호환성**까지다. LightGBM 내부 feature 목록·추론 결과·encoder tensor 차원을 읽거나 모델을 실행하지 않는다. 출력에 `validationScope=local-artifacts-and-declared-contracts`, `inferenceVerified=false`를 남긴다. trained bundle을 오프라인 runner에 전달하면 거절한다. 테스트의 가짜 model bytes는 이 구분을 검사하기 위한 것이며 학습 완료 모델이 아니다.

feature 의미·정규화·결측 규칙이 바뀌면 JSON hash가 바뀌어 기존 ranker 선언과 일치하지 않는다. 등록소는 featureSchemaVersion별 원본 JSON을 한 번만 저장하므로 ranker sidecar까지 수정하더라도 기존 버전의 의미를 바꾸어 재등록할 수 없다. 새 의미는 새 버전과 새 bundle ID가 필요하다. 비교 단위는 정규화된 의미 해석이 아닌 원본 바이트 SHA-256이며 공백 변경도 다른 파일로 취급한다. standalone validator만으로 전 세계의 버전 재사용을 감지할 수 있는 것은 아니며, 해당 등록소의 이력을 기준으로 한다.

`inputFreshUntil`은 필수 원천별 `completeThrough + 허용 지연`의 최솟값이다. 파일 생성 시각으로 대체하지 않는다. 과거 오프라인 replay를 허용하므로 현재 시각 기준 차단은 하지 않고 `freshnessEnforced=false`를 출력한다. REC-012의 publishedAt·serveUntil 검사와 운영 발행 게이트는 별도다.

## 불변 등록소

```text
artifacts/bundle-registry/
  feature-schemas/<featureSchemaVersion>.json
  bundles/<bundleId>/
    registration.json
    payload/<원본 manifest와 artifact 파일>
```

feature 버전은 덮어쓰기 없는 파일 생성으로 예약한다. bundle은 staging 디렉터리에 모든 파일을 쓴 후 디렉터리를 한 번에 공개한다. 동시에 같은 bundle을 등록하면 한 작업만 생성하고 나머지는 기존 해시·파일을 확인해 재사용한다. 기존 bundle ID에 다른 manifest를 넣으면 실패한다. 등록에 실패하면 이미 예약된 feature 버전은 남을 수 있으며 내용을 바꾸어 재사용하지 않는다.

등록소는 `recModelVersion`의 로컬 대응물이다. 운영 모델 등록 행이나 활성 head를 변경하지 않는다. 등록된 bundle은 입력 파일을 옮기거나 삭제해도 payload에서 다시 검증할 수 있다.

## Run 저장과 실패 처리

```text
runs/<runId>/
  started.json
  provenance.json
  code/inpose_batch/*.py
  environment/requirements.lock
  inputs/snapshot/<검증한 원본 바이트>
  inputs/bundle/<검증한 원본 바이트>
  result.json
  terminal.json
```

시작 기록은 입력을 읽기 전에 생성한다. 이후 입력 검증 실패도 run의 실패로 남는다. 입력 파일은 validator가 실제 읽고 검증한 바이트를 보존하며, 원본을 다시 읽어 다른 버전을 복사하지 않는다. 결과 JSON에는 bundle·snapshot 해시, 전체 p·순위, 정책·후보 예산·watermark가 포함된다.

provenance에는 패키지 버전, 실제 Python 소스별 SHA-256과 합산 해시, 전달한 dependency lock의 해시, Python·OS·architecture를 남긴다. backend는 실행하지 않아 backendCodeVersion은 null이다. 무작위 처리가 없어 seed는 null이고 randomness는 none이다. 현재 평가는 `structural-smoke-v1`이며 저장 지표는 selectedCount·shortfall·searchedRows다. Recall·NDCG·온라인 성과를 계산했다고 표시하지 않는다.

각 파일은 임시 파일을 쓰고 flush/fsync한 뒤 덮어쓰기 없는 hard link로 공개한다. 입력·결과 파일의 해시를 다시 확인한 후 `terminal.json`을 마지막에 생성한다. 완료 기록이 없는 디렉터리는 성공으로 취급하지 않는다.

| 상황 | 결과 |
| --- | --- |
| 정상 실행 | terminal.status=completed, 파일별 SHA-256·구조 지표 기록 |
| 입력 오류·실행 예외·KeyboardInterrupt | 저장 장치가 정상이라면 terminal.status=failed와 오류 종류·메시지 기록 |
| 같은 run ID로 동시 실행·재실행 | 새 디렉터리 생성에 성공한 한 작업만 실행, 나머지는 거절 |
| terminal 작성 전 강제 종료 | inspect-run은 incomplete. 재실행은 새 ID로 수행하며 자동 resume 없음 |
| 완료·실패 run 수정 요청 | 로컬 adapter가 거절. terminal 상태를 재분류하지 않음 |
| 완료 후 파일 변경·누락 | inspect-run의 해시 검증 실패 |

이 불변성은 로컬 adapter의 쓰기 계약이다. 파일 소유자의 직접 수정까지 막는 WORM 저장소나 서명 시스템은 아니다. 디스크 장애·전원 손실·네트워크 파일시스템의 내구성 보장을 검증하지 않았고, 디스크가 쓰기를 거부하면 실패 기록 자체도 남지 않을 수 있다. 시작 파일 작성 전의 강제 종료로 빈 디렉터리만 남으면 조회는 파일 누락으로 실패한다. 해당 run ID는 재사용하지 않는다.

## 검증 범위

REC-004 단계에서는 기존 19개에 신규 32개를 더한 51개 unittest가 통과했다. 이후 exporter·selector 검증을 추가한 현재 전체 테스트는 78개다. K=500/1000 혼합, 차원·중심점·encoder 전처리 불일치, feature 순서·의미·버전·hash, 미지원 정책, 필수 원천·지연, artifact 무결성, 동시 등록·run 경쟁, 중복 ID, 실패·중단·완료 기록 실패·변조 검사를 포함한다. CLI는 DB 환경변수 없는 subprocess에서도 실행했다.

REC-004의 로컬 계약·등록·실행 기록 범위는 구현했다. 실제 학습 artifact의 내부 호환성, backend 정책 지원, DB 모델 관계, 실제 성능·품질과 운영 발행은 아직 검증하지 않았다. GPU 검증은 이번 요청에서 제외한다.
