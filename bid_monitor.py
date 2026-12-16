"""나라장터 입찰공고 모니터 (프로젝트용 초안)

하는 일
  1) 공공데이터포털 '나라장터 입찰공고정보서비스' API로 최근 공고를 조회
  2) 이미 본 공고(DB에 저장된 것)는 건너뛰고, 새로 올라온 공고만 골라냄
  3) 공고명에 키워드가 들어 있으면 알림(화면 출력 + new_bids.csv 기록)

처음 실행할 때는 '기준선'만 만듭니다. 지금 올라와 있는 공고를 전부
'이미 본 것'으로 저장하고 알림은 보내지 않습니다. 두 번째 실행부터 새 공고만 알립니다.

준비
  pip install requests
  인증키는 코드에 쓰지 말고 환경변수 G2B_SERVICE_KEY 에 넣으세요.
  (Windows PowerShell)  $env:G2B_SERVICE_KEY="발급받은_일반인증키(Decoding)"

메일 발송용 환경변수 (웹메일 SMTP 설정 화면에서 확인)
  $env:MAIL_HOST="SMTP서버주소"   $env:MAIL_PORT="465"
  $env:MAIL_USER="보내는계정"     $env:MAIL_PASSWORD="비밀번호"
  $env:MAIL_TO="받을본인회사메일"   (참조 recipient@example.com 은 코드에 들어 있음)
메일 설정만 먼저 시험: python bid_monitor.py --testmail
"""
import csv
import os
import smtplib
import sqlite3
import sys
from datetime import datetime, timedelta
from email.message import EmailMessage

import requests
from pathlib import Path
from dotenv import load_dotenv
# ---------------------------------------------------------------- 설정
load_dotenv(Path(__file__).with_name(".env"), override=True)

SERVICE_KEY = os.environ.get("G2B_SERVICE_KEY", "")

# TODO: 공공데이터포털 '활용가이드/상세 페이지'의 요청 주소와 반드시 대조하세요.
BASE_URL = "https://apis.data.go.kr/1230000/ad/BidPublicInfoService02"
OPERATIONS = {
    "물품": "getBidPblancListInfoThng02",
    "용역": "getBidPblancListInfoServc02",
    "공사": "getBidPblancListInfoCnstwk02",
}

LOOKBACK_HOURS = 36   # 조회 기간을 겹치게 잡아 누락 방지 (중복은 DB가 걸러냄)
PAGE_SIZE = 100
DB_PATH = "bids.db"
CSV_PATH = "new_bids.csv"

# 이메일 설정: 비밀번호 등은 코드에 쓰지 말고 환경변수로 넣으세요.
MAIL_HOST = os.environ.get("MAIL_HOST", "")          # SMTP 서버 주소
MAIL_PORT = int(os.environ.get("MAIL_PORT", "465"))  # 465(SSL) 또는 587(STARTTLS)
MAIL_USER = os.environ.get("MAIL_USER", "")          # 보내는 계정(보통 메일 주소)
MAIL_PASSWORD = os.environ.get("MAIL_PASSWORD", "")
# 받는 사람(본인 회사 메일). 여러 명이면 쉼표로 구분
MAIL_TO = [a.strip() for a in os.environ.get("MAIL_TO", "").split(",") if a.strip()]
MAIL_CC = []                   # 참조

# 핵심 키워드: 하나라도 들어 있으면 알림
CORE = [
    # 포트폴리오용 예시 키워드입니다. 실제 사용 목적에 맞게 바꿔 주세요.
    "인공지능", "데이터 분석", "정보 시스템", "소프트웨어 개발",
]
# 확장 키워드: 제외어가 없을 때만 알림
EXTENDED = [
    "클라우드", "업무 자동화", "정보 보안", "빅데이터",
]
# 확장 키워드에만 적용되는 제외어 (통신용 광케이블 공사 등 노이즈 차단)
EXCLUDE = [
    "교육 자료", "홍보 자료",
]

URGENT_DAYS = 5       # 기준 마감이 이 일수 이내면 '급함' 표시


