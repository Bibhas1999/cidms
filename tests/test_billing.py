"""Billing: money rules, numbering, dues, refunds, cancelling, editing, worklist, the day's summary, separation."""

from decimal import Decimal

import pytest
from sqlalchemy import text

from app.core.db import scoped_session
from app.core.money import financial_year, local_today
from tests.conftest import browser, make_tenant, make_user

FY = financial_year(local_today())


@pytest.fixture
def centre(alpha):
    """Alpha with an owner, a receptionist, a technician and a small catalogue."""
    make_user(alpha, "owner@alpha.in", ["owner"])
    make_user(alpha, "front@alpha.in", ["receptionist"])
    make_user(alpha, "tech@alpha.in", ["technician"])
    owner = browser("alpha.localhost")
    owner.login("owner@alpha.in")
    radiology = owner.post("/api/departments", json={"name": "Radiology"}).json()["id"]
    pathology = owner.post("/api/departments", json={"name": "Pathology"}).json()["id"]
    xray = owner.post("/api/test-types", json={"name": "X-ray", "is_imaging": True}).json()["id"]
    blood = owner.post("/api/test-types", json={"name": "Blood"}).json()["id"]
    tests = {}
    for name, dept, kind, price in [("Chest X-ray PA", radiology, xray, "350"), ("CBC", pathology, blood, "250.50"),
                                    ("Lipid profile", pathology, blood, "600")]:
        r = owner.post("/api/tests", json={"name": name, "department_id": dept, "test_type_id": kind, "price": price})
        assert r.status_code == 201, r.text
        tests[name] = r.json()["id"]
    front = browser("alpha.localhost")
    front.login("front@alpha.in")
    return {"owner": owner, "front": front, "tests": tests, "tenant": alpha}


NEW_PATIENT = {"name": "Ramen  Kumar Dey", "guardian_name": "Self", "age_years": 61, "gender": "male", "mobile": "9000012345",
               "address": "Janai, Hooghly"}


def bill(c, tests, names, **kw):
    body = {"patient": NEW_PATIENT, "lines": [{"test_id": tests[n]} for n in names], **kw}
    return c.post("/api/bills", json=body)


def money(v) -> Decimal:
    return Decimal(str(v))


def test_a_bill_is_priced_from_the_catalogue_and_numbered_per_financial_year(centre):
    r = bill(centre["front"], centre["tests"], ["Chest X-ray PA", "CBC"], payments=[{"mode": "cash", "amount": "300"}],
             referring_doctor_name="Dr. S.K. Halder")
    assert r.status_code == 201, r.text
    b = r.json()
    assert b["invoice_no"] == f"TST/{FY}/000001"
    assert money(b["subtotal"]) == Decimal("600.50") and money(b["total"]) == Decimal("600.50")
    assert money(b["paid"]) == Decimal("300") and money(b["due"]) == Decimal("300.50")
    assert b["patient_name"] == "Ramen Kumar Dey" and b["patient_age"] == "61 Y" and b["referring_doctor_name"] == "Dr. S.K. Halder"
    xray = next(i for i in b["items"] if i["test_name"] == "Chest X-ray PA")
    assert xray["is_imaging"] and xray["accession_no"].startswith("A")
    assert next(i for i in b["items"] if i["test_name"] == "CBC")["accession_no"] == ""
    assert b["payments"][0]["received_by_name"] == "Front"

    second = centre["front"].post("/api/bills", json={"patient_id": b["patient_id"], "lines": [{"test_id": centre["tests"]["CBC"]}]}).json()
    assert second["invoice_no"] == f"TST/{FY}/000002"
    assert second["referring_doctor_name"] == ""  # no doctor given: "Self"


def test_the_browser_cannot_set_prices(centre):
    body = {"patient": NEW_PATIENT, "lines": [{"test_id": centre["tests"]["CBC"], "unit_price": "1", "amount": "1"}], "total": "1"}
    b = centre["front"].post("/api/bills", json=body).json()
    assert money(b["total"]) == Decimal("250.50")


