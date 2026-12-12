"""V40: credit points engine, December checklist, reserve duty centre."""

from datetime import date

import pytest
from fastapi import HTTPException

from app.db import finance_models as fm
from app.db import tax_models as tm
from app.db.base import Base
from app.finance import credit_points as cp
from app.finance import reserve_centre as rc
from app.finance import tax_rules as R

from tests.test_v32_household_finance import db as _base_db  # noqa: F401

TODAY = date(2026, 12, 12)
ME = {"id": 1, "display_name": "עידן"}


@pytest.fixture()
def db(_base_db):  # noqa: F811
    Base.metadata.create_all(
        _base_db.get_bind(),
        tables=[tm.TaxProfile.__table__, tm.TaxCreditYear.__table__, tm.ReserveServiceYear.__table__],
    )
    return _base_db


# ─── rules and pure engine ───────────────────────────────────────────────────


def test_open_years_and_point_values():
    ys = cp.open_years(TODAY)
    assert [y["year"] for y in ys] == [2020, 2021, 2022, 2023, 2024, 2025, 2026]
    assert ys[0]["closes_on"] == date(2026, 12, 31) and ys[-1]["kind"] == "current"
    assert cp.point_value(2020) == (2628, True)
    assert cp.point_value(2023) == (2820, True)
    assert cp.point_value(2027) == (2904, False)  # unknown year: latest, approximate


def test_reserve_points_go_to_the_next_tax_year():
    item = cp.reserve_item(2026, {2025: {"days_total": 62, "combat": True}}, {})
    assert item["points"] == 1.5 and item["value_ils"] == 4356
    # Non-combat days give nothing; the V32 tax-year field is the fallback.
    assert cp.reserve_item(2026, {2025: {"days_total": 62, "combat": False}}, {}) is None
    assert cp.reserve_item(2026, {}, {2025: {"reserve_combat_days": 110}})["points"] == 4.0
    # Service before 2025: shown to check, never counted as money.
    old = cp.reserve_item(2025, {2024: {"days_total": 80, "combat": True}}, {})
    assert old["needs_check"] and not old["counted"] and old["points"] is None


def test_degree_new_and_old_rules():
    assert cp.degree_years({"degree_completion_year": 2025, "degree_study_years": 4}) == ([2026, 2027, 2028], False)
    assert cp.degree_years({"degree_completion_year": 2024, "degree_study_years": 2}) == ([2025, 2026], False)
    assert cp.degree_years({"degree_completion_year": 2023}) == ([2024], True)  # study years missing
    assert cp.degree_years({"degree_completion_year": 2021}) == ([2022], False)
    assert cp.degree_years({"degree_completion_year": 2021, "degree_deferred": True}) == ([2023], False)
    assert cp.degree_years({"degree_completion_year": 2010}) == ([], False)
    item = cp.degree_item(2026, {"degree_completion_year": 2025, "degree_study_years": 3})
    assert item["points"] == 1.0 and item["value_ils"] == 2904


def test_discharged_soldier_36_months_prorated():
    p = {"discharge_date": date(2020, 8, 15), "service_months": 32, "sex": "m"}
    # Window: Sep 2020 .. Aug 2023.
    assert cp.soldier_item(2020, p)["points"] == pytest.approx(2 * 4 / 12, abs=0.01)
    assert cp.soldier_item(2021, p)["points"] == 2.0
    assert cp.soldier_item(2023, p)["points"] == pytest.approx(2 * 8 / 12, abs=0.01)
    assert cp.soldier_item(2024, p) is None
    assert cp.soldier_item(2021, {**p, "service_months": 20})["points"] == 1.0
    # 22 months is full service for women, not for men.
    assert cp.soldier_item(2021, {**p, "service_months": 22, "sex": "f"})["points"] == 2.0
    assert cp.soldier_item(2021, {**p, "service_months": 22, "sex": "m"})["points"] == 1.0


