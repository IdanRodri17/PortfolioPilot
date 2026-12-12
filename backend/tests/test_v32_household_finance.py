"""V32: household finance — importers, logic, reminders and the API.

The API tests run the real handlers against an in-memory SQLite DB. Postgres
JSONB is compiled as plain JSON for SQLite here only (a test shim).
"""

import asyncio
import base64
import io
import zipfile
from datetime import date

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db import finance_models as fm
from app.db.models import DeliveryPreference, Portfolio, PortfolioSnapshot, User
from app.finance import logic
from app.finance.parsers import (
    ImportFormatError,
    mask_ref,
    parse_date,
    parse_pct,
    parse_period,
    parse_upload,
    read_table,
    template_csv,
)
from app.finance.render import finance_brief_lines, render_reminders_telegram


@compiles(JSONB, "sqlite")
def _jsonb_sqlite(type_, compiler, **kw):  # test shim
    return "JSON"


# ─── helpers ─────────────────────────────────────────────────────────────────


def make_xlsx(rows: list[list[str]]) -> bytes:
    """A minimal valid .xlsx with inline strings (what Excel would also read)."""

    def col(i):
        s = ""
        i += 1
        while i:
            i, r = divmod(i - 1, 26)
            s = chr(65 + r) + s
        return s

    sheet_rows = []
    for r, row in enumerate(rows, start=1):
        cells = "".join(
            f'<c r="{col(c)}{r}" t="inlineStr"><is><t>{v}</t></is></c>' for c, v in enumerate(row)
        )
        sheet_rows.append(f'<row r="{r}">{cells}</row>')
    sheet = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{''.join(sheet_rows)}</sheetData></worksheet>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("xl/workbook.xml", "<workbook/>")
        z.writestr("xl/worksheets/sheet1.xml", sheet)
    return buf.getvalue()


HAR_ROWS = [
    ["דוח הר הביטוח"],
    ["תעודת זהות", "ענף ראשי", "ענף (משני)", "סוג מוצר", "חברה", "תקופת ביטוח", "פרמיה בש\"ח", "סוג פרמיה", "מספר פוליסה", "סיווג תכנית"],
    ["012345678", "ביטוח בריאות", "ניתוחים", "פרט", "הראל", "01/01/2024 - 31/12/2026", "120.5", "חודשית", "11223344", "פרט"],
    ["012345678", "ביטוח בריאות", "ניתוחים", "קבוצתי", "מגדל", "01/03/2025 - 28/02/2027", "1,200", "שנתית", "99887766", "קבוצתי"],
]

MISLAKA_ROWS = [
    ["שם החברה המנהלת", "סוג מוצר", "מספר פוליסה/חשבון", "מסלול השקעה", "סטטוס", "סה\"כ חיסכון", "דמי ניהול מהפקדה", "דמי ניהול מצבירה", "תאריך הצטרפות", "תאריך הפקדה אחרונה", "תאריך נכונות"],
    ["מגדל", "קרן פנסיה מקיפה", "5551234", "מסלול לבני 50 ומטה", "פעיל", "123,456.78", "1.5%", "0.22%", "01/07/2026", "01/11/2026", "30/11/2026"],
    ["אלטשולר שחם", "קרן השתלמות", "777000", "מניות", "פעיל", "45000", "0", "0.0065", "15/01/2020", "01/11/2026", "30/11/2026"],
    ["הפניקס", "קופת גמל", "4242", "כללי", "לא פעיל", "8000", "", "1.05", "01/01/2018", "01/01/2022", "30/11/2026"],
    ["סה\"כ", "", "", "", "", "176456.78", "", "", "", "", ""],
]