# ---------------------------------------------------------------- API 조회
def notice_exists(no, order, kind=None):
    """공고번호와 차수로 나라장터 API에서 현재 조회되는지 확인한다."""
    kinds = [kind] if kind in OPERATIONS else list(OPERATIONS)
    for candidate_kind in kinds:
        params = {
            "serviceKey": SERVICE_KEY,
            "pageNo": 1,
            "numOfRows": 100,
            "type": "json",
            "inqryDiv": "2",
            "bidNtceNo": no,
            "bidNtceOrd": order,
        }
        res = requests.get(
            f"{BASE_URL}/{OPERATIONS[candidate_kind]}",
            params=params,
            timeout=30,
        )
        if not res.ok:
            raise RuntimeError(f"공고 존재 확인 API HTTP {res.status_code}")
        response = res.json().get("response", {})
        header = response.get("header", {})
        if header.get("resultCode") != "00":
            raise RuntimeError(
                f"공고 존재 확인 API 오류 {header.get('resultCode')}: "
                f"{header.get('resultMsg')}"
            )
        body = response.get("body", {})
        items = body.get("items") or []
        if isinstance(items, dict):
            items = items.get("item", [])
        if isinstance(items, dict):
            items = [items]
        for item in items:
            if (str(item.get("bidNtceNo", "")) == no
                    and str(item.get("bidNtceOrd", "")) == order):
                return True
    return False


def fetch(op, begin, end):
    """한 업무구분(물품/용역/공사)의 공고를 전부 가져온다."""
    items, page = [], 1
    while True:
        params = {
            "serviceKey": SERVICE_KEY,
            "pageNo": page,
            "numOfRows": PAGE_SIZE,
            "type": "json",
            "inqryDiv": "1",  # 1: 공고(등록)일시 기준 조회
            "inqryBgnDt": begin.strftime("%Y%m%d%H%M"),
            "inqryEndDt": end.strftime("%Y%m%d%H%M"),
        }
        res = requests.get(f"{BASE_URL}/{op}", params=params, timeout=30)
        if not res.ok:
            print(f"API 응답: HTTP {res.status_code}")
            print(res.text[:1000])
            raise SystemExit("요청을 중단했습니다.")
        res.raise_for_status()
        data = res.json()["response"]
        header = data["header"]
        if header.get("resultCode") != "00":
            raise RuntimeError(f"API 오류 {header.get('resultCode')}: {header.get('resultMsg')}")
        body = data["body"]
        batch = body.get("items") or []
        if isinstance(batch, dict):          # {"item": [...]} 형태 대응
            batch = batch.get("item", [])
        if isinstance(batch, dict):          # 1건만 올 때 대응
            batch = [batch]
        items += batch
        if page * PAGE_SIZE >= int(body.get("totalCount", 0)):
            break
        page += 1
    return items


# ---------------------------------------------------------------- 판정/표시
def classify(title):
    t = title.lower()
    if any(k.lower() in t for k in CORE):
        return "핵심"
    if any(k.lower() in t for k in EXTENDED) and not any(x.lower() in t for x in EXCLUDE):
        return "확장"
    return None


def parse_dt(text):
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(text.strip(), fmt)
        except ValueError:
            pass
    return None


def deadline(item):
    """신청(참가자격등록) 마감이 있으면 그것, 없으면 입찰마감을 기준으로 쓴다."""
    # TODO: 필드명은 활용가이드의 '출력결과' 표와 대조해서 확인하세요.
    for field, label in (("bidQlfctRgstDt", "신청마감"), ("bidClseDt", "입찰마감")):
        dt = parse_dt(item.get(field) or "")
        if dt:
            return label, dt
    return "마감 미확인", None


def expiry_deadline(item):
    """DB 정리 시 공고가 완전히 마감된 시점으로 쓸 가장 늦은 마감."""
    dates = [
        parse_dt(item.get(field) or "")
        for field in ("bidQlfctRgstDt", "bidClseDt")
    ]
    dates = [dt for dt in dates if dt]
    return max(dates) if dates else None


