"""Subscriptions, invoices, payments, limits and what the platform sees of them.

Flutterwave is a stand-in here (tests/stand_in.py). Time passes by moving dates in the database."""

import asyncio
import json
import threading
from datetime import UTC, datetime, timedelta

import psycopg
import pytest

from imboni import worker
from tests.billing import PROFILE, new_plan, set_up_billing
from tests.conftest import role_url, two_step
from tests.stand_in import PaymentStandIn
from tests.test_workspace import code


@pytest.fixture(autouse=True)
def ready(admin_db):
    set_up_billing(admin_db)


@pytest.fixture
def plans(admin_db):
    """Small, and big at four times the price."""
    small = new_plan(admin_db, name="Small", price_month_cents=1000, price_year_cents=10000)
    big = new_plan(
        admin_db, name="Big", price_month_cents=4000, price_year_cents=40000, max_agents=50
    )
    return small, big


def billing(account):
    response = account.ws("GET", "/billing")
    assert response.status_code == 200, response.text
    return response.json()


def quote(account, plan, interval="month"):
    return account.ws("POST", "/billing/quote", json={"plan_code": plan, "interval": interval})


def order(account, plan, interval="month"):
    offer = quote(account, plan, interval)
    if offer.status_code != 200:
        return offer
    agreed = {k: offer.json()[k] for k in ("price_cents", "starts")}
    body = {"plan_code": plan, "interval": interval, **agreed}
    return account.ws("POST", "/billing/orders", json=body)


def subscribe(account, staff, plan, interval="month"):
    """Order, and an administrator records the bank transfer."""
    account.ws("PUT", "/billing/profile", json=PROFILE)
    placed = order(account, plan, interval)
    assert placed.status_code == 201, placed.text
    invoice = placed.json()["invoice"]
    paid = settle(staff, invoice["id"])
    assert paid.status_code == 200, paid.text
    return paid.json()


def settle(staff, invoice_id):
    path = f"/v1/invoices/{invoice_id}/payment"
    return staff.call("POST", path, json={"reference": "Bank 42"})


def days_pass(admin_db, account, days):
    """Everything about this company's billing happened longer ago."""
    # For this transaction only: tests of the invoices' protection run at the same time.
    with admin_db.transaction():
        admin_db.execute("set local session_replication_role = replica")
        admin_db.execute(
            "update app.invoices set due_at = due_at - make_interval(days => %(d)s),"
            " issued_at = issued_at - make_interval(days => %(d)s),"
            " period_start = period_start - make_interval(days => %(d)s),"
            " period_end = period_end - make_interval(days => %(d)s) where tenant_id = %(t)s",
            {"d": days, "t": account.workspace},
        )
    admin_db.execute(
        "update app.subscriptions set period_start = period_start - make_interval(days => %(d)s),"
        " period_end = period_end - make_interval(days => %(d)s),"
        " grace_ends_at = grace_ends_at - make_interval(days => %(d)s),"
        " trial_ends_at = trial_ends_at - make_interval(days => %(d)s) where tenant_id = %(t)s",
        {"d": days, "t": account.workspace},
    )


def bill(account):
    """What the worker does for one company."""
    with psycopg.connect(role_url("imboni_worker"), autocommit=True) as conn:
        conn.execute("select app.worker_bill(%s)", (account.workspace,))


def told(account):
    return [n["title"] for n in account.ws("GET", "/notifications").json()["items"]]


# Starting ----------------------------------------------------------------------------------


def test_ordering_paying_and_the_receipt(owner, staff, plans):
    small, _ = plans
    before = billing(owner)
    assert before["subscription"]["status"] == "trialing"
    assert small in {o["code"] for o in before["options"]}
    assert "trial" not in {o["code"] for o in before["options"]}
    assert code(order(owner, small)) == (409, "billing_details_missing")
    owner.ws("PUT", "/billing/profile", json=PROFILE)
    invoice = order(owner, small).json()["invoice"]
    assert (invoice["net_cents"], invoice["tax_cents"], invoice["total_cents"]) == (1000, 200, 1200)
    assert invoice["buyer"]["name"] == "Acme Oy" and invoice["seller"]["name"] == "Test Seller"
    # Nothing changes before it is paid.
    assert billing(owner)["subscription"]["plan_code"] == "trial"
    settle(staff, invoice["id"])
    after = billing(owner)["subscription"]
    assert (after["plan_code"], after["status"], after["billing_interval"]) == (
        small,
        "active",
        "month",
    )
    paid = owner.ws("GET", f"/billing/invoices/{invoice['id']}").json()
    assert (paid["status"], paid["paid_by"], paid["payment_reference"]) == (
        "paid",
        "transfer",
        "Bank 42",
    )
    history = owner.ws("GET", "/billing/history").json()
    assert history[0]["changes"]["plan_code"] == {"from": "trial", "to": small}
    actions = {e["action"] for e in owner.ws("GET", "/audit-log").json()["items"]}
    assert {"invoice.issued", "invoice.paid", "subscription.changed"} <= actions
    assert f"Payment received for invoice {invoice['number']}" in told(owner)
    # A second payment of the same invoice changes nothing.
    assert code(settle(staff, invoice["id"])) == (409, "invoice_not_open")