def test_donations_threshold_rate_and_cap():
    assert cp.donation_credit(2026, 200)["below_minimum"]
    assert cp.donation_credit(2022, 200)["credit_ils"] == 70  # 2022 minimum was 190
    assert cp.donation_credit(2026, 1000)["credit_ils"] == 350
    c = cp.donation_credit(2026, 50_000, taxable_income=100_000)
    assert c["capped"] and c["credit_ils"] == round(0.35 * 30_000)


def test_member_credits_missing_value_docs_and_statuses():
    profile = {"degree_completion_year": 2023, "degree_study_years": 3,
               "discharge_date": date(2020, 8, 15), "service_months": 32, "sex": "m",
               "children": [{"name": "נועה", "birth_date": "2024-05-01"}]}
    credit_years = {
        2024: {"claims": {"degree": "applied"}},
        2025: {"donations_ils": 1000, "claims": {}},
    }
    reserve = {2025: {"days_total": 52, "combat": True}}
    out = cp.member_credits(ME, profile, credit_years, reserve, {}, TODAY)
    by = {y["year"]: y for y in out["years"]}
    # 2024: degree applied by the employer -> nothing missing.
    assert by[2024]["value_total_ils"] == 2904 and by[2024]["missing_value_ils"] == 0
    # 2025: degree point + donations, both unknown -> missing.
    assert by[2025]["missing_value_ils"] == 2904 + 350
    assert "טופס 119 ואישור זכאות לתואר" in by[2025]["docs_he"]
    assert cp.REFUND_DOCS_HE[1] in by[2025]["docs_he"]
    # 2026 (current): degree + reserve for 2025; children listed to check only.
    codes = {i["code"]: i for i in by[2026]["items"]}
    assert codes["reserve"]["points"] == 1.0 and codes["children"]["counted"] is False
    assert cp.CURRENT_DOC_HE in by[2026]["docs_he"]
    assert out["refund_missing_ils"] == sum(by[y]["missing_value_ils"] for y in range(2020, 2026))


def test_member_without_data_gets_hints_and_no_money():
    out = cp.member_credits(ME, None, {}, {}, {}, TODAY)
    assert out["refund_missing_ils"] == 0 and len(out["hints_he"]) == 2


def test_december_checklist_employee_and_self_employed():
    d = cp.december_checklist(TODAY, {"self_employed": False}, {"donations_ils": 150, "gemel_invest_deposits_ils": 20_000})
    assert d["deadline"] == date(2026, 12, 31) and d["days_left"] == 19
    items = {i["code"]: i for i in d["items"]}
    assert "עוד 57 ₪" in items["donations"]["detail_he"]
    assert items["gemel_invest"]["room_ils"] == 83_641 - 20_000
    assert "employee_45a" in items and "pension_self" not in items

    d = cp.december_checklist(TODAY, {"self_employed": True}, {
        "business_income_ils": 200_000, "pension_self_deposits_ils": 10_000, "hishtalmut_self_deposits_ils": 3_000,
    })
    items = {i["code"]: i for i in d["items"]}
    assert items["pension_self"]["room_ils"] == round(0.165 * 200_000 - 10_000)
    assert items["hishtalmut_self"]["room_ils"] == round(0.045 * 200_000 - 3_000)
    # Income above the caps uses the capped amounts.
    d = cp.december_checklist(TODAY, {"self_employed": True}, {"business_income_ils": 1_000_000})
    items = {i["code"]: i for i in d["items"]}
    assert items["pension_self"]["room_ils"] == 38_412 and items["hishtalmut_self"]["room_ils"] == 13_203


def test_credit_reminders_quarterly_key_and_december():
    credits = cp.member_credits(ME, {"degree_completion_year": 2023, "degree_study_years": 3}, {}, {}, {}, TODAY)
    dec = cp.december_checklist(TODAY, {}, {"donations_ils": 500})
    rems = cp.credit_reminders(ME, credits, dec, True, TODAY)
    keys = [r["key"] for r in rems]
    assert "credit_points:2026-Q4:1" in keys and "dec_checklist:2026:1" in keys
    body = next(r for r in rems if r["key"].startswith("credit_points"))["body_he"]
    assert "2024: כ-2,904 ₪" in body and "הערכה בלבד" in body
    # Before May: no refund nudge; outside December: no checklist.
    assert cp.credit_reminders(ME, credits, dec, True, date(2026, 3, 1)) == []


