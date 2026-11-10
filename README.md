# Inpose 추천 시스템

물리 서버 한 대에서 기존 이미지 추천 알고리즘을 재사용하고, 피드 추천·프로필 단위 양방향 추천과 공통 피드백 루프를 구현하기 위한 설계 및 작업 계획입니다.

**서빙 구조는 `예약 배치 → 클러스터 분포·매핑 DB → 기존 백엔드의 후보 선택·정렬 → 앱·웹`입니다.** 피드·프로필 모두 사용자 선호 p를 저장하고, 프로필은 포트폴리오 h, 피드는 feed→cluster 매핑을 함께 사용합니다. 기존 백엔드가 피드 비율 배분·프로필 양방향 점수를 계산하고 첫 조회 결과만 userRecommendList에 고정합니다. 사용자별 최종 ID 목록을 배치에서 사전 저장하지 않으며 별도 추천 서버도 만들지 않습니다. 기존 목록 API 재사용을 우선합니다.

기존 feedAiModel·feedCluster·userFeedAiModel·userFeedCluster 네 테이블은 재사용합니다. userFeedCluster를 가중치 있는 p로 보완하고 userProfileCluster에 h를 저장합니다. 핵심 신규 테이블은 userProfileCluster·recommendAiGeneration·recommendAiHead·userRecommendList이며 계측·실험·배치 보조 모델은 별도 작업입니다.

- [저장 스키마와 기존 테이블 재사용](docs/storage-schema.md): 제공된 DDL, 필요한 컬럼·인덱스 보완, 신규 테이블과 호환 전환 순서.
- [프로필·피드 API 계약 초안](docs/recommendation-api.md): 두 영역의 조회, 페이지, 이벤트, 관심 없음, 성과 귀속과 내부 발행 계약.
- [계약 결정과 남은 확인 사항](docs/open-contracts.md): 계약 12개의 채택 규칙, 실제 코드·데이터로 확인할 사항과 진행 조건.
- [MVP 설계](docs/mvp-design.md): 구성 요소, 추천 알고리즘, 데이터 모델, 배치, API, 장애 복구.
- [구현 작업 계획](docs/work-plan.md): 작업 18개, 의존성, 산출물, 완료 기준과 출시 단계.
- [기존 알고리즘과 실험 기준](docs/algorithm-and-experiments.md): 코드 근거, 재사용 범위, 평가 한계, 모델 버전 및 실험 계약.
- [플랜 독립 검토와 처리 결정](docs/plan-review-2026-11-07.md): 지적 13개 중 핵심 5개 묶음 채택, 나머지의 축소·후속 검증 범위와 반영 기록.

문서 기준일은 2026-11-07입니다. 리뷰 후 실험 채택 기준, 신규 첫 세션 fallback, feature 의미 호환성, 입력 신선도, 재열기 귀속과 양쪽 surface의 클러스터 분포 기반 백엔드 선택을 계획에 반영했습니다. API는 draft-0.4입니다. 구현·배포·성능 검증 완료를 뜻하지 않습니다.

참조 코드는 [26GraduationProject/teams](https://github.com/26GraduationProject/teams)의 `0d3c2945ea487db95f1468a22a922b8af8db3cbf` 커밋에 고정했습니다. 로컬 복사본은 `references/teams/AI_code/`에 있고, 이 저장소에는 중복 커밋하지 않습니다. 원본 코드는 수정하지 않았습니다.

프로덕션 접근 규칙: 스키마·인덱스 메타데이터는 확인할 수 있습니다. 실제 데이터 조회는 SQL과 조회 범위를 사용자에게 먼저 제시하고 승인받은 뒤 실행합니다. 문서에 포함된 추출·적재·배포 계획은 실행 승인이 아닙니다. 현재 단계에서는 SSH로 대용량 산출물을 가져오지 않습니다.

## 로컬 구현 시작점

REC-002의 CPU 오프라인 골격을 구현했습니다. Python 3.12 이상에서 외부 런타임 의존성·DB 환경변수 없이 실행합니다.

```bash
python3.12 -m inpose_batch validate-snapshot --snapshot tests/fixtures/synthetic/manifest.json
python3.12 -m inpose_batch recommend-offline --snapshot tests/fixtures/synthetic/manifest.json --viewer-id 1 --limit 8
python3.12 -m unittest discover -s tests -v
```

현재 추천은 **합성 데이터 전용 균등 분포 피드 baseline**입니다. 실제 LightGBM 모델 재현(E0), 프로필 추천, DB 발행, 서비스 연동과 GPU 검증은 아직 구현·완료하지 않았습니다. snapshot reader는 체크섬·행 수·ID·시간·watermark를 검사하고, 추천 결과에 입력 해시와 정책 버전을 남깁니다. [오프라인 개발 안내](docs/offline-development.md)에 입력 계약·선택 규칙·다음 작업을 기록했습니다.

REC-004의 로컬 bundle 검증·불변 등록·run 기록도 구현했습니다. GPU 검증은 사용자 요청에 따라 이번 진행 범위에서 제외했습니다.

```bash
python3.12 -m inpose_batch validate-bundle --bundle tests/fixtures/bundle/manifest.json --snapshot tests/fixtures/synthetic/manifest.json
python3.12 -m inpose_batch run-offline --bundle tests/fixtures/bundle/manifest.json --snapshot tests/fixtures/synthetic/manifest.json --viewer-id 1 --limit 8 --runs-dir runs --dependency-lock requirements.lock
```

`run-offline`은 새 UUID로 실행을 기록합니다. 입력·코드·lock·결과를 보존하고 같은 run ID를 재사용하지 않습니다. 학습 모델 bundle은 파일 해시와 선언된 호환성까지만 검사하며 실제 추론 검증을 뜻하지 않습니다. [bundle과 run 계약](docs/bundles-and-runs.md)에 등록·조회 명령, 실패 처리와 구현 한계를 정리했습니다.

이어서 `export-fixture`로 제한된 합성 snapshot 추출, `build-preference`로 전체 p 생성, `select-feeds`로 분포 기반 피드 선택을 실행할 수 있습니다. 기존 uniform 결과는 유지하며 가중 selector fixture를 추가했습니다. 전체 테스트는 78개입니다. [제한 추출과 선택 안내](docs/extraction-and-selection.md)에 실행 예시와 실제 원천·E0 연결의 남은 범위를 기록했습니다.

## 프로필 추천 미리보기 (2026-11-10)

포트폴리오 h 생성·제한 후보 검색·같은 후보의 순방향/양방향 비교와 사진 카드 대시보드를 추가했습니다. [프로필 미리보기 안내](docs/profile-preview.md)에 CLI·서버 캐시 연결·사진 manifest·검증 한계를 정리했습니다.

```bash
python3.12 -m inpose_batch serve-dashboard --snapshot tests/fixtures/profiles/manifest.json --context tests/fixtures/profiles/context.json --port 8765
```

[신규 테이블·기존 컬럼 보완·aiWriter 권한 SQL](sql/README.md)은 `004_setup_recommendation_ai_writer.sql` 하나로 통합했습니다. 2026-11-10 운영 스키마를 읽기 전용으로 확인했으며, userFeedCluster의 기존 `ratio`·`clusterRank`를 재사용합니다. 격리된 MySQL 검증과 운영 적용은 구분하며, 운영 DB 변경은 실행하지 않았습니다.