def test_discounts_within_the_limit_and_above_it(centre):
    tests = centre["tests"]
    ok = bill(centre["front"], tests, ["Lipid profile"], discount_type="percent", discount_value="10").json()
    assert money(ok["discount_amount"]) == Decimal("60.00") and money(ok["total"]) == Decimal("540.00")
    over = bill(centre["front"], tests, ["Lipid profile"], discount_type="percent", discount_value="25")
    assert over.status_code == 403 and over.json()["field"] == "discount_value"
    by_owner = bill(centre["owner"], tests, ["Lipid profile"], discount_type="amount", discount_value="300")
    assert by_owner.status_code == 201 and money(by_owner.json()["total"]) == Decimal("300.00")
    too_big = bill(centre["owner"], tests, ["Lipid profile"], discount_type="amount", discount_value="601")
    assert too_big.status_code == 422


def test_holding_a_bill_clears_its_discount_and_makes_the_full_subtotal_due(centre):
    front, owner, tests = centre["front"], centre["owner"], centre["tests"]
    discounted = bill(front, tests, ["Lipid profile"], discount_type="percent", discount_value="10").json()
    held = owner.post(f"/api/bills/{discounted['id']}/hold", json={"reason": "Review bill"}).json()
    assert held["status"] == "on_hold"
    assert held["discount_type"] == "none" and money(held["discount_value"]) == Decimal("0")
    assert money(held["discount_amount"]) == Decimal("0")
    assert money(held["total"]) == money(held["subtotal"]) == Decimal("600.00")
    assert money(held["paid"]) == Decimal("0") and money(held["due"]) == Decimal("600.00")

    line = held["items"][0]
    discounted_while_held = owner.put(f"/api/bills/{discounted['id']}", json={
        "lines": [{"id": line["id"]}], "discount_type": "percent", "discount_value": "10",
        "reason": "Approved discount",
    })
    assert discounted_while_held.status_code == 200, discounted_while_held.text
    updated = discounted_while_held.json()
    assert updated["status"] == "on_hold" and updated["discount_type"] == "percent"
    assert money(updated["discount_amount"]) == Decimal("60.00")
    assert money(updated["total"]) == money(updated["due"]) == Decimal("540.00")

    confirmed = owner.post(f"/api/bills/{discounted['id']}/confirm").json()
    assert confirmed["status"] == "confirmed"
    assert confirmed["discount_type"] == "percent" and money(confirmed["discount_amount"]) == Decimal("60.00")
    assert money(confirmed["total"]) == money(confirmed["due"]) == Decimal("540.00")

    made_held = bill(front, tests, ["Lipid profile"], discount_type="amount", discount_value="50", hold=True).json()
    assert made_held["status"] == "on_hold"
    assert made_held["discount_type"] == "none" and money(made_held["discount_amount"]) == Decimal("0")
    assert money(made_held["total"]) == money(made_held["due"]) == Decimal("600.00")


def test_payment_history_keeps_each_payment_once_when_a_bill_is_held(centre):
    front, owner, tests = centre["front"], centre["owner"], centre["tests"]
    created = bill(front, tests, ["CBC"], payments=[{"mode": "cash", "amount": "100"}]).json()
    original_id = created["payments"][0]["id"]

    held = owner.post(f"/api/bills/{created['id']}/hold", json={"reason": "Correct the bill"}).json()
    assert held["held_at"] and money(held["paid"]) == 0
    assert [payment["id"] for payment in held["payments"]] == [original_id]

    owner.post(f"/api/bills/{created['id']}/confirm")
    after_new_payment = front.post(f"/api/bills/{created['id']}/payments", json={"mode": "upi", "amount": "50"}).json()
    assert [payment["id"] for payment in after_new_payment["payments"]].count(original_id) == 1
    assert len(after_new_payment["payments"]) == 2


def test_cannot_take_more_than_the_bill(centre):
    r = bill(centre["front"], centre["tests"], ["CBC"], payments=[{"mode": "cash", "amount": "200"}, {"mode": "upi", "amount": "100", "reference": "UPI123"}])
    assert r.status_code == 422 and r.json()["field"] == "payments"


def test_collecting_a_due_in_instalments(centre):
    b = bill(centre["front"], centre["tests"], ["Lipid profile"]).json()
    url = f"/api/bills/{b['id']}/payments"
    assert centre["front"].post(url, json={"mode": "cash", "amount": "700"}).status_code == 422
    assert money(centre["front"].post(url, json={"mode": "cash", "amount": "250"}).json()["due"]) == Decimal("350")
    last = centre["front"].post(url, json={"mode": "upi", "amount": "350", "reference": "T123"}).json()
    assert money(last["due"]) == 0 and len(last["payments"]) == 2
    assert centre["front"].post(url, json={"mode": "cash", "amount": "1"}).status_code == 409