# ─── reserve centre ──────────────────────────────────────────────────────────

KIDS = {"children": [{"name": "א", "birth_date": "2018-03-01"}, {"name": "ב", "birth_date": "2021-07-01"}]}


def test_reserve_centre_grants_2026_tier_a():
    ry = {"days_total": 60, "days_order8": 50, "days_jul_aug": 10, "combat": True, "unit_tier": "a",
          "command_role": "mp", "active_certificate": True, "student": True, "tuition_ils": 12_000,
          "spouse_not_working": True}
    res = rc.evaluate(2026, ry, KIDS, TODAY)
    g = {x["code"]: x for x in res["grants"]}
    assert g["household_base"]["amount_ils"] == 1250 and g["household_base"]["how"] == "auto"
    assert g["household_extra"]["amount_ils"] == 1065
    assert g["personal"]["amount_ils"] == 20 * 39
    assert g["family"]["amount_ils"] == 20 * 71
    assert g["commander"]["amount_ils"] == 10_000 and g["commander"]["eligible"]
    assert g["tuition"]["amount_ils"] == round(0.85 * 12_000)
    assert g["therapy"]["how"] == "not_open"
    assert g["camps"]["amount_ils"] == 750 and g["camps"]["how"] == "form"
    assert g["summer_grant"]["amount_ils"] == 1500
    assert g["spouse"]["amount_ils"] == 4500 and g["spouse"]["how"] == "form"
    assert res["tax_points"] == {"tax_year": 2027, "points": 1.5, "value_ils": 4356, "exact": False, "computed": True}
    assert "מימון קייטנות" in res["forms_needed"]


def test_reserve_centre_missing_tier_and_thresholds():
    res = rc.evaluate(2026, {"days_total": 42, "combat": True}, {}, TODAY)
    g = {x["code"]: x for x in res["grants"]}
    assert g["personal"]["eligible"] is None and g["personal"]["amount_ils"] is None
    assert "family" not in g  # no children
    assert [t["days"] for t in res["next_thresholds"]] == [45, 50]
    # Commander below the days needed is not eligible (students need 40).
    res = rc.evaluate(2026, {"days_total": 45, "command_role": "mm", "unit_tier": "b"}, {}, TODAY)
    assert {x["code"]: x for x in res["grants"]}["commander"]["eligible"] is False
    res = rc.evaluate(2026, {"days_total": 45, "command_role": "mm", "unit_tier": "b", "student": True}, {}, TODAY)
    assert {x["code"]: x for x in res["grants"]}["commander"]["eligible"] is True


def test_reserve_centre_year_without_rules_still_gives_points():
    res = rc.evaluate(2025, {"days_total": 35, "combat": True}, {}, TODAY)
    assert res["rules_known"] is False and res["grants"] == []
    assert res["tax_points"]["points"] == 0.5 and res["tax_points"]["value_ils"] == 1452


def test_reserve_form_reminders_only_recent_years():
    res = rc.evaluate(2026, {"days_total": 25, "unit_tier": "a"}, KIDS, TODAY)
    rems = rc.reserve_reminders(ME, [res], TODAY)
    assert [r["key"] for r in rems] == ["reserve_form:2026:camps:1"]
    assert rc.reserve_reminders(ME, [res], date(2028, 6, 1)) == []


# ─── API through the DB ──────────────────────────────────────────────────────


def _me(db):
    from app.api import finance as fapi

    return fapi.get_household(db=db, user_id="idan")["members"][0]["id"]