MISLAKA_XML = """<?xml version="1.0" encoding="UTF-8"?>
<Mimshak xmlns="http://www.swiftness.co.il/mivneachid/holdings">
  <YeshutLakoach><MISPAR-ZIHUI-LAKOACH>123456782</MISPAR-ZIHUI-LAKOACH></YeshutLakoach>
  <YeshutYatzran>
    <SHEM-YATZRAN>מגדל</SHEM-YATZRAN>
    <Mutzarim><Mutzar>
      <SHEM-TOCHNIT>מגדל מקפת אישית - קרן פנסיה</SHEM-TOCHNIT>
      <HeshbonotOPolisot><HeshbonOPolisa>
        <MISPAR-POLISA-O-HESHBON>9988776655</MISPAR-POLISA-O-HESHBON>
        <TOTAL-CHISACHON-MTZBR>100000</TOTAL-CHISACHON-MTZBR>
        <YITRAT-PITZUIM>30000</YITRAT-PITZUIM>
        <TAARICH-NECHONUT>20261130</TAARICH-NECHONUT>
        <SHEUR-DMEI-NIHUL-HAFKADA>1.2</SHEUR-DMEI-NIHUL-HAFKADA>
        <SHEUR-DMEI-NIHUL-TZVIRA>0.15</SHEUR-DMEI-NIHUL-TZVIRA>
      </HeshbonOPolisa></HeshbonotOPolisot>
    </Mutzar></Mutzarim>
  </YeshutYatzran>
</Mimshak>""".encode()


# ─── parsers ─────────────────────────────────────────────────────────────────


def test_har_habituach_xlsx_is_parsed_and_drops_national_id():
    out = parse_upload("harb.xlsx", make_xlsx(HAR_ROWS))
    assert out["kind"] == "insurance" and len(out["rows"]) == 2
    p = out["rows"][0]
    assert p["provider"] == "הראל" and p["main_branch"] == "ביטוח בריאות"
    assert p["policy_ref"] == "***3344"
    assert p["start_date"] == date(2024, 1, 1) and p["end_date"] == date(2026, 12, 31)
    assert p["premium_ils"] == 120.5 and p["premium_period"] == "monthly"
    assert out["rows"][1]["premium_period"] == "annual" and out["rows"][1]["premium_ils"] == 1200
    assert "012345678" not in repr(out)


def test_har_habituach_html_xls_export_is_supported():
    html = "<html><body><table>" + "".join(
        "<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in HAR_ROWS
    ) + "</table></body></html>"
    out = parse_upload("harb.xls", html.encode("utf-8"))
    assert out["kind"] == "insurance" and len(out["rows"]) == 2


def test_mislaka_excel_maps_kinds_fees_and_skips_totals():
    out = parse_upload("mislaka.xlsx", make_xlsx(MISLAKA_ROWS))
    rows = out["rows"]
    assert out["kind"] == "savings" and len(rows) == 3
    pension, study, gemel = rows
    assert pension["kind"] == "pension" and pension["balance_ils"] == pytest.approx(123456.78)
    assert pension["fee_deposit_pct"] == 1.5 and pension["fee_balance_pct"] == 0.22
    assert pension["account_ref"] == "***1234" and pension["opened_date"] == date(2026, 7, 1)
    assert study["kind"] == "hishtalmut" and study["fee_balance_pct"] == pytest.approx(0.65)
    assert gemel["kind"] == "gemel" and gemel["is_active"] is False


def test_mislaka_xml_best_effort():
    out = parse_upload("report.xml", MISLAKA_XML)
    [a] = out["rows"]
    assert a["provider"] == "מגדל" and a["kind"] == "pension"
    assert a["balance_ils"] == 100000 and a["severance_ils"] == 30000
    assert a["balance_date"] == date(2026, 11, 30)
    assert a["fee_deposit_pct"] == 1.2 and a["fee_balance_pct"] == 0.15
    assert a["account_ref"] == "***6655"
    assert "123456782" not in repr(out)


def test_csv_template_round_trips():
    for kind in ("savings", "insurance"):
        out = parse_upload(f"{kind}.csv", template_csv(kind).encode("utf-8"))
        assert out["kind"] == kind and len(out["rows"]) == 1


def test_unsupported_files_get_clear_errors():
    with pytest.raises(ImportFormatError, match="xls"):
        read_table("old.xls", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"0" * 100)
    with pytest.raises(ImportFormatError, match="ZIP"):
        parse_upload("bundle.zip", b"PK\x03\x04")
    with pytest.raises(ImportFormatError):
        parse_upload("x.csv", "a,b\n1,2\n".encode())