def send_mail(rows):
    """새 공고를 한 통으로 모아 메일 발송. 실패하면 예외가 발생한다."""
    if not (MAIL_HOST and MAIL_USER and MAIL_PASSWORD and MAIL_TO):
        print("메일 설정(MAIL_HOST/MAIL_USER/MAIL_PASSWORD/MAIL_TO)이 없어 메일은 보내지 않습니다.")
        return
    core = [r["text"] for r in rows if r["tier"] == "핵심"]
    ext = [r["text"] for r in rows if r["tier"] == "확장"]
    parts = []
    if core:
        parts.append("■ 핵심 키워드 공고\n\n" + "\n\n".join(core))
    if ext:
        parts.append("■ 시장·적용 분야 키워드 공고\n\n" + "\n\n".join(ext))

    msg = EmailMessage()
    msg["Subject"] = f"[입찰공고 알림] 새 공고 {len(rows)}건 (핵심 {len(core)} / 확장 {len(ext)})"
    msg["From"] = MAIL_USER
    msg["To"] = ", ".join(MAIL_TO)
    msg["Cc"] = ", ".join(MAIL_CC)
    msg.set_content("\n\n".join(parts))

    if MAIL_PORT == 465:
        with smtplib.SMTP_SSL(MAIL_HOST, MAIL_PORT, timeout=30) as smtp:
            smtp.login(MAIL_USER, MAIL_PASSWORD)
            smtp.send_message(msg)
    else:
        with smtplib.SMTP(MAIL_HOST, MAIL_PORT, timeout=30) as smtp:
            smtp.starttls()
            smtp.login(MAIL_USER, MAIL_PASSWORD)
            smtp.send_message(msg)


