# Inpose 추천 시스템

이 저장소는 건국대학교 컴퓨터공학부 졸업프로젝트 결과물입니다.

물리 서버의 배치가 관심 데이터를 만들고 기존 백엔드가 피드·프로필을 추천하는 설계와 오프라인 구현 저장소입니다.

**2026-11-11 채택 구조:** 전체 관심 p는 artifact에, 상위 M개 재정규화 비중은 DB에 저장합니다. 이미지 모델별 현재 피드 분류는 관심 generation과 독립적으로 갱신합니다. 기존 백엔드는 피드를 비율로 선택하고 프로필은 후보 풀의 작성자를 중복 제거해 선택합니다. h·양방향 점수·고정 추천 목록 저장은 초기 경로에서 제외합니다.

기존 feedAiModel·userFeedAiModel·feedCluster·userFeedCluster를 재사용하고 **recommendAiGeneration·recommendAiHead 두 개**를 새로 둡니다. 여러 영역·실험군이 같은 관심 데이터를 공유하며 head에서 선택 정책을 지정합니다. A/B 배정·실제 노출·행동 저장소는 별도 계약입니다.

- [저장 스키마·관계도](docs/storage-schema.md): 두 신규 테이블과 기존 테이블의 역할, top-M·발행·전환 계약.
- [SQL 변경 기록·권한](sql/README.md): 외래 키 없는 DDL과 `'aiWriter'@'%'` GRANT.
- [MVP 설계](docs/mvp-design.md), [API draft-0.5](docs/recommendation-api.md): 요청마다 후보 선택·사진 응답·계측.
- [열린 계약](docs/open-contracts.md), [작업 계획](docs/work-plan.md): 반복 억제·기존 consumer·로그 등 후속 작업.
- [알고리즘과 실험](docs/algorithm-and-experiments.md), [단순화 검토 이력](docs/recommendation-storage-simplification-proposal-2026-11-11.md).

이번 반영은 **SQL·설계 문서**입니다. 운영 DB 적용·writer·백엔드 연결·새 작성자 기반 selector 구현 완료를 뜻하지 않습니다. 아래 오프라인 도구와 사진 대시보드는 기존 full-p·h·순방향/양방향 비교 구현을 유지합니다.

참조 코드는 [26GraduationProject/teams](https://github.com/26GraduationProject/teams)의 `0d3c2945ea487db95f1468a22a922b8af8db3cbf` 커밋에 고정했습니다. 로컬 복사본은 `references/teams/AI_code/`에 있고, 이 저장소에는 중복 커밋하지 않습니다. 원본 코드는 수정하지 않았습니다.

프로덕션 접근 규칙: 스키마·인덱스 메타데이터는 확인할 수 있습니다. 실제 데이터 조회는 SQL과 조회 범위를 사용자에게 먼저 제시하고 승인받은 뒤 실행합니다. 문서에 포함된 추출·적재·배포 계획은 실행 승인이 아닙니다. 현재 단계에서는 SSH로 대용량 산출물을 가져오지 않습니다.

## 로컬 구현 시작점

REC-002의 CPU 오프라인 골격을 구현했습니다. Python 3.12 이상에서 외부 런타임 의존성·DB 환경변수 없이 실행합니다.

```bash
python3.12 -m inpose_batch validate-snapshot --snapshot tests/fixtures/synthetic/manifest.json
python3.12 -m inpose_batch recommend-offline --snapshot tests/fixtures/synthetic/manifest.json --viewer-id 1 --limit 8
python3.12 -m unittest discover -s tests -v
```

아래는 최초의 합성 균등 피드 baseline 실행 예시입니다. 이후 가중 피드 선택·프로필 비교·캐시 기반 대시보드가 추가됐으며 하단 안내를 따릅니다. 새 DB 구조 발행·서비스 연결·GPU 추론 검증은 완료하지 않았습니다. snapshot reader는 체크섬·행 수·ID·시간·watermark를 검사하고, 추천 결과에 입력 해시와 정책 버전을 남깁니다. [오프라인 개발 안내](docs/offline-development.md)에 입력 계약·선택 규칙·다음 작업을 기록했습니다.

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