def test_value_helpers():
    assert parse_date("46000") == date(2025, 12, 9)  # Excel serial
    assert parse_date("2026-11-30") == date(2026, 11, 30)
    assert parse_period("01.01.2025 עד 31.12.2025") == (date(2025, 1, 1), date(2025, 12, 31))
    assert parse_pct("0.0022") == pytest.approx(0.22) and parse_pct("1.5") == 1.5
    assert mask_ref("***1234") == "***1234" and mask_ref("12-3456-78") == "***5678"
    assert mask_ref("", "a", "b") == mask_ref(None, "a", "b")


# ─── logic ───────────────────────────────────────────────────────────────────

M = [{"id": 1, "display_name": "עידן"}, {"id": 2, "display_name": "רביד"}]


def _acc(**kw):
    base = {"id": 1, "member_id": 1, "kind": "pension", "provider": "מגדל", "account_ref": "***1"}
    base.update(kw)
    return base


def test_reserve_credit_points_table():
    assert logic.reserve_credit_points(2025, 29) == 0
    assert logic.reserve_credit_points(2025, 30) == 0.5
    assert logic.reserve_credit_points(2026, 45) == 0.75
    assert logic.reserve_credit_points(2026, 57) == 1.25
    assert logic.reserve_credit_points(2026, 120) == 4
    assert logic.reserve_credit_points(2027, 20) == 0.75
    assert logic.reserve_credit_points(2027, 31) == 1.25
    assert logic.reserve_credit_points(2024, 100) == 0


def test_summary_totals_and_growth():
    accounts = [
        _acc(balance_ils=100.0, monthly_deposit_ils=10.0, prev_balance_ils=90.0),
        _acc(id=2, member_id=2, kind="hishtalmut", balance_ils=50.0),
    ]
    policies = [{"member_id": 2, "premium_ils": 1200.0, "premium_period": "annual"}]
    s = logic.summarize(M, accounts, policies)
    assert s["household"]["savings_total_ils"] == 150
    assert s["household"]["by_kind"] == {"pension": 100, "hishtalmut": 50}
    assert s["household"]["monthly_premiums_ils"] == 100
    assert s["household"]["growth_ils"] == 10 and s["household"]["growth_known"]


def test_flags():
    today = date(2026, 12, 11)
    accounts = [
        _acc(fee_deposit_pct=2.5, fee_balance_pct=0.1, balance_ils=1.0, balance_date=date(2026, 1, 1)),
        _acc(id=2, balance_ils=5.0, last_deposit_date=date(2025, 1, 1)),
        _acc(id=3, kind="hishtalmut", opened_date=date(2020, 1, 1), balance_ils=1.0),
    ]
    policies = [
        {"id": 1, "member_id": 1, "main_branch": "בריאות", "sub_branch": "ניתוחים", "provider": "הראל", "policy_ref": "a", "end_date": date(2027, 1, 10)},
        {"id": 2, "member_id": 1, "main_branch": "בריאות", "sub_branch": "ניתוחים", "provider": "מגדל", "policy_ref": "b"},
    ]
    codes = [f["code"] for f in logic.compute_flags(accounts, policies, today)]
    for c in ("high_fee", "inactive_account", "hishtalmut_liquid", "multiple_pension_funds",
              "stale_data", "possible_double_cover", "policy_ending"):
        assert c in codes, c


def _keys(today, tax=(), accounts=(), policies=()):
    return [r["key"] for r in logic.compute_reminders(M[:1], list(accounts), list(policies), list(tax), today)]


