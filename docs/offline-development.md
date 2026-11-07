# 오프라인 개발 안내

기준일: 2026-11-07. REC-002의 로컬 실행 경로, REC-003의 합성 snapshot reader·제한 추출, REC-004의 로컬 bundle·run 관리, REC-006의 p 생성·피드 선택 분리를 구현했다. 실제 원천 adapter와 학습 모델 재현은 별도 작업이다. GPU 검증은 사용자 요청으로 이번 진행 범위에서 제외한다. 이 문서는 현재 실행 가능한 코드와 후속 계획을 구분한다.

## 실행

저장소 루트에서 Python 3.12 이상을 사용한다. `.python-version`은 3.12를 지정하며 CI도 3.12로 구성했다. CPU 골격은 표준 라이브러리만 사용하고 `requirements.lock`에 외부 런타임 의존성이 없음을 기록했다. GPU·legacy 라이브러리 lock은 아직 없다.

```bash
python3.12 -m inpose_batch --help
python3.12 -m inpose_batch validate-snapshot --snapshot tests/fixtures/synthetic/manifest.json
python3.12 -m inpose_batch recommend-offline --snapshot tests/fixtures/synthetic/manifest.json --viewer-id 1 --limit 8
python3.12 -m unittest discover -s tests -v
```

패키지 명령을 쓰려면 가상환경에 설치한다. 설치 과정은 `pyproject.toml`에 고정한 setuptools 빌드 도구를 내려받을 수 있다. 모듈 실행·import·도움말·추천 실행에는 네트워크 접근이 없다.

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/inpose-batch validate-snapshot --snapshot tests/fixtures/synthetic/manifest.json
```

두 명령 모두 stdout에 JSON을 반환한다. 입력 오류는 stderr와 종료 코드 2로 전달하며, snapshot이 없으면 실패한다. DB·모델 다운로드로 대체하지 않는다. `recommend-offline`은 stdout 출력 전용이며 현재 피드만 지원한다. 입력·코드·결과를 보존하려면 새 `run-offline` 명령을 사용한다. [bundle과 run 계약](bundles-and-runs.md)의 검증·등록·조회 명령을 참고한다.

## 합성 snapshot v1

실행 예시는 `tests/fixtures/synthetic/manifest.json`, `feeds.json`, `viewers.json`이다. 실제 사용자 자료는 포함하지 않았다. 기존 `synthetic-snapshot-v1`과 추출 provenance를 추가한 `synthetic-snapshot-v2`를 읽으며 kind는 `synthetic`만 허용한다. [제한 추출과 선택 안내](extraction-and-selection.md)에 exporter·독립 p·가중 selector 계약을 정리했다. 운영 데이터를 이 schema로 읽는 adapter는 아직 없다.

| 항목 | 검사·의미 |
| --- | --- |
| snapshotId, clusterVersion, k | 명시적 이름과 양의 K. 로컬 K 상한 10,000, clusterId는 0 이상 K 미만 |
| cutoff, createdAt | timezone 필수, cutoff ≤ 생성 시각. 피드 게시 시각은 cutoff 미만 |
| sources.feeds, sources.viewers | 각각 독립 JSON 배열, 필수 두 원천 외의 항목 거절 |
| path, sha256, rowCount | manifest 디렉터리 내부 상대 경로, 파일 원본 바이트 SHA-256, 정확한 행 수. 경로 탈출·외부 symlink·파일 재사용 거절 |
| completeThrough | 원천별 처리 완료 watermark. 파일 생성 시각으로 대체하지 않음 |
| watermarkMethod, extractedAt | 현재는 `synthetic-fixture-v1`만 허용. completeThrough ≤ cutoff ≤ extractedAt ≤ createdAt |
| 크기 제한 | 파일당 최대 16MiB를 제한 읽기, 원천당 최대 100,000행. 운영 처리량 보장이 아닌 로컬 보호 한도 |

오래된 snapshot은 오프라인 재실행에 필요하므로 현재 시각을 기준으로 거절하지 않는다. 출력은 원천 watermark를 그대로 상속한다. REC-004·012의 필수 원천별 신선도·발행 게이트를 대신하지 않는다. 빈 feeds 배열도 명시적인 watermark가 있으면 유효하다. 수집 중단으로 오래된 watermark와 정상 무이벤트 수집을 같은 상태로 덮어쓰지 않는다.

feeds의 필드는 feedId·ownerUserId·clusterId·feedCreatedAt·assetRevision·currentAssetRevision·eligible이다. ID는 양의 십진 문자열이고 feedId는 유일하다. eligible은 합성 fixture에서 제공하는 자격 판정값이며, 실제 공개·차단·삭제·업무 상태의 의미를 구현한 것으로 간주하지 않는다.

viewers의 필드는 userId·excludedFeedIds·excludedUserIds다. userId와 각 제외 목록의 ID는 중복을 허용하지 않는다. 제외 대상이 현재 피드 목록에 없어도 허용한다. snapshot에 없는 viewer는 자격 context가 없으므로 실패한다. 신규 사용자에 대한 운영 fallback은 REC-013에서 기존 백엔드와 연결한다.

## 현재 규칙 baseline

정책은 `synthetic-uniform-feed-v1`, 출력 모드는 `synthetic-rules-baseline`이다. `legacyReproduction=false`를 항상 반환한다. 학습 모델·행동 feature·포트폴리오를 사용하지 않는다.

1. 전체 K 좌표에 `1/K`를 부여한 p를 출력한다. 선호 추정이나 모델 예측을 검증하기 위한 값이 아닌 실행 골격용 규칙이다.
2. 균등 가중치 동률은 clusterId 오름차순으로 정하며 상위 최대 50개를 검색한다. 슬롯은 검색 분포를 재정규화한 균등 비율로 나누고 정수 나머지는 clusterId 오름차순으로 배분한다. 출력 p는 검색용 top-50으로 절단하지 않는다.
3. 클러스터별 `(feedCreatedAt DESC, 숫자 feedId DESC)`의 최대 100행을 가져온 뒤 자격을 검사한다. 전체 검색 행 상한은 5,000이다. 이 수치는 로컬 후보 집합의 상한으로, DB 스캔량·성능 측정값이 아니다. 로컬 파일 전체 읽기·정렬 비용은 별도다.
4. 본인·제외 피드·제외 작성자·eligible=false·revision 불일치를 건너뛰고 작성자당 최대 2개를 선택한다. 부족분은 기존 후보 내에서 clusterId 순으로 채운다. 검색 한도 밖의 후보를 추가 조회하지 않는다.
5. 선택한 클러스터 내 위치 `(i+0.5)/선택 개수`로 비율 섞기를 수행한다. 정확한 유리수로 비교하며 동률은 clusterId로 결정한다. 무작위 처리가 없어 seed 없이 재현된다. 최대 목록 길이는 500, 부족하면 짧은 결과와 shortfall을 반환한다.

출력은 입력 manifest·원천 checksum과 watermark, 정책 버전, 전체 p, 요청/선택 슬롯, 검색 행 수, 최종 피드 순위를 포함한다. fixture의 viewer 1, limit 8 결과는 `101, 104, 102, 105, 112, 110`이며 2개가 부족하다. 이 순위는 실제 추천 품질이나 E0 성능의 증거가 아니다. 최종 ID는 오프라인 진단 출력일 뿐 DB에 사용자별 recItem으로 발행하지 않는다.

원본 비교 기준 commit은 `0d3c2945ea487db95f1468a22a922b8af8db3cbf`다. `references/teams`의 HEAD에서 확인했고 원본 코드를 import·수정하지 않았다. 기존 알고리즘의 반올림과 후보 정책까지 재현하는 REC-006 E0 구현과 현재 합성 baseline을 구분한다.

## 검증과 다음 작업

`python3.12 -m unittest discover -s tests -v`의 78개 테스트가 로컬에서 통과했다. snapshot·추천 19개, bundle·등록·run 32개, exporter 17개, selector 10개다. 정상 실행·반복 재현, DB 환경변수 없는 subprocess, 도움말/import의 파일·네트워크 접근 금지, checksum·행 수·경로·중복·시간·클러스터 범위·watermark 오류, 자격·작성자 상한·후보 예산·부족분 보충을 확인한다. bundle의 버전·차원·feature 의미, 동시 등록·run ID 경쟁, 실패·중단·변조도 검사한다. GitHub Actions 설정은 추가했지만 원격 CI 실행은 아직 하지 않았다.

| 작업 | 현재 상태 | 다음 산출물 |
| --- | --- | --- |
| REC-001 | 실제 원천·consumer 확인 대기 | 승인된 원천 매핑, 업무 의미·초기 용량 산정 |
| REC-002 | CPU 로컬 골격 구현·검증 | GPU 검증 제외. GPU 의존성 고정·실제 추론은 미완료로 유지하며 서버 변경·SSH 작업 없음 |
| REC-003 | 합성 manifest·reader·bounded exporter 인터페이스 구현·검증 | 실제 SQL·원천 변환, 운영 늦은 입력·동시 변경 일관성 검증 |
| REC-004 | 로컬 계약·등록·run 구현·검증 | 실제 학습 artifact 내부 호환성·backend 정책 및 DB 모델 관계 확인은 별도 |
| REC-006 | 균등 p scorer·가중 selector·분포 artifact 분리 | legacy feature·LightGBM·E0·backend 교차 검증 |
| REC-007 이후 | 미구현 | 프로필 h·양방향 reference, 발행·기존 백엔드·계측 연결 |

다음 로컬 작업은 REC-007의 포트폴리오 h·프로필 후보 계약과 합성 reference다. 합성 fixture로 계속 진행할 수 있으며 실제 E0 재현은 원본 모델·snapshot 확보 후 수행한다. 실제 모델 재현·운영 신선도·추천 품질은 별도 증거가 확보될 때 완료로 바꾼다.
