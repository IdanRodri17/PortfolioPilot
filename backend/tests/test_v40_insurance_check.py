"""V40: duplicate insurance check — classification, overlap rules and the API."""

from datetime import date

import pytest
from fastapi import HTTPException

from app.api import insurance_check as api
from app.db import finance_models as fm
from app.db.base import Base
from app.db.insurance_check_models import HouseholdHealthPlan
from app.finance import insurance_check as ic
from app.schemas.insurance_check import HealthPlanIn

from tests.test_v32_household_finance import db  # noqa: F401

TODAY = date(2026, 12, 12)


def pol(pid, member=1, main="ביטוח בריאות", sub=None, product=None, provider="הראל",
        premium=100.0, period="monthly", plan_class="פרט", end=None):
    return {"id": pid, "member_id": member, "main_branch": main, "sub_branch": sub,
            "product_type": product, "provider": provider, "policy_ref": f"***{pid:04d}",
            "plan_class": plan_class, "start_date": None, "end_date": end,
            "premium_ils": premium, "premium_period": period, "source": "har_habituach"}


MEMBERS = [{"id": 1, "display_name": "עידן"}, {"id": 2, "display_name": "רביד"}]
SHABAN = {1: {"shaban_tier": "top"}, 2: {"shaban_tier": "basic"}}


def kinds(res):
    return [(o["kind"], o["severity"], o["member_id"]) for o in res["overlaps"]]


# ─── classification ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "main,sub,product,expected",
    [
        ("ביטוח בריאות", "ניתוחים בארץ", None, "surgery_il"),
        ("ביטוח בריאות", 'ניתוחים בחו"ל', None, "surgery_abroad"),
        ("ביטוח בריאות", "השתלות", None, "transplants"),
        ("ביטוח בריאות", "תרופות מחוץ לסל", None, "drugs"),
        ("ביטוח בריאות", "מחלות קשות", None, "critical_illness"),
        ("תאונות אישיות", None, None, "personal_accidents"),
        ("ביטוח חיים", "ריסק", None, "life"),
        ("ביטוח חיים", "ריסק למשכנתא", None, "mortgage_life"),
        ("אובדן כושר עבודה", None, None, "disability"),
        ("ביטוח חיים", None, 'אכ"ע', "disability"),
        ("ביטוח סיעודי", None, None, "long_term_care"),
        ("ביטוח בריאות", "שיניים", None, "dental"),
        ("ביטוח בריאות", None, None, "health_other"),
        ("רכב", None, None, "other"),
    ],
)
def test_classify(main, sub, product, expected):
    assert ic.classify(pol(1, main=main, sub=sub, product=product)) == expected


def test_surgery_model_from_text():
    assert ic.surgery_model(pol(1, sub='ניתוחים משלים שב"ן')) == "supplementary"
    assert ic.surgery_model(pol(1, sub="ניתוחים", product="מהשקל הראשון")) == "first_shekel"
    assert ic.surgery_model(pol(1, sub="ניתוחים בארץ")) == "unknown"


def test_yearly_premium_and_live():
    assert ic.yearly_premium(pol(1, premium=100)) == 1200
    assert ic.yearly_premium(pol(1, premium=1200, period="annual")) == 1200
    assert ic.yearly_premium(pol(1, premium=500, period="one_time")) == 0
    assert ic.is_live(pol(1, end=date(2026, 12, 1)), TODAY) is False
    assert ic.is_live(pol(1, end=None), TODAY) is True


# ─── rules ───────────────────────────────────────────────────────────────────


def test_first_shekel_surgery_with_shaban_warns_with_cost_and_sources():
    p = pol(1, sub="ניתוחים", product="מהשקל הראשון", premium=150)
    res = ic.check_household(MEMBERS, [p], [], SHABAN, TODAY)
    assert kinds(res) == [("surgery_vs_shaban", "warn", 1)]
    o = res["overlaps"][0]
    assert o["yearly_cost_ils"] == 1800
    assert "₪1,800" in o["body"]
    assert any("5,000" in q for q in o["questions"])
    assert {s["key"] for s in o["sources"]} == {"cma_2023_1_2", "cma_codex"}
    assert res["totals"]["yearly_in_overlaps_ils"] == 1800


