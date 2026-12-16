# 나라장터 입찰공고 모니터

나라장터 공개 API에서 새 입찰공고를 주기적으로 확인하고, 설정한 키워드와 일치하는 공고를 이메일로 모아 알려주는 Python 자동화 예제입니다.

## 주요 기능

- 물품·용역·공사 공고 조회
- 핵심 키워드와 확장 키워드 분류, 제외어 적용
- 최근 36시간 조회와 SQLite 중복 방지로 실행 사이 누락을 줄임
- 첫 실행에서 기준선을 만들고, 이후 발견한 새 공고만 알림
- 한 번 실행에서 찾은 공고를 한 통의 이메일로 묶어 전송
- CSV 알림 이력 기록
- 마감일이 지난 기록은 주 1회 공고번호로 API를 재조회하고, 응답에서 찾을 수 없는 경우에만 SQLite에서 정리

> API가 과거 공고를 계속 제공하면 DB 기록도 남습니다. 이 정리는 나라장터 웹 화면의 노출 여부를 스크래핑하는 기능이 아니라, 공개 API의 공고번호 조회 결과를 기준으로 동작합니다.

## 실행 흐름

1. 공개 API에서 최근 공고를 조회합니다.
2. SQLite의 seen 테이블로 이미 확인한 공고번호·차수를 거릅니다.
3. 새 공고명을 키워드 규칙에 대조합니다.
4. 일치 공고가 있으면 한 통의 메일과 new_bids.csv에 기록합니다.
5. 예약 실행은 Windows 작업 스케줄러에서 하루 두 번 설정할 수 있습니다.

첫 실행은 기존 공고를 기준선으로 저장하고 알림을 보내지 않습니다. 예약 작업의 시작 위치를 프로젝트 폴더로 지정해야 동일한 bids.db를 계속 사용합니다.

## 준비

- Python 3.10 이상
- 공공데이터포털 나라장터 입찰공고정보서비스 활용 신청 및 인증키
- SMTP 발송 계정과 수신 주소

## 설치와 설정 (Windows PowerShell)

    py -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -r requirements.txt
    Copy-Item .env.example .env

.env를 열고 발급받은 인증키와 메일 설정을 입력합니다. .env는 Git에 올리지 마세요.

    G2B_SERVICE_KEY=여기에_발급받은_인증키
    MAIL_HOST=smtp.example.com
    MAIL_PORT=465
    MAIL_USER=보내는계정@example.com
    MAIL_PASSWORD=메일_비밀번호
    MAIL_TO=받는사람@example.com

메일 설정 확인:

    .\.venv\Scripts\python.exe bid_monitor.py --testmail

모니터 실행:

    .\.venv\Scripts\python.exe bid_monitor.py

## 키워드 변경

bid_monitor.py의 CORE, EXTENDED, EXCLUDE 목록은 공개용 예시입니다. 실제 사용 목적에 맞는 키워드로 바꿔 주세요.

## 예약 실행

Windows 작업 스케줄러에서 하루 두 개의 트리거(예: 오전 9시, 오후 3시)를 추가합니다.

- 프로그램: .venv\Scripts\python.exe의 전체 경로
- 인수: bid_monitor.py
- 시작 위치: 이 프로젝트 폴더의 전체 경로

## 로컬 데이터와 비밀정보

- .env: API 및 메일 인증정보
- bids.db: 확인한 공고 번호와 상태
- new_bids.csv: 알림 이력

위 파일은 .gitignore에서 제외합니다. 실제 키, 계정, 공고 데이터, 회사 전용 키워드는 저장소나 README, 화면 캡처에 포함하지 마세요.

## 구성

    bid_monitor.py     조회·필터·알림 로직
    .env.example       비밀정보가 없는 설정 템플릿
    requirements.txt   Python 의존성
    .gitignore         비밀정보와 로컬 데이터를 제외

## API 안내

[공공데이터포털: 조달청 나라장터 입찰공고정보서비스](https://www.data.go.kr/data/15129394/openapi.do)

이 저장소는 포트폴리오용 예제이며 특정 회사의 공식 제품이나 서비스가 아닙니다.