def notify(rows):
    """메일 발송 → CSV 기록 → 화면 출력. 메일이 실패하면 예외로 멈춘다."""
    send_mail(rows)
    new_file = not os.path.exists(CSV_PATH)
    with open(CSV_PATH, "a", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(["확인시각", "공고일시", "구분", "등급", "표시", "공고번호", "차수",
                        "공고명", "기관", "마감기준", "마감일시", "남은일", "링크"])
        for r in rows:
            w.writerow(r["csv"])
            print(r["text"])


# ---------------------------------------------------------------- 메인
def main():
    if "--testmail" in sys.argv:  # python bid_monitor.py --testmail : 메일 설정만 확인
        send_mail([{"tier": "핵심", "text": "[테스트] 입찰공고 알림 메일 발송 확인용입니다."}])
        print("테스트 메일 발송을 시도했습니다. 받는 사람과 참조 메일함을 확인하세요.")
        return

    if not SERVICE_KEY:
        raise SystemExit("환경변수 G2B_SERVICE_KEY 에 인증키를 먼저 넣어 주세요.")

    now = datetime.now()
    begin = now - timedelta(hours=LOOKBACK_HOURS)

    db = sqlite3.connect(DB_PATH)
    db.execute("CREATE TABLE IF NOT EXISTS seen ("
               "no TEXT, ord TEXT, first_seen TEXT, deadline TEXT, kind TEXT, PRIMARY KEY (no, ord))")
    columns = {row[1] for row in db.execute("PRAGMA table_info(seen)")}
    if "deadline" not in columns:
        db.execute("ALTER TABLE seen ADD COLUMN deadline TEXT")
    if "kind" not in columns:
        db.execute("ALTER TABLE seen ADD COLUMN kind TEXT")

    db.execute("CREATE TABLE IF NOT EXISTS monitor_state (key TEXT PRIMARY KEY, value TEXT)")
    baseline = db.execute(
        "SELECT value FROM monitor_state WHERE key='baseline_complete'"
    ).fetchone()
    first_run = baseline is None and db.execute(
        "SELECT COUNT(*) FROM seen"
    ).fetchone()[0] == 0

    # 첫 실행을 기준선으로 한 번만 처리하고, DB 정리 후에도 기준선을 잊지 않는다.
    if baseline is not None:
        first_run = False

    # 7일마다 마감된 공고를 번호로 재조회한다. API 오류가 나면 정리는 미루고 공고 감시는 계속한다.
    last_cleanup = db.execute(
        "SELECT value FROM monitor_state WHERE key='last_expired_cleanup'"
    ).fetchone()
    if last_cleanup is None:
        db.execute(
            "INSERT INTO monitor_state(key, value) VALUES('last_expired_cleanup', ?)",
            (now.isoformat(),),
        )
    else:
        try:
            last_cleanup_at = datetime.fromisoformat(last_cleanup[0])
        except (TypeError, ValueError):
            last_cleanup_at = datetime.min
        if now - last_cleanup_at >= timedelta(days=7):
            try:
                candidates = db.execute(
                    "SELECT no, ord, kind FROM seen "
                    "WHERE deadline IS NOT NULL AND deadline < ?",
                    (now.isoformat(),),
                ).fetchall()
                removed = 0
                for old_no, old_order, old_kind in candidates:
                    if not notice_exists(old_no, old_order, old_kind):
                        db.execute(
                            "DELETE FROM seen WHERE no=? AND ord=?",
                            (old_no, old_order),
                        )
                        removed += 1
                db.execute(
                    "UPDATE monitor_state SET value=? WHERE key='last_expired_cleanup'",
                    (now.isoformat(),),
                )
                print(f"주간 DB 정리: 나라장터에서 조회되지 않는 공고 {removed}건 삭제")
            except Exception as exc:
                print(f"주간 DB 정리를 미뤘습니다(API 확인 실패): {exc}")
    alerts = []
    for kind, op in OPERATIONS.items():
        for item in fetch(op, begin, now):
            no = str(item.get("bidNtceNo", ""))
            order = str(item.get("bidNtceOrd", ""))
            if not no:
                continue
            label, dt = deadline(item)
            expiry = expiry_deadline(item)
            existing = db.execute(
                "SELECT 1 FROM seen WHERE no=? AND ord=?", (no, order)
            ).fetchone()
            if existing:
                db.execute(
                    "UPDATE seen SET deadline=COALESCE(deadline, ?), "
                    "kind=COALESCE(kind, ?) WHERE no=? AND ord=?",
                    (expiry.isoformat() if expiry else None, kind, no, order),
                )
                continue
            is_revision = db.execute("SELECT 1 FROM seen WHERE no=?", (no,)).fetchone() is not None
            db.execute(
                "INSERT INTO seen(no, ord, first_seen, deadline, kind) VALUES (?,?,?,?,?)",
                (no, order, now.isoformat(), expiry.isoformat() if expiry else None, kind),
            )
            if first_run:
                continue  # 기준선 만들기: 알림 없음

            title = item.get("bidNtceNm", "")
            tier = classify(title)
            if not tier:
                continue

            label, dt = deadline(item)
            days_left = (dt - now).days if dt else None
            flag = "급함" if days_left is not None and days_left <= URGENT_DAYS else ""
            tag = "정정/재공고" if is_revision else "신규"
            org = item.get("dminsttNm") or item.get("ntceInsttNm") or ""
            link = item.get("bidNtceDtlUrl") or ""
            dt_text = dt.strftime("%m/%d %H:%M") if dt else "-"
            left_text = f"D-{days_left}" if days_left is not None else "-"
            posted = item.get("bidNtceDt") or ""  # TODO: 공고일시 필드명을 활용가이드와 대조
            alerts.append({
                "tier": tier,
                "text": f"[{tag}]{'[' + flag + ']' if flag else ''} {title}\n"
                        f"   {kind} | {org} | 공고 {posted or '-'}\n"
                        f"   {label} {dt_text} ({left_text})\n   {link}",
                "csv": [now.strftime("%Y-%m-%d %H:%M"), posted, kind, tier,
                        f"{tag} {flag}".strip(), no, order, title, org,
                        label, dt_text, left_text, link],
            })

    if first_run:
        print("처음 실행: 현재 공고를 기준선으로 저장했습니다. 다음 실행부터 새 공고만 알립니다.")
    elif alerts:
        print(f"새 공고 {len(alerts)}건")
        # 메일 발송이 실패하면 예외가 나서 아래 commit이 실행되지 않는다.
        # → 공고를 '본 것'으로 저장하지 않으므로 다음 실행 때 다시 알림을 시도한다.
        notify(alerts)
    else:
        print("새로 올라온 관련 공고가 없습니다.")

    db.execute(
        "INSERT OR REPLACE INTO monitor_state(key, value) VALUES('baseline_complete', '1')"
    )
    db.commit()
    db.close()


if __name__ == "__main__":
    main()