def test_tax_reminders_by_season():
    jan = _keys(date(2027, 1, 10), tax=[{"member_id": 1, "year": 2026, "reserve_combat_days": 45, "refund_status": "not_started"}])
    assert "form101:2027:1" in jan
    rem = logic.compute_reminders(M[:1], [], [], [{"member_id": 1, "year": 2026, "reserve_combat_days": 45, "refund_status": "not_started"}], date(2027, 1, 10))
    assert "0.75 נקודות זיכוי" in rem[0]["body_he"]
    assert "form106:2026:1" in _keys(date(2027, 4, 15))
    assert "form106:2026:1" not in _keys(date(2027, 4, 15), tax=[{"member_id": 1, "year": 2026, "forms_106_received": True}])
    # refund check: no data -> ask; job change -> remind; filed -> nothing
    assert "refund:2026:1" in _keys(date(2027, 5, 2))
    assert "refund:2026:1" in _keys(date(2027, 5, 2), tax=[{"member_id": 1, "year": 2026, "changed_job": True, "refund_status": "not_started"}])
    assert "refund:2026:1" not in _keys(date(2027, 5, 2), tax=[{"member_id": 1, "year": 2026, "changed_job": True, "refund_status": "filed"}])
    assert "refund:2026:1" not in _keys(date(2027, 5, 2), tax=[{"member_id": 1, "year": 2026, "employers_count": 1, "refund_status": "not_started"}])
    assert "refund_deadline:2020:1" in _keys(date(2026, 11, 20))
    assert "refund_deadline:2020:1" not in _keys(date(2026, 10, 20))


def test_coordination_reminder_monthly_until_done():
    tax = [{"member_id": 1, "year": 2026, "employers_count": 2, "coordination_done": False}]
    assert "coordination:2026-12:1" in _keys(date(2026, 12, 11), tax=tax)
    tax[0]["coordination_done"] = True
    assert not [k for k in _keys(date(2026, 12, 11), tax=tax) if k.startswith("coordination")]


def test_savings_and_policy_reminders():
    accounts = [_acc(id=7, kind="hishtalmut", opened_date=date(2021, 1, 1), balance_ils=1.0, balance_date=date(2026, 12, 1))]
    policies = [{"id": 9, "member_id": 1, "provider": "הראל", "policy_ref": "x", "end_date": date(2027, 1, 1)}]
    keys = _keys(date(2026, 12, 11), accounts=accounts, policies=policies)
    assert "hishtalmut_liquid:7:2027-01-01" in keys and "policy_end:9:2027-01-01" in keys


def test_due_reminders_dedupes_and_renders():
    rems = logic.compute_reminders(M[:1], [], [], [], date(2027, 4, 15))
    assert logic.due_reminders(rems, {1: {r["key"]: "x" for r in rems}}) == []
    text = render_reminders_telegram(rems, "http://x", "he")
    assert "טופס 106" in text and "/finance" in text
    s = logic.summarize(M, [_acc(balance_ils=1000.0)], [])
    assert finance_brief_lines(s, [], rems, "he")[0].startswith("חסכונות")


# ─── API against SQLite ──────────────────────────────────────────────────────


@pytest.fixture()
def db():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    tables = [User.__table__, DeliveryPreference.__table__, Portfolio.__table__, PortfolioSnapshot.__table__] + [
        m.__table__ for m in (fm.HouseholdMember, fm.SavingsAccount, fm.SavingsBalancePoint, fm.InsurancePolicy, fm.TaxYear, fm.FundMonthlyReturn, fm.NetWorthPoint, fm.SavingsGoal)
    ]
    Base.metadata.create_all(engine, tables=tables)
    s = sessionmaker(bind=engine, expire_on_commit=False)()
    s.add_all([
        User(id="idan", name="עידן", risk_profile="balanced", watchlist=[]),
        User(id="ravid", name="רביד", risk_profile="balanced", watchlist=[]),
        User(id="stranger", name="x", risk_profile="balanced", watchlist=[]),
    ])
    s.commit()
    yield s
    s.close()