def test_a_retried_request_never_creates_a_second_bill_or_payment(centre):
    key = {"Idempotency-Key": "bill-key-0001"}
    body = {"patient": NEW_PATIENT, "lines": [{"test_id": centre["tests"]["CBC"]}]}
    first = centre["front"].post("/api/bills", json=body, headers=key)
    again = centre["front"].post("/api/bills", json=body, headers=key)
    assert first.status_code == again.status_code == 201
    assert first.json()["id"] == again.json()["id"] and again.headers["idempotent-replayed"] == "true"
    assert centre["front"].get("/api/bills").json()["total"] == 1

    pay_key = {"Idempotency-Key": "pay-key-0001"}
    url = f"/api/bills/{first.json()['id']}/payments"
    centre["front"].post(url, json={"mode": "cash", "amount": "100"}, headers=pay_key)
    replay = centre["front"].post(url, json={"mode": "cash", "amount": "100"}, headers=pay_key)
    assert len(replay.json()["payments"]) == 1 and money(replay.json()["paid"]) == Decimal("100")
    # Someone else can't reuse it.
    other = centre["owner"].post(url, json={"mode": "cash", "amount": "100"}, headers=pay_key)
    assert other.status_code == 409


def test_refunds_need_a_reason_and_cannot_exceed_what_was_paid(centre):
    b = bill(centre["front"], centre["tests"], ["CBC"], payments=[{"mode": "cash", "amount": "250.50"}]).json()
    url = f"/api/bills/{b['id']}/refunds"
    assert centre["front"].post(url, json={"mode": "cash", "amount": "10"}).status_code == 422  # no reason
    assert centre["front"].post(url, json={"mode": "cash", "amount": "300", "note": "Test not done"}).status_code == 422
    r = centre["front"].post(url, json={"mode": "cash", "amount": "250.50", "note": "Test not done"}).json()
    assert money(r["paid"]) == 0 and money(r["due"]) == Decimal("250.50") and r["payments"][-1]["kind"] == "refund"


def test_cancelling_needs_the_money_refunded_first_and_freezes_the_bill(centre):
    b = bill(centre["front"], centre["tests"], ["CBC"], payments=[{"mode": "cash", "amount": "100"}]).json()
    owner = centre["owner"]
    # Cancelling is open to any signed-in user, but still blocked until what's paid is refunded.
    blocked = centre["front"].post(f"/api/bills/{b['id']}/cancel", json={"reason": "Patient left"})
    assert blocked.status_code == 409 and "Refund" in blocked.json()["message"]
    owner.post(f"/api/bills/{b['id']}/refunds", json={"mode": "cash", "amount": "100", "note": "Patient left"})
    done = centre["front"].post(f"/api/bills/{b['id']}/cancel", json={"reason": "Patient left"}).json()
    assert done["status"] == "cancelled" and all(i["status"] == "cancelled" for i in done["items"])
    assert owner.post(f"/api/bills/{b['id']}/payments", json={"mode": "cash", "amount": "1"}).status_code == 409
    assert owner.post(f"/api/bills/{b['id']}/hold", json={"reason": "x"}).status_code in (409, 422)


