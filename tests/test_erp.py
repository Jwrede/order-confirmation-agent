"""ERP rules and roles over OData against the CAP service."""

import json

import pytest

from oca import cases
from oca.odata import Client, ODataError, quote

CASES = {c["id"]: c for c in cases.load()}


def confirm(client, case, **extra):
    return client.post("/SupplierConfirmations", {"po_ID": case["po"], "documentNumber": case["document_number"],
                                                  "lines": case["truth"], **extra})


def test_erp_rules_agree_with_policy_on_every_case(cap):
    agent = Client("agent", base_url=cap.url)
    for c in CASES.values():
        conf = confirm(agent, c, documentNumber=c["document_number"] + "-oracle")
        got = [[d["item"], d["kind"]] for d in json.loads(conf["deviations"])]
        assert (got, conf["status"]) == (c["expected"]["deviations"], c["expected"]["outcome"]), c["id"]


def test_clean_confirmation_is_posted_and_written_to_the_order(cap):
    agent = Client("agent", base_url=cap.url)
    c = CASES["C001"]
    conf = confirm(agent, c)
    assert conf["status"] == "posted" and conf["createdBy"] == "agent"
    items = agent.query("PurchaseOrderItems", filter=f"po_ID eq {quote(c['po'])}")
    assert {i["confirmationStatus"] for i in items} == {"confirmed"}
    assert all(float(i["confirmedQuantity"]) == float(i["quantity"]) for i in items)
    with pytest.raises(ODataError) as e:
        confirm(agent, c)
    assert e.value.status == 409


def test_client_cannot_set_status_and_agent_reason_forces_review(cap):
    agent = Client("agent", base_url=cap.url)
    dev = CASES["C003"]  # price deviation
    conf = confirm(agent, dev, status="posted", deviations="[]")
    assert conf["status"] == "review" and json.loads(conf["deviations"])[0]["kind"] == "price"
    clean = CASES["C009"]
    conf = confirm(agent, clean, reviewReason="not in document: item 10 price 3.85")
    assert conf["status"] == "review" and conf["deviations"] == "[]"


def test_roles(cap):
    agent, buyer, viewer = (Client(u, base_url=cap.url) for u in ("agent", "buyer", "viewer"))
    c = CASES["C004"]
    conf = confirm(agent, c)
    assert conf["status"] == "review"
    action = f"/SupplierConfirmations({quote(conf['ID'])})/ConfirmationService.accept"
    for client, call in ((agent, lambda cl: cl.post(action, {"note": "ok"})),
                         (viewer, lambda cl: confirm(cl, CASES["C010"])),
                         (buyer, lambda cl: confirm(cl, CASES["C010"])),
                         (agent, lambda cl: cl._req("PATCH", f"/PurchaseOrderItems(po_ID={quote(c['po'])},itemNo=10)",
                                                    body={"netPrice": 1}))):
        with pytest.raises(ODataError) as e:
            call(client)
        assert e.value.status in (403, 405), e.value
    with pytest.raises(ODataError) as e:
        buyer.post(action, {"note": ""})
    assert e.value.status == 400
    done = buyer.post(action, {"note": "one day later is fine, production informed"})
    assert (done["status"], done["decidedBy"]) == ("posted", "buyer")
    items = {i["itemNo"]: i for i in buyer.query("PurchaseOrderItems", filter=f"po_ID eq {quote(c['po'])}")}
    late = next(r for r in c["truth"] if r["poItemNo"] == c["expected"]["deviations"][0][0])
    assert items[late["poItemNo"]]["confirmedDate"] == late["date"]
    assert {i["confirmationStatus"] for i in items.values()} == {"confirmed"}
    with pytest.raises(ODataError) as e:
        buyer.post(action, {"note": "again"})
    assert e.value.status == 409


def test_reject_reopens_the_order(cap):
    agent, buyer = Client("agent", base_url=cap.url), Client("buyer", base_url=cap.url)
    c = CASES["C006"]
    conf = confirm(agent, c)
    assert conf["status"] == "review"
    buyer.post(f"/SupplierConfirmations({quote(conf['ID'])})/ConfirmationService.reject", {"note": "ask for alternative"})
    items = buyer.query("PurchaseOrderItems", filter=f"po_ID eq {quote(c['po'])}")
    assert {i["confirmationStatus"] for i in items} == {"open"}
    again = confirm(agent, c)  # a rejected confirmation does not block a new one with the same number
    assert again["status"] == "review"