def test_api_profile_years_reserve_and_get(db):
    from app.api import tax_credits as api
    from app.schemas.tax_credits import ReserveYearIn, TaxCreditYearIn, TaxProfileIn

    mid = _me(db)
    api.put_profile(mid, TaxProfileIn(degree_completion_year=2025, degree_study_years=3,
                                      children=[{"name": "נועה", "birth_date": "2024-05-01"}]),
                    db=db, user_id="idan")
    api.put_credit_year(mid, 2026, TaxCreditYearIn(donations_ils=300, claims={"degree": "applied"}),
                        db=db, user_id="idan")
    api.put_reserve_year(mid, 2025, ReserveYearIn(days_total=52, combat=True), db=db, user_id="idan")
    api.put_reserve_year(mid, 2026, ReserveYearIn(days_total=48, combat=True, unit_tier="b"), db=db, user_id="idan")

    out = api.get_tax(db=db, user_id="idan")
    m = out["members"][0]
    assert m["profile"]["children"] == [{"name": "נועה", "birth_date": "2024-05-01"}]
    y2026 = next(y for y in m["credits"]["years"] if y["year"] == 2026)
    codes = {i["code"]: i for i in y2026["items"]}
    assert codes["degree"]["status"] == "applied" and codes["reserve"]["points"] == 1.0
    assert codes["donations"]["value_ils"] == 105
    assert [r["year"] for r in m["reserve"]] == [2026, 2025]
    assert out["rules"]["checked_on"] == R.RULES_CHECKED and "לא ייעוץ מס" in out["disclaimer_he"]
    # Combat days are mirrored into the V32 tax-year row for the refund reminder.
    ty = db.query(fm.TaxYear).filter(fm.TaxYear.member_id == mid, fm.TaxYear.year == 2025).one()
    assert ty.reserve_combat_days == 52
    api.put_reserve_year(mid, 2025, ReserveYearIn(days_total=52, combat=False), db=db, user_id="idan")
    db.refresh(ty)
    assert ty.reserve_combat_days is None

    api.delete_reserve_year(mid, 2026, db=db, user_id="idan")
    assert [r["year"] for r in api.get_tax(db=db, user_id="idan")["members"][0]["reserve"]] == [2025]


def test_api_other_household_is_404_and_year_range(db):
    from app.api import tax_credits as api
    from app.schemas.tax_credits import TaxCreditYearIn, TaxProfileIn

    mid = _me(db)
    with pytest.raises(HTTPException) as e:
        api.put_profile(mid, TaxProfileIn(), db=db, user_id="stranger")
    assert e.value.status_code == 404
    with pytest.raises(HTTPException) as e:
        api.put_credit_year(mid, 2001, TaxCreditYearIn(), db=db, user_id="idan")
    assert e.value.status_code == 422


def test_schema_limits():
    from app.schemas.tax_credits import ReserveYearIn, TaxCreditYearIn, TaxProfileIn

    with pytest.raises(ValueError):
        TaxProfileIn(children=[{"birth_date": "2999-01-01"}])
    with pytest.raises(ValueError):
        ReserveYearIn(days_total=400)
    with pytest.raises(ValueError):
        TaxCreditYearIn(claims={"degree": "maybe"})


def test_reminder_job_includes_tax_reminders(db, monkeypatch):
    from app.finance import reminders as freminders
    from app.finance import tax_store
    from app.api import finance as fapi
    from app.schemas.tax_credits import TaxProfileIn
    from app.api import tax_credits as api

    mid = _me(db)
    api.put_profile(mid, TaxProfileIn(degree_completion_year=2023, degree_study_years=3), db=db, user_id="idan")
    h = fapi.load_household(db, "idan")
    rems = tax_store.tax_reminders(db, h, TODAY)
    assert any(r["key"] == f"credit_points:2026-Q4:{mid}" for r in rems)
    # The job wrapper never raises.
    monkeypatch.setattr(tax_store, "tax_reminders", lambda *a: 1 / 0)
    assert freminders._tax_reminders(db, h, TODAY) == []