def test_editing_a_bill_adds_and_removes_tests_with_a_reason(centre):
    t = centre["tests"]
    b = bill(centre["front"], t, ["Chest X-ray PA", "CBC"], payments=[{"mode": "cash", "amount": "500"}]).json()
    xray = next(i for i in b["items"] if i["test_name"] == "Chest X-ray PA")
    cbc = next(i for i in b["items"] if i["test_name"] == "CBC")
    owner = centre["owner"]
    url = f"/api/bills/{b['id']}"

    # A bill with money due is put on hold before any change.
    not_held = owner.put(url, json={"lines": [{"id": xray["id"]}, {"id": cbc["id"]}], "reason": "Fix"})
    assert not_held.status_code == 409 and "on hold" in not_held.json()["message"]
    held = owner.post(f"{url}/hold", json={"reason": "Doctor is changing the tests"})
    assert held.status_code == 200
    # Hold treats the bill like a fresh draft: what was paid before stops counting, so it's due again in full
    # (the payment itself stays on record; it's just not counted toward this bill any more).
    assert money(held.json()["paid"]) == Decimal("0") and money(held.json()["due"]) == Decimal("600.50")

    no_reason = owner.put(url, json={"lines": [{"id": xray["id"]}]})
    assert no_reason.status_code == 422
    # A payment taken while on hold counts again, and the same floor still protects it from being edited below.
    assert owner.post(f"{url}/payments", json={"mode": "cash", "amount": "300"}).status_code == 200
    too_low = owner.put(url, json={"lines": [{"id": cbc["id"]}], "reason": "Wrong test"})
    assert too_low.status_code == 422 and "Refund" in too_low.json()["message"]
    swapped = owner.put(url, json={"lines": [{"id": xray["id"]}, {"test_id": t["Lipid profile"]}], "reason": "Doctor changed CBC to lipid profile"}).json()
    assert money(swapped["total"]) == Decimal("950.00") and money(swapped["paid"]) == Decimal("300.00") and money(swapped["due"]) == Decimal("650.00")
    assert {i["test_name"]: i["status"] for i in swapped["items"]} == {"Chest X-ray PA": "billed", "CBC": "cancelled", "Lipid profile": "billed"}

    # A held bill remains fully editable even when its old test had already been scanned.
    make_user(centre["tenant"], "tech2@alpha.in", ["technician"])
    tech = browser("alpha.localhost")
    tech.login("tech2@alpha.in")
    assert tech.post(f"/api/worklist/{xray['id']}/status", json={"status": "scanned"}).status_code == 204
    lipid = next(i for i in swapped["items"] if i["test_name"] == "Lipid profile")
    r = owner.put(url, json={"lines": [{"id": lipid["id"]}], "reason": "Remove x-ray"})
    assert r.status_code == 200
    assert next(i for i in r.json()["items"] if i["id"] == xray["id"])["status"] == "cancelled"


def test_bill_parties_are_updated_by_entity_id(centre):
    front, owner = centre["front"], centre["owner"]
    first_patient = front.post("/api/patients", json=NEW_PATIENT).json()
    second_patient = front.post("/api/patients", json={**NEW_PATIENT, "name": "Mina Dey", "mobile": "9000011111"}).json()
    doctor = front.post("/api/doctors", json={"name": "Dr. A. Sen", "qualification": "MBBS", "phone": "9876500000"}).json()
    assert front.get(f"/api/doctors/{doctor['id']}").json()["id"] == doctor["id"]
    b = front.post("/api/bills", json={"patient_id": first_patient["id"], "referring_doctor_id": doctor["id"],
                                      "lines": [{"test_id": centre["tests"]["CBC"]}]}).json()
    assert b["referring_doctor_id"] == doctor["id"]
    assert b["referring_doctor_qualification"] == "MBBS" and b["referring_doctor_phone"] == "+919876500000"

    response = owner.put(f"/api/bills/{b['id']}/parties", json={"patient_id": second_patient["id"],
                                                                "referring_doctor_id": None})
    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["patient_id"] == second_patient["id"] and updated["patient_name"] == "Mina Dey"
    assert updated["referring_doctor_id"] is None and updated["referring_doctor_name"] == ""
    assert owner.get(f"/api/patients/{updated['patient_id']}").json()["id"] == second_patient["id"]

    details = owner.put(f"/api/bills/{b['id']}/parties", json={
        "patient_id": second_patient["id"], "referring_doctor_id": None,
        "patient_name": "Mina Sen", "patient_age_years": None, "patient_date_of_birth": "1994-02-01",
        "patient_age": "32 Y", "patient_gender": "female", "patient_mobile": "9888812345",
        "patient_email": "mina@example.com", "guardian_name": "Rita Sen", "patient_address": "Kolkata",
        "referring_doctor_name": "Dr. N. Ray", "referring_doctor_qualification": "MD, Medicine",
        "referring_doctor_phone": "9888800000", "referring_doctor_is_active": True,
    })
    assert details.status_code == 200, details.text
    changed = details.json()
    assert (changed["patient_name"], changed["patient_age"], changed["patient_gender"]) == ("Mina Sen", "32 Y", "female")
    assert (changed["patient_mobile"], changed["guardian_name"], changed["patient_address"]) == ("+919888812345", "Rita Sen", "Kolkata")
    assert changed["patient_email"] == "mina@example.com" and changed["patient_date_of_birth"] == "1994-02-01"
    assert changed["referring_doctor_name"] == "Dr. N. Ray"
    assert changed["referring_doctor_qualification"] == "MD, Medicine"
    assert changed["referring_doctor_phone"] == "+919888800000"
    actual_patient = owner.get(f"/api/patients/{second_patient['id']}").json()
    assert (actual_patient["name"], actual_patient["date_of_birth"], actual_patient["email"]) == ("Mina Sen", "1994-02-01", "mina@example.com")
    actual_doctor = owner.get(f"/api/doctors/{changed['referring_doctor_id']}").json()
    assert (actual_doctor["name"], actual_doctor["qualification"], actual_doctor["phone"], actual_doctor["is_active"]) == (
        "Dr. N. Ray", "MD, Medicine", "+919888800000", True)
    assert owner.get(f"/api/doctors/{doctor['id']}").json()["qualification"] == "MBBS"

    receptionist_edit = front.put(f"/api/bills/{b['id']}/parties", json={
        "patient_id": first_patient["id"], "referring_doctor_id": None,
        "patient_name": "Mina Dey", "referring_doctor_name": "Dr. A. Sen",
    })
    assert receptionist_edit.status_code == 200, receptionist_edit.text
    make_user(centre["tenant"], "tech1@alpha.in", ["technician"])
    tech = browser("alpha.localhost")
    tech.login("tech1@alpha.in")
    forbidden = tech.put(f"/api/bills/{b['id']}/parties", json={"patient_id": first_patient["id"], "referring_doctor_id": None})
    assert forbidden.status_code == 403
    missing_doctor = owner.put(f"/api/bills/{b['id']}/parties", json={"patient_id": first_patient["id"],
                                                                        "referring_doctor_id": "00000000-0000-0000-0000-000000000001"})
    assert missing_doctor.status_code == 422


