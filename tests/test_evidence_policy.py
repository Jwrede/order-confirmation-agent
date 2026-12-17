import copy

from oca import cases, evidence
from oca.agent import to_erp_lines
from oca.policy import deviations, week_friday

CASES = {c["id"]: c for c in cases.load()}


def test_true_values_of_every_case_are_found_in_the_document():
    for c in CASES.values():
        assert evidence.check(c["text"], c["document_number"], c["truth"]) == [], c["id"]


def test_values_copied_from_the_order_are_caught():
    c = CASES["C028"]  # S400 confirms only part of item 30
    rows = copy.deepcopy(c["truth"])
    row = next(r for r in rows if r["poItemNo"] == 30)
    row["quantity"] = 1000  # the ordered quantity, not in the document
    assert evidence.check(c["text"], c["document_number"], rows) == ["item 30 quantity 1000"]


def test_number_formats():
    nums = evidence._numbers("2.000 Stueck zu 0,084 EUR, 1,234.50 USD, 61,20 und 7")
    assert {2000.0, 0.084, 1234.5, 61.2, 7.0} <= nums
    assert 61.0 not in evidence._numbers("61,20")


def test_dates_and_weeks():
    t = "Liefertermin 19.02.2027, delivery 05 Mar 2027, Termin 2027-02-17, KW 07/2027, Lieferung in KW 6, CW 9/2027"
    assert {"2027-02-19", "2027-03-05", "2027-02-17"} <= evidence._dates(t)
    assert {(7, 2027), (6, None), (9, 2027)} <= evidence._weeks(t)


def test_made_up_week_and_part_number_are_caught():
    c = CASES["C043"]
    rows = copy.deepcopy(c["truth"])
    rows[0]["week"] = "2027-W11"
    rows[1]["supplierPartNo"] = "GS-XX-99"
    missing = evidence.check(c["text"], c["document_number"], rows)
    assert any("week 2027-W11" in m for m in missing) and any("GS-XX-99" in m for m in missing)


def test_week_counts_as_friday():
    assert week_friday("2027-W07").isoformat() == "2027-02-19"
    assert week_friday("2026-W53").isoformat() == "2027-01-01"


def test_price_tolerance_boundary():
    item = {"itemNo": 10, "supplierPartNo": "A", "unit": "PCE", "netPrice": 100.0, "quantity": 5, "deliveryDate": "2027-02-10"}
    row = {"poItemNo": 10, "supplierPartNo": "A", "unit": "PCE", "priceUnit": 1, "discountPct": 0, "quantity": 5,
           "date": "2027-02-10"}
    assert deviations([item], [dict(row, price=101.0)]) == []
    assert deviations([item], [dict(row, price=101.01)]) == [(10, "price")]
    assert deviations([item], [dict(row, price=100.0, date="2027-02-04")]) == [(10, "date")]  # 6 days early
    assert deviations([item], [dict(row, price=100.0, date="2027-02-05")]) == []


def test_model_output_mapping():
    out = {"document_number": "X", "lines": [
        {"po_item": 10, "supplier_part_no": " A ", "description": "d", "unit": "pce", "price": 5, "price_unit": 1,
         "discount_percent": 0, "status": "confirmed",
         "schedule": [{"quantity": 2, "date": "2027-01-01", "week": None, "as_ordered": False},
                      {"quantity": 3, "date": None, "week": "2027-W03", "as_ordered": False}]},
        {"po_item": 20, "supplier_part_no": "B", "description": "", "unit": "PCE", "price": None, "price_unit": 1,
         "discount_percent": 0, "status": "rejected", "schedule": []},
        {"po_item": None, "supplier_part_no": "", "description": "freight", "unit": "PCE", "price": 45, "price_unit": 1,
         "discount_percent": 0, "status": "confirmed", "schedule": []}]}
    rows = to_erp_lines(out)
    assert [(r["poItemNo"], r["quantity"], r["date"], r["week"], r["rejected"]) for r in rows] == [
        (10, 2, "2027-01-01", None, False), (10, 3, None, "2027-W03", False), (20, 0, None, None, True), (None, 1, None, None, False)]
    assert rows[0]["supplierPartNo"] == "A" and rows[0]["unit"] == "PCE"