def test_surgery_rules_depend_on_shaban_and_model():
    first = pol(1, sub="ניתוחים", product="שקל ראשון")
    # no שב"ן: first-shekel is the right model, nothing to flag
    assert ic.check_household(MEMBERS, [first], [], {1: {"shaban_tier": "none"}}, TODAY)["overlaps"] == []
    # supplementary with שב"ן: fine
    sup = pol(1, sub='ניתוחים משלים שב"ן')
    assert ic.check_household(MEMBERS, [sup], [], SHABAN, TODAY)["overlaps"] == []
    # model unknown with שב"ן: info, ask which it is
    unk = pol(1, sub="ניתוחים בארץ")
    assert kinds(ic.check_household(MEMBERS, [unk], [], SHABAN, TODAY)) == [("surgery_vs_shaban", "info", 1)]
    # tier unknown: no guess, ask the user to fill it
    res = ic.check_household(MEMBERS, [first], [], {}, TODAY)
    assert res["overlaps"] == [] and res["needs_plan"] == [1]


def test_two_indemnity_policies_same_member_warn_with_saving():
    a = pol(1, sub="השתלות", premium=50, provider="מגדל")
    b = pol(2, sub="השתלות", premium=30, provider="הראל", plan_class="קבוצתי")
    other_member = pol(3, member=2, sub="השתלות", premium=40)
    res = ic.check_household(MEMBERS, [a, b, other_member], [], SHABAN, TODAY)
    assert kinds(res) == [("duplicate_indemnity", "warn", 1)]
    o = res["overlaps"][0]
    assert o["yearly_cost_ils"] == 960 and o["possible_saving_ils"] == 360
    assert "פעם אחת בלבד" in o["body"]
    assert any("קבוצתית" in q for q in o["questions"])  # a group policy is in the set


def test_ended_policies_are_ignored():
    a = pol(1, sub="השתלות")
    b = pol(2, sub="השתלות", end=date(2026, 1, 1))
    assert ic.check_household(MEMBERS, [a, b], [], SHABAN, TODAY)["overlaps"] == []


def test_two_critical_illness_policies_are_info_not_waste():
    a = pol(1, sub="מחלות קשות", premium=60)
    b = pol(2, sub="מחלות קשות", premium=40)
    res = ic.check_household(MEMBERS, [a, b], [], SHABAN, TODAY)
    assert kinds(res) == [("duplicate_compensation", "info", 1)]
    assert res["overlaps"][0]["possible_saving_ils"] is None
    assert "לא בהכרח בזבוז" in res["overlaps"][0]["body"]
    assert res["totals"]["yearly_in_overlaps_ils"] == 0  # info items don't count as overlap cost


def test_mortgage_life_from_file_or_manual_setting():
    risk = pol(1, main="ביטוח חיים", sub="ריסק", premium=80)
    mort = pol(2, main="ביטוח חיים", sub="ריסק משכנתא", premium=70)
    res = ic.check_household(MEMBERS, [risk, mort], [], SHABAN, TODAY)
    assert ("mortgage_life", "info", 1) in kinds(res)
    o = next(o for o in res["overlaps"] if o["kind"] == "mortgage_life")
    assert o["yearly_cost_ils"] == 1800
    assert any("שעבוד" in q for q in o["questions"])
    # not in the file, but the member said the bank sells them one: counts the manual premium
    plans = {1: {"shaban_tier": "none", "mortgage_life_via_bank": True, "mortgage_life_monthly_ils": 50}}
    res = ic.check_household(MEMBERS, [risk], [], plans, TODAY)
    o = next(o for o in res["overlaps"] if o["kind"] == "mortgage_life")
    assert o["yearly_cost_ils"] == 960 + 600
    assert res["totals"]["yearly_premiums_ils"] == 960 + 600


def test_pension_cover_next_to_private_life_or_disability():
    accounts = [{"member_id": 1, "kind": "pension", "is_active": True}]
    dis = pol(1, main="אובדן כושר עבודה", premium=120)
    res = ic.check_household(MEMBERS, [dis], accounts, SHABAN, TODAY)
    assert kinds(res) == [("pension_cover", "info", 1)]
    # an inactive pension doesn't count
    accounts[0]["is_active"] = False
    assert ic.check_household(MEMBERS, [dis], accounts, SHABAN, TODAY)["overlaps"] == []


def test_order_warn_first_then_by_cost_and_static_rules():
    ps = [
        pol(1, sub="מחלות קשות"), pol(2, sub="מחלות קשות"),
        pol(3, sub="ניתוחים", product="מהשקל הראשון", premium=300),
        pol(4, member=2, sub="תרופות", premium=20), pol(5, member=2, sub="תרופות", premium=20),
    ]
    res = ic.check_household(MEMBERS, ps, [], SHABAN, TODAY)
    assert [o["severity"] for o in res["overlaps"]] == ["warn", "warn", "info"]
    assert res["overlaps"][0]["yearly_cost_ils"] == 3600
    assert len(res["cancel_rules"]) >= 6
    assert all(r["source_url"].startswith("https://") for r in res["cancel_rules"])
    assert any("3 ימים" in r["text"] for r in res["cancel_rules"])
    assert "לא ייעוץ" in res["disclaimer"]
    assert res["checked_on"] == date(2026, 12, 12)


