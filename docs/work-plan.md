# Inpose 추천 구현 작업 계획

기준일: 2026-11-11. 기존 REC 식별자를 유지하고 단순화 구조에 맞춰 범위를 갱신했다. 이번 완료 범위는 **SQL·설계 수정과 파일 수준 확인**이며 DB 적용·runtime 구현·성능 측정은 아니다. 별도 추천 서버를 만들지 않고 기존 백엔드와 연결한다.

## 현재 구현과 후속 범위

CPU 오프라인 CLI, 합성 snapshot·bundle/run 관리, fixture exporter, 전체 p·가중 피드 선택, h·순방향/양방향 프로필 비교와 사진 대시보드는 기존 구현이다. [오프라인 안내](offline-development.md), [선택 안내](extraction-and-selection.md), [프로필 미리보기](profile-preview.md), [서버 검증 기록](server-preview-validation-2026-11-10.md)을 따른다. 과거 테스트 통과 수치는 해당 구현의 기록이며 새 구조의 검증 결과로 쓰지 않는다.

새 계약은 DB top-M·모델별 현재 매핑·관심 generation 공유·head 정책 분리·작성자 기반 프로필·목록 없는 계측이다. 이 경로의 DB writer, backend selector, 배정/로그와 반복 억제는 아직 구현하지 않았다. GPU 실제 추론·성능 검증도 완료로 표시하지 않는다.

## 단계와 진행 조건

| 순서 | 작업 | 필요한 근거 |
| --- | --- | --- |
| 계약·전환 확인 | REC-001, C-01~05·10~12 | 기존 reader/writer·DTO·revision·로그·중복 및 반복 정책 |
| 로컬 데이터·선택 구현 | REC-004~007·011 | 합성 fixture로 먼저 가능, 실제 모델/원천 검증은 별도 |
| 계측 연결 | REC-008~010 | C-07~10의 업무·실험·실제 노출 정의 |
| 적재·서빙 연결 | REC-012~013 | 구 consumer 격리·전환, 모델별 유일성·발행·로그 준비 |
| 평가·운영·출시 | REC-014~018 | 실제 데이터·부하·동시성·계측 증거와 사전 실험 계획 |

원천 데이터 조회는 구체적인 SQL·범위 승인 후 수행한다. 문서의 순서는 운영 실행 승인이 아니다. 기존 4개 테이블 보완과 신규 2개 테이블의 상세 계약은 [저장 스키마](storage-schema.md), API는 [draft-0.5](recommendation-api.md)를 따른다.

## 작업 목록

### REC-001 원천 데이터와 제품 계약 확정

기존 reader/writer·isActive·feedClusterId 의미, 목록 API·사진 DTO·차단·공개·업무 이벤트·실험 로그를 확인한다. feedCluster 모델/피드 중복 처리와 실제 이미지 revision 계약을 정한다. C-05의 페이지 간 반복 억제 방식·기간·최대 제외 수를 확정한다. 용량은 `대상 사용자 × M × 보존 generation`과 `지원 모델별 피드 수의 합`, artifact·인덱스·계측 비용으로 나눈다. 확인하지 않은 규모는 가정으로 표시한다.

### REC-002 오프라인 실행 골격과 의존성 고정

기존 CPU CLI·합성 fixture를 유지한다. DB credentials 없는 실행, 캐시 부재 시 자동 원천 조회 금지, 원본 baseline 보존을 유지한다. GPU 의존성·추론 검증은 별도 실행 범위다.

### REC-003 제한된 snapshot 추출 계약

기존 합성 exporter를 기반으로 원천 adapter·bounded SQL·watermark를 연결한다. PK와 commit 순서 차이, 늦은 로그·중복·누락·부분 실패를 처리한다. 원천 completeThrough를 파일 생성 시각으로 대체하지 않는다. 실제 DB exporter는 후속이다.

### REC-004 모델 bundle과 실험 run 관리

기존 로컬 artifact 검증을 유지하고, generation의 모델 쌍·clusterVersion/K·storedM·preferenceFormatVersion과 head의 servingPolicyVersion을 분리한다. 현재 로컬 bundle v1은 정책을 포함하는 실행 계약이므로 DB 새 계약과 같다고 간주하지 않는다. 새 adapter·형식 버전에서 호환을 검증하고 완료 run을 덮어쓰지 않는다. 필수 원천·허용 지연·feature 의미도 버전화한다.