def test_household_flow_end_to_end(db):
    from app.api import finance as api
    from app.schemas.finance import ImportCommitRequest, ImportPreviewRequest, JoinRequest, MemberIn, TaxYearIn

    h = api.get_household(db=db, user_id="idan")
    assert h["is_owner"] and [m["relation"] for m in h["members"]] == ["self"]
    me = h["members"][0]["id"]
    ravid = api.add_member(MemberIn(display_name="רביד"), db=db, user_id="idan")["id"]

    # import a clearing-house Excel for Idan (preview -> commit)
    prev = api.import_preview(
        ImportPreviewRequest(member_id=me, filename="m.xlsx", content_b64=base64.b64encode(make_xlsx(MISLAKA_ROWS)).decode()),
        db=db, user_id="idan",
    )
    commit = ImportCommitRequest(member_id=me, kind="savings", accounts=prev["rows"])
    assert api.import_commit(commit, db=db, user_id="idan") == {"created": 3, "updated": 0}
    # re-import is an update, not a duplicate
    assert api.import_commit(commit, db=db, user_id="idan") == {"created": 0, "updated": 3}

    # Har HaBituach for Ravid
    prev = api.import_preview(
        ImportPreviewRequest(member_id=ravid, filename="h.xlsx", content_b64=base64.b64encode(make_xlsx(HAR_ROWS)).decode()),
        db=db, user_id="idan",
    )
    api.import_commit(ImportCommitRequest(member_id=ravid, kind="insurance", policies=prev["rows"]), db=db, user_id="idan")
    api.put_tax_year(me, 2026, TaxYearIn(employers_count=2, changed_job=True), db=db, user_id="idan")

    h = api.get_household(db=db, user_id="idan")
    assert len(h["accounts"]) == 3 and len(h["policies"]) == 2
    assert h["summary"]["household"]["savings_total_ils"] == pytest.approx(176456.78)
    assert any(f["code"] == "possible_double_cover" for f in h["flags"])

    # a stranger can't touch Idan's rows
    with pytest.raises(HTTPException) as e:
        api.put_tax_year(me, 2026, TaxYearIn(), db=db, user_id="stranger")
    assert e.value.status_code == 404
    acc_id = h["accounts"][0]["id"]
    with pytest.raises(HTTPException):
        api.delete_account(acc_id, db=db, user_id="stranger")

    # Ravid links her own login with a one-time code and sees the household
    code = api.invite_member(ravid, db=db, user_id="idan")["code"]
    with pytest.raises(HTTPException):
        api.join_household(JoinRequest(code="WRONG123"), db=db, user_id="ravid")
    assert api.join_household(JoinRequest(code=code), db=db, user_id="ravid")["joined"]
    hr = api.get_household(db=db, user_id="ravid")
    assert not hr["is_owner"] and len(hr["accounts"]) == 3
    assert [m["is_me"] for m in hr["members"]] == [False, True]
    # code is single-use
    with pytest.raises(HTTPException):
        api.join_household(JoinRequest(code=code), db=db, user_id="stranger")
    # only the owner manages members
    with pytest.raises(HTTPException) as e:
        api.add_member(MemberIn(display_name="x"), db=db, user_id="ravid")
    assert e.value.status_code == 403
    api.leave_household(db=db, user_id="ravid")
    assert api.get_household(db=db, user_id="ravid")["accounts"] == []


def test_reminder_job_sends_once_and_marks_keys(db, monkeypatch):
    from datetime import datetime, time
    from zoneinfo import ZoneInfo

    from app.api import finance as api
    from app.finance import reminders as job

    db.add(DeliveryPreference(user_id="idan", deliver_telegram=True, send_time_local=time(8, 0)))
    db.get(User, "idan").telegram_chat_id = "42"
    db.commit()
    api.get_household(db=db, user_id="idan")  # creates the self member

    sent = []
    monkeypatch.setattr(job, "SessionLocal", lambda: _NoClose(db))
    monkeypatch.setattr(job, "send_telegram_message", lambda chat, text: sent.append((chat, text)))
    now = datetime(2027, 4, 15, 10, 0, tzinfo=ZoneInfo("Asia/Jerusalem"))
    r1 = asyncio.run(job.run_for_household("idan", now))
    assert r1["due"] >= 1 and sent and sent[0][0] == "42"
    r2 = asyncio.run(job.run_for_household("idan", now))
    assert r2["due"] == 0 and len(sent) == 1


class _NoClose:
    """Wrap the test session so the job's db.close() doesn't end it."""

    def __init__(self, s):
        self._s = s

    def close(self):
        pass

    def __getattr__(self, name):
        return getattr(self._s, name)