def test_no_text_advises_cancelling_outright():
    ps = [pol(1, sub="השתלות"), pol(2, sub="השתלות"), pol(3, sub="ניתוחים", product="שקל ראשון")]
    res = ic.check_household(MEMBERS, ps, [], SHABAN, TODAY)
    for o in res["overlaps"]:
        assert "כדאי לבטל" not in o["body"] and "תבטלו" not in o["body"] and "בטל את" not in o["body"]


# ─── API (real handlers on SQLite) ───────────────────────────────────────────


def _setup(db):  # noqa: F811
    HouseholdHealthPlan.__table__.create(db.get_bind(), checkfirst=True)
    me = fm.HouseholdMember(owner_user_id="idan", display_name="עידן", relation="self", linked_user_id="idan")
    spouse = fm.HouseholdMember(owner_user_id="idan", display_name="רביד", relation="spouse", linked_user_id="ravid")
    db.add_all([me, spouse])
    db.flush()
    db.add_all([
        fm.InsurancePolicy(member_id=me.id, main_branch="ביטוח בריאות", sub_branch="ניתוחים",
                           product_type="מהשקל הראשון", provider="הראל", policy_ref="***1111",
                           premium_ils=150, premium_period="monthly", source="har_habituach"),
        fm.InsurancePolicy(member_id=spouse.id, main_branch="ביטוח בריאות", sub_branch="השתלות",
                           provider="מגדל", policy_ref="***2222", premium_ils=40, premium_period="monthly"),
        fm.InsurancePolicy(member_id=spouse.id, main_branch="ביטוח בריאות", sub_branch="השתלות",
                           provider="כלל", policy_ref="***3333", premium_ils=30, premium_period="monthly"),
    ])
    db.commit()
    return me, spouse


def test_api_flow_set_plan_then_check(db):  # noqa: F811
    me, spouse = _setup(db)
    res = api.get_insurance_check(db=db, user_id="idan")
    assert [m["plan"]["shaban_tier"] for m in res["members"]] == ["unknown", "unknown"]
    assert res["needs_plan"] == [me.id]
    assert kinds(res) == [("duplicate_indemnity", "warn", spouse.id)]
    assert {k["value"] for k in res["options"]["kupot"]} >= {"clalit", "maccabi", "meuhedet", "leumit"}

    out = api.put_health_plan(me.id, HealthPlanIn(kupah="maccabi", shaban_tier="top"), db=db, user_id="idan")
    assert out["kupah"] == "maccabi" and out["shaban_tier"] == "top"
    res = api.get_insurance_check(db=db, user_id="idan")
    assert ("surgery_vs_shaban", "warn", me.id) in kinds(res)
    assert res["totals"]["yearly_in_overlaps_ils"] == 1800 + 840

    # update in place, and the mortgage premium is dropped when the flag is off
    api.put_health_plan(me.id, HealthPlanIn(kupah="maccabi", shaban_tier="none",
                                            mortgage_life_via_bank=False, mortgage_life_monthly_ils=99),
                        db=db, user_id="idan")
    rows = db.query(HouseholdHealthPlan).all()
    assert len(rows) == 1 and rows[0].mortgage_life_monthly_ils is None


def test_api_permissions(db):  # noqa: F811
    me, spouse = _setup(db)
    # a linked spouse sees the household and edits only her own plan
    assert len(api.get_insurance_check(db=db, user_id="ravid")["members"]) == 2
    api.put_health_plan(spouse.id, HealthPlanIn(kupah="clalit", shaban_tier="basic"), db=db, user_id="ravid")
    with pytest.raises(HTTPException) as e:
        api.put_health_plan(me.id, HealthPlanIn(shaban_tier="none"), db=db, user_id="ravid")
    assert e.value.status_code == 403
    # a stranger can't touch another household's member
    with pytest.raises(HTTPException) as e:
        api.put_health_plan(me.id, HealthPlanIn(shaban_tier="none"), db=db, user_id="stranger")
    assert e.value.status_code == 404


def test_schema_limits():
    with pytest.raises(ValueError):
        HealthPlanIn(kupah="other")
    with pytest.raises(ValueError):
        HealthPlanIn(mortgage_life_monthly_ils=-1)
    assert Base.metadata.tables["household_health_plans"].c.member_id.unique
