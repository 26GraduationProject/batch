# Inpose 추천 시스템

물리 서버 한 대에서 기존 이미지 추천 알고리즘을 재사용하고, 피드 추천·프로필 단위 양방향 추천과 공통 피드백 루프를 구현하기 위한 설계 및 작업 계획입니다.

**서빙 구조는 `예약 배치 → 클러스터 분포·매핑 DB → 기존 백엔드의 후보 선택·정렬 → 앱·웹`입니다.** 피드·프로필 모두 사용자 선호 p를 저장하고, 프로필은 포트폴리오 h, 피드는 feed→cluster 매핑을 함께 사용합니다. 기존 백엔드가 피드 비율 배분·프로필 양방향 점수를 계산하고 첫 조회 결과만 recList에 고정합니다. 사용자별 최종 ID 목록을 배치에서 사전 저장하지 않으며 별도 추천 서버도 만들지 않습니다. 기존 목록 API 재사용을 우선합니다.

기존 feedAiModel·feedCluster·userFeedAiModel·userFeedCluster 네 테이블은 재사용합니다. userFeedCluster를 가중치 있는 p로 보완하고 userPortfolioCluster에 h를 저장합니다. 핵심 신규 테이블은 userPortfolioCluster·recGeneration·recHead·recList이며 계측·실험·배치 보조 모델은 별도 작업입니다.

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