def test_a_fully_paid_bill_must_be_held_before_it_can_be_changed(centre):
    t, owner = centre["tests"], centre["owner"]
    b = bill(centre["front"], t, ["CBC"], payments=[{"mode": "cash", "amount": "250.50"}]).json()
    url = f"/api/bills/{b['id']}"
    # Fully paid and not on hold: still protected from being changed.
    still_paid = owner.put(url, json={"lines": [{"test_id": t["Lipid profile"]}], "reason": "Change"})
    assert still_paid.status_code == 409 and "on hold" in still_paid.json()["message"]

    held = owner.post(f"{url}/hold", json={"reason": "Change tests"})
    assert held.status_code == 200 and held.json()["status"] == "on_hold"
    # Holding resets what's counted as paid, so even a fully paid bill becomes editable again.
    assert money(held.json()["paid"]) == Decimal("0") and money(held.json()["due"]) == Decimal("250.50")
    changed = owner.put(url, json={"lines": [{"test_id": t["Lipid profile"]}], "reason": "Change"})
    assert changed.status_code == 200
    assert money(changed.json()["total"]) == Decimal("600.00") and money(changed.json()["due"]) == Decimal("600.00")


def test_a_bill_keeps_the_centres_letterhead_as_it_was_when_it_was_made(centre):
    """The centre's name, address, phones and bill footer are copied onto the bill when it's made. Changing
    the centre's settings afterwards doesn't touch bills already made - only new ones get the new letterhead."""
    owner, front, t = centre["owner"], centre["front"], centre["tests"]
    before = bill(front, t, ["CBC"]).json()
    assert before["centre_name"] == "Alpha Diagnostics" and before["centre_address"] == "" and before["centre_phones"] == ""

    r = owner.put("/api/settings", json={"legal_name": "Alpha Diagnostics (New Wing)", "invoice_prefix": "TST",
                                         "address": "12 MG Road", "phones": "9876543210", "bill_footer": "Thank you."})
    assert r.status_code == 200

    after = bill(front, t, ["CBC"]).json()
    assert after["centre_name"] == "Alpha Diagnostics (New Wing)" and after["centre_address"] == "12 MG Road"
    assert after["centre_phones"] == "9876543210" and after["centre_bill_footer"] == "Thank you."

    refetched = front.get(f"/api/bills/{before['id']}").json()
    assert refetched["centre_name"] == "Alpha Diagnostics" and refetched["centre_address"] == ""