def test_an_offer_that_changed_is_not_ordered(owner, plans):
    owner.ws("PUT", "/billing/profile", json=PROFILE)
    body = {"plan_code": plans[0], "interval": "month", "price_cents": 900, "starts": "now"}
    assert code(owner.ws("POST", "/billing/orders", json=body)) == (409, "offer_changed")


def test_only_public_plans_with_a_price_can_be_ordered(owner, admin_db):
    owner.ws("PUT", "/billing/profile", json=PROFILE)
    hidden = new_plan(admin_db, price_month_cents=100, is_public=False)
    monthly = new_plan(admin_db, price_month_cents=100)
    for plan, interval in ((hidden, "month"), (monthly, "year"), ("trial", "month")):
        assert code(quote(owner, plan, interval)) == (409, "not_available")


def test_a_new_order_replaces_the_last_and_can_be_withdrawn(owner, plans):
    small, big = plans
    owner.ws("PUT", "/billing/profile", json=PROFILE)
    first = order(owner, small).json()["invoice"]["id"]
    second = order(owner, big).json()["invoice"]["id"]
    assert owner.ws("GET", f"/billing/invoices/{first}").json()["status"] == "void"
    path = f"/billing/invoices/{second}/withdraw"
    assert owner.ws("POST", path).json()["status"] == "void"
    assert code(owner.ws("POST", path)) == (409, "invoice_not_open")
    assert billing(owner)["open_invoices"] == []


def test_invoice_numbers_have_no_gaps_when_ordering_at_once(sign_up, admin_db, plans):
    people = [sign_up() for _ in range(4)]
    for person in people:
        person.create_workspace()
        person.ws("PUT", "/billing/profile", json=PROFILE)
    threads = [threading.Thread(target=order, args=(p, plans[0])) for p in people]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    row = admin_db.execute(
        "select count(*) as n, count(distinct number) as different,"
        " max(substr(number, 5)::integer) - min(substr(number, 5)::integer) + 1 as span,"
        " (select next_invoice - 1 from app.billing_settings) as last from app.invoices"
    ).fetchone()
    assert row["n"] == row["different"] == row["span"]