### REC-005 변경 이미지 임베딩과 군집 할당

이미지 변경을 revision으로 식별하고 모델별 현재 매핑을 독립 갱신한다. feedCreatedAt은 원천 게시 시각이며 owner·사진은 backend가 일괄 조회한다. 구 모델 전체 DELETE/replace를 새 경로에 사용하지 않는다. 원천 revision과 작업 token·조건부 쓰기로 늦은 결과의 덮어쓰기를 방지한다. 새 이미지 모델은 별도 매핑을 유지하며 rollback 모델도 필요한 범위에서 갱신한다.

### REC-006 기존 추천 baseline과 분포 생성 분리

legacy full p와 기존 E0 재현 경로는 보존한다. 별도 `top-m-renormalized-v1` 변환·검증을 추가하고 storedM·rank·합계·retainedMass·full artifact·ready/missing을 연결한다. 합성 검증을 실제 모델 품질 증거로 표현하지 않는다. top20/top50은 같은 top50 데이터에서 정책만 달리할 수 있게 한다.

### REC-007 관심 후보의 작성자 기반 프로필 선택

공통 후보 조회 계약에서 프로필 전용 selector를 만든다. 최종 피드 페이지가 아닌 후보 풀에서 작성자를 중복 제거한 뒤 사람 수 기준으로 선택한다. 여러 클러스터의 동일 작성자는 한 번이며 피드 개수를 사람 점수로 합산하지 않는다. 관심 후보의 현재 유효 피드를 대표 작품으로 사용한다. 고유 작성자 부족·다작 편향·최근 게시 편향·coverage를 비교한다. h와 역방향 p는 초기 선행 조건에서 제외한다.

### REC-008 추천 delivery와 클라이언트 계측

기존 실험·로그 저장소 재사용을 먼저 확인한다. 안정적 배정과 request/delivery·실제 impression·열기·관심 없음을 **listId 없이** 연결한다. 실제 정책·generation·head revision·arm·fallback·typed target·rank·대표 피드를 복원해야 한다. 배정 후 실패·무행동·fallback도 분모에 포함한다. impression은 delivery/item당 고유, 열기는 재열기 원본을 보존하고 CTR에서 고유 집계한다. 후보 목록에 들어간 것과 실제 노출을 구분한다.

### REC-009 업무 이벤트와 성과 label

좋아요·스크랩·팔로우·연락·수락·실제 답장·취소를 성공한 업무 전이에서 원자적으로 기록한다. 재시도 중복과 상태 재전이를 구분한다. 최근 유효 열기 귀속, 48시간 지연 반영, 토큰 대상 검증은 API 계약을 따른다. 시스템 메시지를 답장으로 세지 않는다.

### REC-010 피드백 집계와 사용자 feature 갱신

요청/업무 로그로 첫 사용자와 dirty user를 선정하고 cutoff·receivedAt·watermark를 연결한다. 변경된 feature 의미를 구 ranker에 무검증으로 넣지 않는다. 멱등 재처리·취소·늦은 이벤트를 처리하고 첫 요청/수락한 첫 행동부터 발행까지 6시간 목표를 측정한다. 초기 경로에는 프로필 후보의 역방향 p 생성이 필요하지 않다.

### REC-011 선택 정책과 cold start

head별 선택 정책의 top-N·슬롯·동률·작성자 상한·fallback·반복 억제·대표 피드를 버전화한다. 관심 missing은 동일 자격의 기본 정책으로 처리하고 사용자마다 균등 K행을 저장하지 않는다. Python reference와 backend의 같은 입력·정책 결과를 비교한다. 기존 ReciprocalProfileRanker와 h 기반 E2/E3는 후속 실험으로 보류한다.

### REC-012 관심 generation 적재와 발행

기존 테이블 보완, 신규 recommendAiGeneration·recommendAiHead, top-M writer·검증 manifest·CAS publish/rollback/cleanup을 구현한다. FK 없이 모델 참조·좌표·합계·행 수·형식·예정 사용자 누락을 검사한다. 기존 generationId=NULL 관심 행과 혼합하지 않는다. published 관심은 불변이고 매핑은 현재 상태다. 첫 발행 시각·24시간 신선도 한도를 다른 head 연결이나 rollback으로 초기화하지 않는다. 모든 head·진행 요청·rollback 보존이 끝나야 정리한다. 공용 DB 적재는 구 reader/writer 전환 후다.

