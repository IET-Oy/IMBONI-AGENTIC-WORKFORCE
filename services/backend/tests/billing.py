"""Helpers for tests about money. The billing settings belong to the whole platform, so every test
uses the same ones and only sets them once."""

import secrets

PROFILE = {"name": "Acme Oy", "address": "Main street 1\nNairobi", "vat_id": "", "email": ""}


def set_up_billing(admin_db):
    admin_db.execute(
        "update app.billing_settings set seller_name = 'Test Seller', seller_address = 'Street 1',"
        " bank_details = 'Test bank 123', tax_percent = 20, payment_days = 14, grace_days = 7"
        " where tax_percent is distinct from 20"
    )


def new_plan(admin_db, **values):
    """A plan of its own for each test. Prices are made up."""
    plan = {
        "code": f"p{secrets.token_hex(6)}",
        "name": "Test plan",
        "max_users": 5,
        "max_agents": 5,
        "max_storage_mb": 100,
        "trial_days": 0,
        "is_public": True,
        **values,
    }
    admin_db.execute(
        f"insert into app.plans ({', '.join(plan)}) values ({', '.join(['%s'] * len(plan))})",
        list(plan.values()),
    )
    return plan["code"]