def test_hold_change_tests_confirm_and_cancel_are_open_to_any_signed_in_user(centre):
    """These used to need billing.edit; now every signed-in user can use them, whatever their role's permissions."""
    front, t = centre["front"], centre["tests"]
    b = bill(front, t, ["CBC"]).json()
    url = f"/api/bills/{b['id']}"
    assert front.post(f"{url}/hold", json={"reason": "Doctor wants to add a test"}).status_code == 200
    cbc = next(i for i in b["items"] if i["test_name"] == "CBC")
    changed = front.put(url, json={"lines": [
        {"id": cbc["id"], "quantity": 1, "unit_price": "350.00"},
        {"test_id": t["Lipid profile"], "quantity": 1, "unit_price": "700.00"},
    ], "reason": "Add lipid profile and update prices"})
    assert changed.status_code == 200, changed.text
    updated = changed.json()
    assert money(updated["total"]) == Decimal("1050.00")
    assert {i["test_name"]: money(i["unit_price"]) for i in updated["items"]} == {
        "CBC": Decimal("350.00"), "Lipid profile": Decimal("700.00")}
    assert front.post(f"{url}/confirm", json={}).status_code == 200
    assert front.post(f"{url}/cancel", json={"reason": "Patient changed their mind"}).status_code == 200


def test_worklist_progress(centre):
    b = bill(centre["front"], centre["tests"], ["Chest X-ray PA", "CBC"]).json()
    xray = next(i for i in b["items"] if i["is_imaging"])
    cbc = next(i for i in b["items"] if not i["is_imaging"])
    tech = browser("alpha.localhost")
    tech.login("tech@alpha.in")
    rows = tech.get("/api/worklist").json()
    assert rows["total"] == 2
    make_user(centre["tenant"], "acc@alpha.in", ["accounts"])
    acc = browser("alpha.localhost")
    acc.login("acc@alpha.in")
    assert acc.post(f"/api/worklist/{xray['id']}/status", json={"status": "scanned"}).status_code == 403  # no progress rights
    assert tech.post(f"/api/worklist/{cbc['id']}/status", json={"status": "scanned"}).status_code == 422  # not a scan
    assert tech.post(f"/api/worklist/{xray['id']}/status", json={"status": "scanned"}).status_code == 204
    assert tech.post(f"/api/worklist/{xray['id']}/status", json={"status": "delivered"}).status_code == 204
    assert [r["test_name"] for r in tech.get("/api/worklist").json()["items"]] == ["CBC"]
    assert tech.get("/api/worklist", params={"status": "delivered"}).json()["items"][0]["test_name"] == "Chest X-ray PA"


def test_the_days_summary_adds_up(centre):
    t, front = centre["tests"], centre["front"]
    a = bill(front, t, ["Lipid profile"], discount_type="amount", discount_value="100", payments=[{"mode": "cash", "amount": "500"}]).json()
    b = bill(front, t, ["CBC"], payments=[{"mode": "upi", "amount": "200", "reference": "U1"}]).json()
    front.post(f"/api/bills/{b['id']}/payments", json={"mode": "cash", "amount": "50.50"})
    centre["owner"].post(f"/api/bills/{a['id']}/refunds", json={"mode": "cash", "amount": "100", "note": "Overcharged"})
    desk = front.get("/api/summary/day").json()
    assert money(desk["billed"]) == Decimal("750.50")  # the day's totals are for everyone
    s = centre["owner"].get("/api/summary/day").json()
    assert s["bills"] == 2
    assert money(s["billed"]) == Decimal("750.50") and money(s["discounts"]) == Decimal("100.00")
    assert {k: money(v) for k, v in s["collected"].items()} == {"cash": Decimal("450.50"), "upi": Decimal("200.00")}
    assert money(s["collected_total"]) == Decimal("650.50") and money(s["refunds"]) == Decimal("100.00")
    assert money(s["outstanding_dues"]) == Decimal("100.00")
    assert s["items_by_status"] == {"billed": 2}


def test_bill_search_filters_and_totals(centre):
    t, front = centre["tests"], centre["front"]
    a = bill(front, t, ["CBC"]).json()
    front.post("/api/bills", json={"patient": {**NEW_PATIENT, "name": "Suman Das", "mobile": "7000054321"},
                                   "lines": [{"test_id": t["Lipid profile"]}], "payments": [{"mode": "cash", "amount": "600"}]})
    assert front.get("/api/bills", params={"search": "suman"}).json()["items"][0]["patient_name"] == "Suman Das"
    assert front.get("/api/bills", params={"search": "0054321"}).json()["total"] == 1
    assert front.get("/api/bills", params={"search": a["invoice_no"]}).json()["items"][0]["id"] == a["id"]
    assert front.get("/api/bills", params={"search": "1"}).json()["items"][0]["id"] == a["id"]  # bill 000001
    dues = front.get("/api/bills", params={"due": "true"}).json()
    assert dues["total"] == 1 and money(dues["sums"]["due"]) == Decimal("250.50")
    assert money(front.get("/api/bills").json()["sums"]["billed"]) == Decimal("850.50")  # totals for everyone
    assert money(centre["owner"].get("/api/bills").json()["sums"]["billed"]) == Decimal("850.50")