def test_an_issued_invoice_never_changes(owner, admin_db, plans):
    owner.ws("PUT", "/billing/profile", json=PROFILE)
    invoice = order(owner, plans[0]).json()["invoice"]
    owner.ws("PUT", "/billing/profile", json={**PROFILE, "name": "Renamed Oy"})
    path = f"/billing/invoices/{invoice['id']}"
    assert owner.ws("GET", path).json()["buyer"]["name"] == "Acme Oy"
    for change in ("total_cents = 1, net_cents = 1, tax_cents = 0", "number = 'X'"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            admin_db.execute(f"update app.invoices set {change} where id = %s", (invoice["id"],))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        admin_db.execute("delete from app.invoices where id = %s", (invoice["id"],))


# Changing ----------------------------------------------------------------------------------


def test_upgrade_costs_the_difference_for_the_rest_of_the_period(owner, staff, admin_db, plans):
    small, big = plans
    subscribe(owner, staff, small)
    end = billing(owner)["subscription"]["period_end"]
    offer = quote(owner, big).json()
    assert (offer["starts"], offer["kind"]) == ("now", "change")
    assert offer["net_cents"] in (2999, 3000)
    days_pass(admin_db, owner, 15)
    half = quote(owner, big).json()["net_cents"]
    assert 1400 < half < 1600
    settle(staff, order(owner, big).json()["invoice"]["id"])
    after = billing(owner)["subscription"]
    assert (after["plan_code"], after["price_cents"]) == (big, 4000)
    # The period stays the same.
    moved = datetime.fromisoformat(end) - datetime.fromisoformat(after["period_end"])
    assert abs(moved - timedelta(days=15)) < timedelta(seconds=5)


def test_from_month_to_year_starts_now_less_what_is_left(owner, staff, plans):
    small, _ = plans
    subscribe(owner, staff, small)
    offer = quote(owner, small, "year").json()
    assert offer["starts"] == "now" and offer["credit_cents"] in (999, 1000)
    assert offer["net_cents"] == 10000 - offer["credit_cents"]
    settle(staff, order(owner, small, "year").json()["invoice"]["id"])
    after = billing(owner)["subscription"]
    assert after["billing_interval"] == "year"
    left = datetime.fromisoformat(after["period_end"]) - datetime.now(UTC)
    assert left > timedelta(days=364)


def test_downgrade_waits_for_the_next_period(owner, staff, admin_db, plans):
    small, big = plans
    subscribe(owner, staff, big)
    assert order(owner, small).json() == {"invoice": None}
    waiting = billing(owner)["subscription"]
    assert (waiting["plan_code"], waiting["next_plan_name"]) == (big, "Small")
    assert code(quote(owner, big)) == (409, "same_plan")
    days_pass(admin_db, owner, 32)
    bill(owner)
    after = billing(owner)
    assert after["subscription"]["plan_code"] == small
    assert after["open_invoices"][0]["total_cents"] == 1200


def test_keeping_the_plan_after_all(owner, staff, plans):
    small, big = plans
    subscribe(owner, staff, big)
    order(owner, small)
    kept = owner.ws("PUT", "/billing/cancellation", json={"cancel": False}).json()
    assert kept["subscription"]["next_plan_name"] is None


# Renewing and not paying --------------------------------------------------------------------


def test_renewal_overdue_and_paid(owner, staff, admin_db, plans):
    small, _ = plans
    subscribe(owner, staff, small)
    # A higher price later doesn't touch what was agreed.
    admin_db.execute("update app.plans set price_month_cents = 9900 where code = %s", (small,))
    days_pass(admin_db, owner, 32)
    bill(owner)
    bill(owner)  # repeating it changes nothing
    now = billing(owner)
    assert now["subscription"]["status"] == "active"
    assert [i["total_cents"] for i in now["open_invoices"]] == [1200]
    renewal = now["open_invoices"][0]
    assert code(quote(owner, plans[1])) == (409, "invoice_unpaid")
    days_pass(admin_db, owner, 15)
    bill(owner)
    late = billing(owner)
    assert late["subscription"]["status"] == "past_due"
    assert late["open_invoices"][0]["is_overdue"]
    assert "An invoice is overdue" in told(owner)
    # Work goes on during the grace period.
    assert owner.ws("POST", "/tasks", json={"title": "Still works"}).status_code == 201
    settle(staff, renewal["id"])
    assert billing(owner)["subscription"]["status"] == "active"


def test_every_missed_period_is_billed_after_the_worker_was_away(owner, staff, admin_db, plans):
    subscribe(owner, staff, plans[0])
    days_pass(admin_db, owner, 95)
    bill(owner)
    assert len(billing(owner)["open_invoices"]) == 3


def test_cancelling_ends_with_the_period_and_can_be_undone(owner, staff, admin_db, plans):
    small, _ = plans
    subscribe(owner, staff, small)
    for wish in (True, False, True):
        done = owner.ws("PUT", "/billing/cancellation", json={"cancel": wish}).json()
        assert done["subscription"]["cancel_at_period_end"] is wish
    bill(owner)
    assert owner.ws("POST", "/tasks", json={"title": "Paid for"}).status_code == 201
    days_pass(admin_db, owner, 32)
    bill(owner)
    ended = billing(owner)
    assert ended["subscription"]["status"] == "cancelled" and ended["suspended_for_billing"]
    assert ended["open_invoices"] == []
    assert code(owner.ws("POST", "/tasks", json={"title": "x"})) == (403, "workspace_inactive")
    assert owner.ws("GET", "/tasks").status_code == 200
    # An administrator can't open it without a subscription, but the company can come back.
    path = f"/v1/companies/{owner.workspace}/status"
    again = {"status": "active", "reason": "Please"}
    assert code(staff.call("PUT", path, json=again)) == (409, "subscription_needed")
    settle(staff, order(owner, small).json()["invoice"]["id"])
    assert owner.ws("POST", "/tasks", json={"title": "Back"}).status_code == 201


def test_a_suspended_company_can_do_nothing_but_pay(owner, staff, admin_db):
    """Suspended by hand, for another reason than money: then paying is closed as well."""
    owner.ws("PUT", "/billing/profile", json=PROFILE)
    suspend = {"status": "suspended", "reason": "Misuse"}
    staff.call("PUT", f"/v1/companies/{owner.workspace}/status", json=suspend)
    assert owner.ws("GET", "/billing").status_code == 200
    assert code(owner.ws("PUT", "/billing/profile", json=PROFILE)) == (403, "workspace_inactive")


@pytest.mark.serial
def test_automatic_suspension_after_the_grace_period(owner, sign_up, staff, admin_db, plans):
    small, _ = plans
    trial = sign_up()
    trial.create_workspace()
    subscribe(owner, staff, small)
    days_pass(admin_db, owner, 32)
    bill(owner)
    days_pass(admin_db, owner, 15)
    days_pass(admin_db, trial, 60)
    bill(owner)
    bill(trial)
    days_pass(admin_db, owner, 8)
    bill(owner)
    assert billing(owner)["subscription"]["status"] == "past_due"  # switched off: people decide
    try:
        admin_db.execute("update app.billing_settings set suspend_automatically = true")
        bill(owner)
        bill(trial)
        assert billing(trial)["subscription"]["status"] == "trialing"  # its grace starts now
        days_pass(admin_db, trial, 8)
        bill(trial)
        for account in (owner, trial):
            now = billing(account)
            assert now["subscription"]["status"] == "suspended" and now["suspended_for_billing"]
            assert code(account.ws("POST", "/tasks", json={"title": "x"})) == (
                403,
                "workspace_inactive",
            )
        # Paying opens it again, with a whole new period.
        settle(staff, billing(owner)["open_invoices"][0]["id"])
        after = billing(owner)["subscription"]
        assert after["status"] == "active"
        assert datetime.fromisoformat(after["period_end"]) > datetime.now(UTC) + timedelta(days=27)
        assert owner.ws("POST", "/tasks", json={"title": "Back"}).status_code == 201
        # An administrator can give more time.
        path = f"/v1/companies/{trial.workspace}/status"
        staff.call("PUT", path, json={"status": "active", "reason": "More time"})
        bill(trial)
        assert billing(trial)["subscription"]["status"] == "trialing"
        assert trial.ws("POST", "/tasks", json={"title": "Back"}).status_code == 201
    finally:
        admin_db.execute("update app.billing_settings set suspend_automatically = false")


def test_the_worker_reminds_once_that_a_trial_ends(owner, admin_db):
    days_pass(admin_db, owner, 60)
    assert worker.run_once(role_url("imboni_worker"))
    bill(owner)
    assert told(owner).count("Your trial has ended") == 1


@pytest.mark.serial
def test_one_company_with_a_problem_does_not_stop_the_others(
    owner, sign_up, staff, admin_db, plans
):
    other = sign_up()
    other.create_workspace()
    for account in (owner, other):
        subscribe(account, staff, plans[0])
        days_pass(admin_db, account, 32)
    admin_db.execute("delete from app.billing_profiles where tenant_id = %s", (owner.workspace,))
    try:
        assert not worker.run_once(role_url("imboni_worker"))
        assert len(billing(other)["open_invoices"]) == 1
        assert billing(owner)["open_invoices"] == []
    finally:
        owner.ws("PUT", "/billing/profile", json=PROFILE)
    assert worker.run_once(role_url("imboni_worker"))
    assert len(billing(owner)["open_invoices"]) == 1


# Paying online -------------------------------------------------------------------------------


def hook(client, content, word=PaymentStandIn.HASH):
    headers = {"verif-hash": word}
    return client.post("/v1/payments/flutterwave", content=content, headers=headers)


def pay_page(account, invoice):
    return account.ws("POST", f"/billing/invoices/{invoice['id']}/pay")


def ordered(owner, plan):
    """An open invoice, and the reference of its page."""
    owner.ws("PUT", "/billing/profile", json=PROFILE)
    invoice = order(owner, plan).json()["invoice"]
    url = pay_page(owner, invoice).json()["url"]
    return invoice, url.rsplit("/", 1)[1]


def test_paying_online(owner, client, stand_in, plans):
    small, _ = plans
    pay = stand_in.payments
    invoice, reference = ordered(owner, small)
    # The same page, so nobody pays twice.
    assert pay_page(owner, invoice).json()["url"].endswith(reference)
    ((_, sent),) = pay.pages.items()
    assert (sent["amount"], sent["currency"]) == (12, "EUR")
    assert sent["customer"]["email"]
    assert sent["redirect_url"].endswith(f"/w/{owner.workspace}/billing/{invoice['id']}")
    assert set(pay.keys) == {"Bearer FLWSECK_TEST-x"}
    # Mobile money and transfers can take a while.
    assert hook(client, pay.message(pay.pay(reference, "pending"))).status_code == 200
    assert billing(owner)["subscription"]["status"] == "trialing"
    assert hook(client, pay.message(pay.pay(reference, "failed"))).status_code == 200
    assert owner.ws("GET", f"/billing/invoices/{invoice['id']}").json()["payment_problem"]
    assert not pay_page(owner, invoice).json()["url"].endswith(reference)
    number = pay.pay(reference)
    for _ in range(2):  # Flutterwave may send a message more than once
        assert hook(client, pay.message(number)).status_code == 200
    assert billing(owner)["subscription"]["plan_code"] == small
    paid = owner.ws("GET", f"/billing/invoices/{invoice['id']}").json()
    assert (paid["paid_by"], paid["payment_reference"]) == ("card", str(number))
    assert code(pay_page(owner, invoice)) == (409, "invoice_not_open")


def test_an_amount_with_cents(owner, client, stand_in, admin_db):
    plan = new_plan(admin_db, price_month_cents=1021)
    invoice, reference = ordered(owner, plan)
    pay = stand_in.payments
    assert round(pay.pages[reference]["amount"] * 100) == invoice["total_cents"]
    assert invoice["total_cents"] % 100
    hook(client, pay.message(pay.pay(reference)))
    assert billing(owner)["subscription"]["plan_code"] == plan


def test_a_message_alone_is_never_believed(owner, client, stand_in, plans):
    _, reference = ordered(owner, plans[0])
    pay = stand_in.payments
    content = pay.message(pay.pay(reference))
    for wrong in ("", "another word"):
        assert code(hook(client, content, wrong)) == (401, "bad_signature")
    # Someone who knows the word says that a payment succeeded. Flutterwave says it is pending.
    number = pay.pay(reference, "pending")
    lie = json.dumps(
        {"event": "charge.completed", "data": pay.payments[number] | {"status": "successful"}}
    )
    assert hook(client, lie.encode()).status_code == 200
    unknown = json.dumps({"event": "charge.completed", "data": {"id": 10**13}})
    assert hook(client, unknown.encode()).status_code == 200
    for odd in (b"[]", b"x", b'{"event": "charge.completed"}', b'{"event": "transfer.completed"}'):
        assert hook(client, odd).status_code == 200
    assert billing(owner)["subscription"]["status"] == "trialing"


def test_a_message_that_cannot_be_checked_is_sent_again(owner, client, stand_in, plans):
    _, reference = ordered(owner, plans[0])
    pay = stand_in.payments
    content = pay.message(pay.pay(reference))
    pay.broken = True
    assert code(hook(client, content)) == (503, "payment_unavailable")
    assert billing(owner)["subscription"]["status"] == "trialing"
    pay.broken = False
    assert hook(client, content).status_code == 200
    assert billing(owner)["subscription"]["plan_code"] == plans[0]


def test_a_lost_message(owner, client, stand_in, plans):
    pay = stand_in.payments
    invoice, reference = ordered(owner, plans[0])
    check = f"/billing/invoices/{invoice['id']}/check"
    assert owner.ws("POST", check).json()["status"] == "open"
    number = pay.pay(reference)
    assert owner.ws("POST", check).json()["status"] == "paid"
    assert hook(client, pay.message(number)).status_code == 200  # it arrives after all
    assert billing(owner)["subscription"]["plan_code"] == plans[0]
    # Nobody is asked to pay again for what is paid.
    bigger = order(owner, plans[1]).json()["invoice"]
    url = pay_page(owner, bigger).json()["url"]
    pay.pay(url.rsplit("/", 1)[1])
    assert code(pay_page(owner, bigger)) == (409, "invoice_not_open")
    assert billing(owner)["subscription"]["plan_code"] == plans[1]


def test_money_that_fits_no_invoice_stays_visible(owner, client, stand_in, staff, plans):
    invoice, reference = ordered(owner, plans[0])
    pay = stand_in.payments
    hook(client, pay.message(pay.pay(reference, amount=0.05)))
    hook(client, pay.message(pay.pay(reference, currency="NGN")))
    assert billing(owner)["subscription"]["status"] == "trialing"
    unmatched = staff.call("GET", "/v1/unmatched-payments").json()
    mine = [u for u in unmatched if u["invoice_number"] == invoice["number"]]
    assert {(u["amount_cents"], u["currency"]) for u in mine} == {(5, "EUR"), (1200, "NGN")}
    # The invoice can still be paid, on a new page.
    assert not pay_page(owner, invoice).json()["url"].endswith(reference)


def test_the_provider_does_not_answer(owner, stand_in, plans):
    owner.ws("PUT", "/billing/profile", json=PROFILE)
    invoice = order(owner, plans[0]).json()["invoice"]
    stand_in.payments.broken = True
    response = pay_page(owner, invoice)
    assert code(response) == (502, "payment_unavailable")
    assert "secret" not in response.text


def test_without_a_provider_nobody_can_pay_online(owner, client, plans):
    owner.ws("PUT", "/billing/profile", json=PROFILE)
    invoice = order(owner, plans[0]).json()["invoice"]
    assert billing(owner)["online_payment"] is None
    assert code(pay_page(owner, invoice)) == (503, "online_payment_unavailable")
    assert hook(client, b"{}").status_code == 404


# Who may -------------------------------------------------------------------------------------


def test_only_people_with_the_permission_see_billing(owner, join):
    for role, status in (("administrator", 200), ("department_manager", 403), ("employee", 403)):
        person = join(owner, role)
        for path in ("/billing", "/billing/invoices", "/billing/history", "/usage"):
            assert person.ws("GET", path).status_code == status, (role, path)


# Limits --------------------------------------------------------------------------------------


def give_plan(admin_db, account, **limits):
    plan = new_plan(admin_db, is_public=False, **limits)
    admin_db.execute(
        "update app.subscriptions set plan_code = %s where tenant_id = %s",
        (plan, account.workspace),
    )


def used(account, limit):
    found = next(x for x in billing(account)["limits"] if x["code"] == limit)
    return found["used"], found["limit"]


def test_files_and_integrations_stop_at_the_plan(owner, admin_db, stand_in):
    give_plan(admin_db, owner, max_files_per_month=2, max_integrations=1)
    document = owner.upload().json()["id"]
    assert used(owner, "files") == (1, 2)
    owner.upload("b.txt", b"other")
    assert code(owner.upload("c.txt", b"third")) == (409, "file_limit_reached")
    # Reading a file and deleting it doesn't give the place back.
    admin_db.execute(
        "update app.documents set text_status = 'ready' where tenant_id = %s", (owner.workspace,)
    )
    assert owner.ws("DELETE", f"/documents/{document}").status_code == 204
    assert used(owner, "files") == (2, 2)
    assert code(owner.upload("c.txt", b"third")) == (409, "file_limit_reached")
    path = "/integrations/connectors/hubspot/key"
    body = {"name": "One", "values": {"key": "good-key"}}
    assert owner.ws("POST", path, json=body).status_code == 201
    second = {**body, "name": "Two"}
    assert code(owner.ws("POST", path, json=second)) == (409, "integration_limit_reached")
    assert used(owner, "integrations") == (1, 1)


def test_a_daily_limit_for_api_requests(owner, join, admin_db, client):
    give_plan(admin_db, owner, max_api_requests_per_day=1000)
    meter = client.app.state.meter
    hand_in = lambda: client.portal.call(meter.hand_in)  # noqa: E731
    hand_in()
    admin_db.execute(
        "insert into app.usage_records (tenant_id, metric, day, quantity)"
        " values (%s, 'api_requests', (now() at time zone 'UTC')::date, 999)"
        " on conflict (tenant_id, metric, day) do update set quantity = 999",
        (owner.workspace,),
    )
    assert owner.ws("GET", "/tasks").status_code == 200
    hand_in()
    assert code(owner.ws("GET", "/tasks")) == (429, "request_limit_reached")
    # Seeing why, and buying more, always works.
    assert used(owner, "api_requests")[0] >= 1000
    assert owner.ws("GET").status_code == 200
    give_plan(admin_db, owner, max_api_requests_per_day=5000)
    hand_in()
    assert owner.ws("GET", "/tasks").status_code == 200


def test_a_stranger_cannot_use_up_a_companys_requests(owner, sign_up, client, admin_db):
    client.portal.call(client.app.state.meter.hand_in)
    query = (
        "select coalesce(sum(quantity), 0) as n from app.usage_records"
        " where metric = 'api_requests' and tenant_id = %s"
    )
    before = admin_db.execute(query, (owner.workspace,)).fetchone()["n"]
    stranger = sign_up()
    for _ in range(3):
        assert stranger.ws("GET", "/tasks", of=owner.workspace).status_code == 404
    client.portal.call(client.app.state.meter.hand_in)
    assert admin_db.execute(query, (owner.workspace,)).fetchone()["n"] == before


# The platform --------------------------------------------------------------------------------


def test_usage_and_costs_are_measured(owner, staff, admin_db):
    admin_db.execute(
        "insert into app.ai_requests (tenant_id, purpose, provider, model, status, requested_by,"
        " input_tokens, output_tokens, cost_micros, key_source)"
        " values (%(t)s, 'work', 'openai', 'm', 'succeeded', %(u)s, 100, 50, 7000, 'platform'),"
        " (%(t)s, 'work', 'openai', 'm', 'failed', %(u)s, null, null, 0, 'platform'),"
        " (%(t)s, 'work', 'google', 'm', 'succeeded', %(u)s, 10, 5, 90, 'company')",
        {"t": owner.workspace, "u": owner.id},
    )
    for _ in range(2):  # repeating it doesn't count twice
        assert worker.run_once(role_url("imboni_worker"))
    mine = {u["metric"]: u["quantity"] for u in owner.ws("GET", "/usage").json()}
    assert (mine["ai_requests"], mine["ai_tokens"], mine["ai_cost_micros"]) == (3, 165, 7090)
    company = staff.call("GET", f"/v1/companies/{owner.workspace}").json()
    assert company["ai_cost_micros"] == 7000  # only what Imboni pays for
    report = staff.call("GET", "/v1/reports/usage", params={"days": 7}).json()
    assert len(report["days"]) == 7 and report["days"][-1]["values"]["ai_tokens"] >= 165
    assert {p["provider"] for p in report["providers"]} >= {"openai", "google"}
    assert owner.workspace not in json.dumps(report["integration_failures"])


def test_recurring_revenue_counts_a_year_as_twelve_months(owner, staff, admin_db):
    # A currency that no other test uses, so the numbers are exact.
    plan = new_plan(admin_db, price_year_cents=12000, currency="CHF")
    before = {
        c["currency"]: c for c in staff.call("GET", "/v1/reports/revenue").json()["currencies"]
    }
    subscribe(owner, staff, plan, "year")
    report = staff.call("GET", "/v1/reports/revenue").json()
    now = {c["currency"]: c for c in report["currencies"]}["CHF"]
    start = before.get("CHF", {"monthly_cents": 0, "received_cents": 0})
    assert now["monthly_cents"] - start["monthly_cents"] == 1000
    assert now["received_cents"] - start["received_cents"] == 14400
    assert worker.run_once(role_url("imboni_worker"))
    days = staff.call("GET", "/v1/reports/revenue").json()["days"]
    assert any(d["currency"] == "CHF" and d["monthly_cents"] >= 1000 for d in days)


def test_an_administrator_orders_for_a_company_and_sets_its_tax(owner, staff, plans):
    path = f"/v1/companies/{owner.workspace}"
    body = {"plan_code": plans[0], "interval": "month"}
    assert code(staff.call("POST", f"{path}/orders", json=body)) == (409, "billing_details_missing")
    owner.ws("PUT", "/billing/profile", json=PROFILE)
    tax = {"percent": 0, "note": "Reverse charge"}
    assert staff.call("PUT", f"{path}/tax", json=tax).json() == {
        "percent": 0.0,
        "note": tax["note"],
    }
    assert staff.call("POST", f"{path}/orders", json=body).status_code == 201
    invoice = billing(owner)["open_invoices"][0]
    assert invoice["total_cents"] == 1000
    detail = owner.ws("GET", f"/billing/invoices/{invoice['id']}").json()
    assert detail["tax_note"] == "Reverse charge"
    void = {"reason": "Wrong plan"}
    voided = staff.call("POST", f"/v1/invoices/{invoice['id']}/void", json=void).json()
    assert (voided["status"], voided["void_reason"]) == ("void", "Wrong plan")
    listed = staff.call("GET", "/v1/invoices", params={"q": invoice["number"]}).json()["items"]
    assert [i["company_id"] for i in listed] == [owner.workspace]
    about = staff.call("GET", f"{path}/billing").json()
    assert about["invoices"][0]["number"] == invoice["number"]


def test_a_subscription_by_hand_has_no_invoices(owner, staff, admin_db, plans):
    subscribe(owner, staff, plans[0])
    body = {"plan_code": plans[1], "status": "active", "trial_ends_at": None}
    path = f"/v1/companies/{owner.workspace}/subscription"
    assert staff.call("PUT", path, json=body).json()["price_cents"] is None
    days_pass(admin_db, owner, 400)
    bill(owner)
    now = billing(owner)
    assert now["subscription"]["status"] == "active" and now["open_invoices"] == []


def test_nobody_pays_for_time_without_access(owner, staff, admin_db, plans):
    subscribe(owner, staff, plans[0])
    path = f"/v1/companies/{owner.workspace}/status"
    staff.call("PUT", path, json={"status": "suspended", "reason": "Misuse"})
    days_pass(admin_db, owner, 100)
    bill(owner)
    assert billing(owner)["open_invoices"] == []
    staff.call("PUT", path, json={"status": "active", "reason": "Resolved"})
    bill(owner)
    assert len(billing(owner)["open_invoices"]) == 1


def test_support_sees_failed_work_only_with_the_owners_permission(
    owner, join, staff, sign_up, platform_client, admin_db
):
    administrator = join(owner, "administrator")
    task = owner.add("/tasks", title="Secret failing task")
    agent = owner.add("/agents", display_name="Bo", hashtag="bo", job_title="Clerk")
    admin_db.execute(
        "insert into app.executions (id, root_id, tenant_id, task_id, agent_id, requested_by,"
        " complexity, status, error_code, error_message, finished_at) select id, id, %s, %s, %s, %s,"
        " 'simple', 'failed', 'x', 'It broke', now() from (select gen_random_uuid() as id) new",
        (owner.workspace, task["id"], agent["id"], owner.id),
    )
    path = f"/v1/companies/{owner.workspace}"
    look = lambda who=staff: who.call("POST", f"{path}/failures")  # noqa: E731
    assert code(look()) == (403, "no_support_access")
    reason = {"reason": "You told us that work fails"}
    asked = staff.call("POST", f"{path}/support-access", json=reason).json()["access"][0]
    assert asked["status"] == "requested" and code(look()) == (403, "no_support_access")
    assert "Imboni support asks to see failed work" in told(owner)
    assert told(administrator) == []
    (request,) = owner.ws("GET", "/support-access").json()
    answer = {"decision": "approve", "hours": 1}
    where = f"/support-access/{request['id']}"
    assert code(administrator.ws("PUT", where, json=answer)) == (403, "not_allowed")
    assert owner.ws("PUT", where, json=answer).json()["is_open"]
    seen = look().json()
    assert [(f["title"], f["problem"]) for f in seen] == [("Secret failing task", "It broke")]
    # It belongs to one administrator, not to all of them.
    other = sign_up()
    admin_db.execute("select app.grant_platform_administrator(%s)", (other.email,))
    other = type(other)(platform_client, other.id, other.email, two_step(other.token))
    assert code(look(other)) == (403, "no_support_access")
    entries = owner.ws("GET", "/audit-log", params={"action": "support.viewed"}).json()
    assert entries["total"] == 1
    log = staff.call("GET", "/v1/audit", params={"q": "support.viewed"}).json()
    assert log["total"] >= 1
    owner.ws("PUT", where, json={"decision": "end"})
    assert code(look()) == (403, "no_support_access")
    # Nor can the platform's own database role open it again.
    with psycopg.connect(role_url("imboni_platform")) as conn:
        conn.execute("select set_config('app.user_id', %s, true)", (staff.id,))
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("update app.support_access set status = 'approved'")


def test_support_access_ends_by_itself(owner, staff, admin_db):
    path = f"/v1/companies/{owner.workspace}"
    reason = {"reason": "Looking into it"}
    staff.call("POST", f"{path}/support-access", json=reason)
    (request,) = owner.ws("GET", "/support-access").json()
    owner.ws("PUT", f"/support-access/{request['id']}", json={"decision": "approve", "hours": 1})
    assert code(staff.call("POST", f"{path}/support-access", json=reason)) == (
        409,
        "already_allowed",
    )
    admin_db.execute(
        "update app.support_access set expires_at = now() where id = %s", (request["id"],)
    )
    assert code(staff.call("POST", f"{path}/failures")) == (403, "no_support_access")
    assert staff.call("POST", f"{path}/support-access", json=reason).status_code == 200


def test_support_status_is_not_shown_to_the_company(owner, staff):
    path = f"/v1/companies/{owner.workspace}"
    body = {"status": "open", "note": "Internal remark"}
    assert staff.call("PUT", f"{path}/support", json=body).json()["support_note"] == body["note"]
    found = staff.call("GET", "/v1/companies", params={"support": "open", "page_size": 100}).json()
    assert owner.workspace in {c["id"] for c in found["items"]}
    assert "Internal remark" not in owner.ws("GET", "/audit-log").text


def test_companies_can_be_filtered_and_sorted(owner, staff, plans):
    subscribe(owner, staff, plans[0])
    query = {"subscription": "active", "plan": plans[0]}
    for order_by in ("newest", "name", "ai_cost", "storage", "users"):
        found = staff.call("GET", "/v1/companies", params={**query, "order": order_by}).json()
        assert [c["id"] for c in found["items"]] == [owner.workspace]


def test_platform_health(staff):
    assert worker.run_once(role_url("imboni_worker"))
    states = {s["name"]: s for s in staff.call("GET", "/v1/reports/health").json()}
    assert set(states) == {
        "emails",
        "schedules",
        "database",
        "sign_in",
        "file_storage",
        "virus_scanner",
        "company_api",
        "platform_api",
        "worker",
        "engine",
        "ai_work",
        "files",
        "workflows",
        "starts",
        "removals",
    }
    assert states["database"]["state"] == states["sign_in"]["state"] == "ok"


@pytest.mark.serial
def test_billing_settings(staff, owner, admin_db, plans):
    saved = staff.call("GET", "/v1/billing-settings").json()
    assert saved["is_ready"]
    try:
        changed = staff.call("PUT", "/v1/billing-settings", json={**saved, "tax_percent": None})
        assert changed.json()["is_ready"] is False
        assert code(quote(owner, plans[0])) == (409, "billing_not_ready")
        assert billing(owner)["can_order"] is False
    finally:
        staff.call("PUT", "/v1/billing-settings", json=saved)
    log = staff.call("GET", "/v1/audit", params={"q": "billing_settings"}).json()
    assert log["total"] >= 2


def test_a_plan_for_everyone_needs_a_price(staff, owner):
    plan = {"code": f"q{owner.workspace[:8]}", "name": "X", "max_users": 1, "max_agents": 1}
    plan |= {"name": "Free", "max_storage_mb": 1, "trial_days": 0, "is_public": True}
    assert code(staff.call("POST", "/v1/plans", json=plan)) == (422, "invalid_request")
    made = staff.call("POST", "/v1/plans", json={**plan, "price_month_cents": 500})
    assert made.status_code == 201 and made.json()["price_month_cents"] == 500


def test_an_order_and_the_worker_never_block_each_other(owner, staff, admin_db, plans):
    """Both take the company first and the invoice numbers second."""
    subscribe(owner, staff, plans[0])
    days_pass(admin_db, owner, 32)

    async def both():
        await asyncio.gather(
            asyncio.to_thread(bill, owner), asyncio.to_thread(order, owner, plans[1])
        )

    asyncio.run(asyncio.wait_for(both(), 20))
    kinds = [i["kind"] for i in billing(owner)["open_invoices"]]
    assert "renewal" in kinds