### REC-013 기존 백엔드 후보 선택과 추천 조회

안정적 배정 → head·generation 한 번 읽기 → 호환·신선도 → top-M → 모델별 제한 후보 → 현재 자격·revision → 피드/프로필 선택·카드·delivery를 연결한다. 기본 페이지 20·최대 50, 초기 후보 예산 50클러스터·각 100행·누적 5,000행이며 실제 스캔량·왕복·latency는 측정한다. 고정 목록 저장은 하지 않는다. C-05의 반복 억제·페이지 연속성 확정 후 연속 조회를 제공한다. 정상 부족은 짧은 결과·fallback, 필수 DB/검사 실패는 503이다.

### REC-014 오프라인 평가와 실험 비교

full p→top-M의 retained mass·후보 부족·품질을 비교하고 피드/프로필 대상 수를 동일 기준으로 맞춘다. 관심 기반 작성자 선택이 기존 h·양방향과 동일 알고리즘이라고 표현하지 않는다. 실제 정책·mapping snapshot을 고정한 오프라인 reference와 backend를 비교한다. 온라인 주지표·보호 지표·효과 크기·표본·기간·판정은 [실험 계약](algorithm-and-experiments.md#온라인-실험-채택-규칙)에 따라 사전 확정한다. E2/E3는 후속이며 초기 출시 조건이 아니다.

### REC-015 신규 사용자 탐색과 리텐션 실험

실제 노출에 근거한 반복 제한·신규 지원·탐색 예산을 별도 정책으로 검토한다. 푸시는 별도 플래그·기존 동의/발송 경로를 사용한다. 과거 미노출을 실패로 보거나 오프라인 점수만으로 탐색 효과를 판정하지 않는다.

### REC-016 실험 결과 뷰어 확장

기존 full-p/h 대시보드는 비교 도구로 유지한다. 새 구조 구현 시 top-M·retainedMass·공통 후보·작성자 선택·실제 정책을 표시하는 별도 모드를 연결한다. 사진은 기존 media manifest로 확인한다. 이번 SQL·문서 변경으로 화면이 새 경로를 실행한다고 보고하지 않는다.

### REC-017 단일 서버 스케줄링과 복구

이미지 분류·관심 발행·계측 집계의 주기·공통 자원 잠금·lease·retry·백업을 검증한다. 배치 동시 실행 중 기존 업무 부하와 각 페이지 조회 비용을 측정한다. stale revision 경쟁, hot cluster·차단 다수·cold cache·후보 부족, 서버/DB 단절·commit 응답 유실을 포함한다. 3시간 관심 발행·첫 행동 6시간 반영·24시간 유효 기한은 검증 목표이며 성능 보장이 아니다.

### REC-018 Shadow 검증과 제한 출시

실제 consumer 전환, 모델·형식 혼합 거절, 현재 자격·사진·반복 억제, 배정·delivery·실제 노출·행동 연결을 확인한다. rollback은 다음 요청의 데이터/정책 선택만 되돌리며 과거 매핑 재현은 보장하지 않는다. backend 코드 rollback도 별도 검증한다. 사전 표본·관찰 기간·주지표·보호 지표를 만족한 경우에만 확대한다. 운영 변경·실험 실행은 이번 작업에 포함하지 않는다.

## MVP 출시 게이트

| 게이트 | 필요한 증거 |
| --- | --- |
| 전환 | 모델별 유일성·구 reader/writer·실제 DTO·revision 계약 |
| 모델·발행 | top-M 형식·full artifact·합계·누락·모델 관계·CAS·공유 generation 보존 |
| API | 제한 조회·작성자 중복 제거·사진·현재 자격·반복 억제·missing/만료 fallback |
| 계측·실험 | 안정 배정, 실패/무행동 포함 분모, 실제 노출·재열기·귀속·정책 추적 |
| 운영 | 동시 갱신·장애·백업·rollback·유효 기한·실제 부하·반영 지연 |

문서·정적 검사 통과와 운영·품질 검증은 별개다.