def test_patients_are_numbered_and_family_members_share_a_mobile(centre):
    front = centre["front"]
    p1 = front.post("/api/patients", json=NEW_PATIENT).json()
    p2 = front.post("/api/patients", json={**NEW_PATIENT, "name": "Pooja Dey", "gender": "female", "age_years": 23}).json()
    assert (p1["patient_no"], p2["patient_no"]) == ("P000001", "P000002")
    same = front.get("/api/patients/same-mobile", params={"mobile": "+91 90000 12345"}).json()
    assert {p["name"] for p in same} == {"Ramen Kumar Dey", "Pooja Dey"}
    assert front.post("/api/patients", json={**NEW_PATIENT, "age_years": None}).status_code == 422


def test_another_centres_bills_and_tests_are_out_of_reach(centre):
    b = bill(centre["front"], centre["tests"], ["CBC"]).json()
    beta = make_tenant("beta")
    make_user(beta, "owner@beta.in", ["owner"])
    other = browser("beta.localhost")
    other.login("owner@beta.in")
    assert other.get(f"/api/bills/{b['id']}").status_code == 404
    assert other.post(f"/api/bills/{b['id']}/payments", json={"mode": "cash", "amount": "1"}).status_code == 404
    r = other.post("/api/bills", json={"patient": NEW_PATIENT, "lines": [{"test_id": centre["tests"]["CBC"]}]})
    assert r.status_code == 422 and r.json()["field"] == "lines"
    assert other.get("/api/bills").json()["total"] == 0 and other.get("/api/tests").json()["total"] == 0


def test_switched_off_tests_cannot_be_billed(centre):
    owner, t = centre["owner"], centre["tests"]
    cbc = owner.get("/api/tests", params={"search": "cbc"}).json()["items"][0]
    owner.put(f"/api/tests/{t['CBC']}", json={"name": "CBC", "department_id": cbc["department"]["id"],
                                              "test_type_id": cbc["test_type"]["id"], "price": "250.50", "is_active": False})
    r = bill(centre["front"], t, ["CBC"])
    assert r.status_code == 422 and "switched off" in r.json()["message"]


def test_the_database_itself_keeps_the_money_consistent(centre):
    b = bill(centre["front"], centre["tests"], ["CBC"], payments=[{"mode": "cash", "amount": "50"}]).json()
    with scoped_session(centre["tenant"].id) as db:
        with pytest.raises(Exception, match=r"ck_invoices_(total|due)"):
            db.execute(text("UPDATE invoices SET total = 1 WHERE id = :i"), {"i": b["id"]})
        db.rollback()
        with pytest.raises(Exception, match="permission denied"):
            db.execute(text("UPDATE payments SET amount = 1"))
        db.rollback()
        with pytest.raises(Exception, match="permission denied"):
            db.execute(text("DELETE FROM invoices"))
        db.rollback()


def test_receptionist_can_manage_catalogue_and_names_are_unique(centre):
    front, owner = centre["front"], centre["owner"]
    department = front.post("/api/departments", json={"name": "Cardiology"})
    assert department.status_code == 201
    test_type = front.post("/api/test-types", json={"name": "Ultrasound"})
    assert test_type.status_code == 201
    test = front.post("/api/tests", json={"name": "Abdominal ultrasound", "department_id": department.json()["id"],
                                          "test_type_id": test_type.json()["id"], "price": "800"})
    assert test.status_code == 201
    edited = front.put(f"/api/tests/{test.json()['id']}", json={"name": "Abdominal ultrasound", "department_id": department.json()["id"],
                                                                "test_type_id": test_type.json()["id"], "price": "850", "is_active": True})
    assert edited.status_code == 200 and money(edited.json()["price"]) == Decimal("850.00")
    doctor = front.post("/api/doctors", json={"name": "Dr. Front Desk"})
    assert doctor.status_code == 201
    edited_doctor = front.put(f"/api/doctors/{doctor.json()['id']}", json={"name": "Dr. Front Desk Updated", "qualification": "", "phone": ""})
    assert edited_doctor.status_code == 200
    assert owner.post("/api/departments", json={"name": "radiology"}).status_code == 409
    assert front.get("/api/tests", params={"search": "x-ray"}).json()["items"][0]["name"] == "Chest X-ray PA"


def test_cancelling_or_refunding_a_bill_tells_the_owner(centre):
    make_user(centre["tenant"], "admin@alpha.in", ["admin"])
    admin = browser("alpha.localhost")
    admin.login("admin@alpha.in")
    t = centre["tests"]
    paid = bill(admin, t, ["Lipid profile"], payments=[{"mode": "cash", "amount": "600"}]).json()
    assert admin.post(f"/api/bills/{paid['id']}/refunds", json={"mode": "cash", "amount": "100", "note": "Overcharged"}).status_code == 200
    unpaid = bill(admin, t, ["CBC"]).json()
    assert admin.post(f"/api/bills/{unpaid['id']}/cancel", json={"reason": "Patient left"}).status_code == 200
    owner = centre["owner"]
    kinds = {n["kind"] for n in owner.get("/api/notifications").json()["items"]}
    assert {"refund.recorded", "bill.cancelled"} <= kinds
    assert owner.get("/api/notifications/unread-count").json()["count"] >= 2
    assert not admin.get("/api/notifications").json()["items"]  # not told about what they did themselves


def test_a_bill_made_offline_keeps_its_day_and_number(centre):
    from datetime import UTC, datetime, timedelta
    made = datetime.now(UTC) - timedelta(days=2)
    offline = {"made_at": made.isoformat(), "offline_no": "OFF-K7Q-0001", "printed_total": "250.50"}
    r = bill(centre["front"], centre["tests"], ["CBC"], payments=[{"mode": "cash", "amount": "250.50"}], offline=offline)
    assert r.status_code == 201, r.text
    b = r.json()
    from app.core.money import local_date
    assert b["bill_date"] == local_date(made).isoformat() and b["offline_no"] == "OFF-K7Q-0001" and b["made_offline_at"]
    assert b["payments"][0]["received_at"][:16] == made.isoformat()[:16]
    # the same offline bill again (a new request, after its key was forgotten) is turned away, naming the saved one
    again = bill(centre["front"], centre["tests"], ["CBC"], offline=offline)
    assert again.status_code == 409 and again.json()["field"] == "offline_duplicate" and b["invoice_no"] in again.json()["message"]


def test_an_offline_bill_whose_prices_changed_waits_for_a_person(centre):
    from datetime import UTC, datetime
    offline = {"made_at": datetime.now(UTC).isoformat(), "offline_no": "OFF-K7Q-0002", "printed_total": "200"}
    r = bill(centre["front"], centre["tests"], ["CBC"], offline=offline)
    assert r.status_code == 409 and r.json()["field"] == "offline_total"
    ok = bill(centre["front"], centre["tests"], ["CBC"], offline={**offline, "accept_new_total": True})
    assert ok.status_code == 201 and money(ok.json()["total"]) == Decimal("250.50")


def test_offline_bills_must_have_a_believable_time(centre):
    from datetime import UTC, datetime, timedelta
    for when in (datetime.now(UTC) + timedelta(hours=2), datetime.now(UTC) - timedelta(days=40)):
        r = bill(centre["front"], centre["tests"], ["CBC"], offline={"made_at": when.isoformat(), "offline_no": "OFF-K7Q-0003", "printed_total": "250.50"})
        assert r.status_code == 422 and r.json()["field"] == "offline"


def test_opening_a_patient_or_a_bill_is_logged_once_in_ten_minutes(centre):
    front = centre["front"]
    b = bill(front, centre["tests"], ["CBC"]).json()
    for _ in range(3):
        assert front.get(f"/api/bills/{b['id']}").status_code == 200
        assert front.get(f"/api/patients/{b['patient_id']}").status_code == 200
    with scoped_session(centre["tenant"].id) as db:
        rows = db.execute(text("SELECT action, entity_id FROM activity_log WHERE action LIKE '%.viewed' ORDER BY id")).all()
    assert [r.action for r in rows] == ["invoice.viewed", "patient.viewed"]
    assert {r.entity_id for r in rows} == {b["id"], b["patient_id"]}
