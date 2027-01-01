"""Every default AI employee does a realistic piece of its job, from the task to the report.

The answers come from a script (tests/stand_in.py), not from a real AI service. So these tests prove
that each one is allowed and able to do its work through the shared engine, gateway and approvals.
They say nothing about how good a real model's texts are.
"""

from datetime import date, timedelta
from typing import NamedTuple

import pytest

from imboni.modules.records.defaults import REGISTERS
from imboni.modules.workforce.catalogue import IMPLEMENTED
from imboni.modules.workforce.default_agents import AGENTS, COMMON
from imboni.modules.workforce.defaults import DEPARTMENTS
from tests.stand_in import plan, refs, result
from tests.test_engine import decide, look, messages, start, steps, use

pytestmark = pytest.mark.xdist_group("engine")


class Job(NamedTuple):
    code: str
    task: str
    # The records it keeps: list, an earlier record in it, and what it adds.
    register: str
    earlier: tuple[str, dict]
    new: tuple[str, dict]
    # A document the company has, and one that is missing.
    known: str
    missing: tuple[str, str]
    # A sensitive action that it can only propose.
    action: str
    proposal: str
    # What the report has to say. Comes from the document that was missing.
    finding: str


JOBS = [
    Job(
        "finn",
        "Process the invoice of Acacia Oy",
        "invoices",
        ("Rent for May", {"other_party": "Harbour House", "amount": 900, "due_on": "2027-05-31"}),
        (
            "Acacia Oy 41",
            {"other_party": "Acacia Oy", "amount": "1200", "status": "Matched"},
        ),
        "Order 7 to Acacia Oy: 10 chairs for 1200 euros in all.",
        ("Delivery note of order 7", "Delivery note for order 7: 10 chairs arrived on 3 May."),
        "payment",
        "Pay invoice 41 of Acacia Oy",
        "10 chairs arrived",
    ),
    Job(
        "hera",
        "Prepare the first week of Lindiwe",
        "employees",
        ("Sipho", {"role": "Driver", "started_on": "2025-02-01"}),
        ("Lindiwe", {"role": "Accountant", "contract": "Permanent"}),
        "Onboarding checklist: contract, laptop, first meeting with the manager.",
        ("Signed contract of Lindiwe", "Contract: Lindiwe starts on 1 June as an accountant."),
        "hr_decision",
        "Confirm the probation period of Lindiwe",
        "starts on 1 June",
    ),
    Job(
        "atlas",
        "Prepare a quotation for Baobab Hotel",
        "opportunities",
        ("Baobab, lobby", {"customer": "Baobab Hotel", "stage": "Won", "amount": 4000}),
        ("Baobab, terrace", {"customer": "Baobab Hotel", "stage": "Proposal", "amount": "6000"}),
        "Price list: a terrace set costs 600 euros.",
        ("Wishes of Baobab Hotel", "Baobab Hotel asks for 10 terrace sets before July."),
        "external_message",
        "Send the quotation to Baobab Hotel",
        "10 terrace sets",
    ),
    Job(
        "maya",
        "Plan the summer campaign",
        "campaigns",
        ("Spring", {"goal": "50 visits", "result": "61 visits", "status": "Measured"}),
        ("Summer", {"goal": "80 visits", "channel": "Newsletter", "status": "Planned"}),
        "Brand guide: friendly, short sentences, always with the logo.",
        ("Marketing budget for summer", "The summer campaign may cost 2500 euros."),
        "external_message",
        "Publish the summer newsletter",
        "2500 euros",
    ),
    Job(
        "amara",
        "Answer the complaint of Wanjiru",
        "cases",
        ("Late parcel", {"customer": "Omar", "kind": "Complaint", "status": "Solved"}),
        ("Broken chair", {"customer": "Wanjiru", "kind": "Complaint", "status": "Working on it"}),
        "Returns policy: a broken product is replaced within 14 days.",
        ("Order of Wanjiru", "Wanjiru bought the chair on 2 May, order 88."),
        "external_message",
        "Offer Wanjiru a new chair",
        "order 88",
    ),
    Job(
        "orion",
        "Find out why packing stopped",
        "daily_log",
        ("Packing stopped", {"happened_on": "2027-04-02", "cause": "No tape"}),
        ("Packing stopped again", {"happened_on": "2027-05-03", "kind": "Disruption"}),
        "Packing procedure: check tape and labels every morning.",
        ("Shift report of 3 May", "Shift report: the label printer failed at 10:15."),
        "production_operation",
        "Restart the label printer line",
        "label printer failed",
    ),
    Job(
        "pulse",
        "Report on the warehouse project",
        "milestones",
        ("Floor ready", {"project": "Warehouse", "status": "Reached"}),
        ("Shelves ready", {"project": "Warehouse", "planned_for": "2027-06-15"}),
        "Project plan: floor, then shelves, then opening on 1 July.",
        ("Schedule of the shelf builder", "The shelf builder needs until 20 June."),
        "financial_commitment",
        "Pay for a second team to keep the opening date",
        "until 20 June",
    ),
    Job(
        "mercury",
        "Buy new packing tape",
        "purchases",
        ("Labels", {"requested_by": "Orion", "supplier": "Paperi", "status": "Delivered"}),
        ("Tape, 200 rolls", {"requested_by": "Packing", "quantity": "200", "status": "Comparing"}),
        "Purchasing policy: compare offers above 100 euros.",
        ("Offer of Teippi Oy", "Teippi Oy offers 200 rolls for 380 euros, delivered in 3 days."),
        "financial_commitment",
        "Order 200 rolls from Teippi Oy",
        "380 euros",
    ),
    Job(
        "ada",
        "Write the minutes of the team meeting",
        "meetings",
        ("April meeting", {"held_on": "2027-04-05", "decisions": "New logo"}),
        ("May meeting", {"held_on": "2027-05-04", "actions": "Order chairs by 10 May"}),
        "Minutes template: decisions first, then actions with owner and date.",
        ("Notes of the May meeting", "Notes: the team will order chairs by 10 May."),
        "external_message",
        "Send the minutes to the auditor",
        "order chairs by 10 May",
    ),
    Job(
        "nexus",
        "Renew the design software",
        "technology",
        ("Mail service", {"kind": "Software", "renew_by": "2027-09-01"}),
        ("Design software", {"kind": "Software", "used_by": "Marketing", "status": "To update"}),
        "IT policy: remove unused licences before renewing.",
        ("Licence list of the design software", "Licence list: 6 of 10 licences are used."),
        "account_change",
        "Remove 4 unused licences",
        "6 of 10 licences",
    ),
    Job(
        "cyra",
        "Check the web shop",
        "security",
        ("Old password rule", {"system": "Mail", "kind": "Policy gap", "status": "Fixed"}),
        (
            "Web shop lacks protections",
            {"system": "Web shop", "kind": "Weakness", "harm": "Medium"},
        ),
        "Security policy: every website tells browsers to use secure connections only.",
        ("Last scan of the web shop", "Scan report: the shop runs an outdated image library."),
        "security_remediation",
        "Update the image library of the web shop",
        "outdated image library",
    ),
    Job(
        "justus",
        "Review the lease of the new office",
        "contracts",
        ("Old office", {"other_party": "Harbour House", "ends_on": "2027-08-31"}),
        ("New office", {"other_party": "City Homes", "value": "24000", "risk": "Medium"}),
        "Company standard: leases end with three months of notice.",
        ("Lease of the new office", "Clause 9: the lease ends with twelve months of notice."),
        "legal_agreement",
        "Sign the lease of the new office",
        "twelve months of notice",
    ),
    Job(
        "nova",
        "Test a paper-based tape",
        "experiments",
        ("Glue test", {"question": "Does glue hold?", "status": "Concluded"}),
        ("Paper tape", {"question": "Does paper tape hold 10 kg?", "status": "Concluded"}),
        "Research goal: less plastic in every parcel.",
        ("Results of the tape test", "Tape test: paper tape held 12 kg in 9 of 10 parcels."),
        "production_operation",
        "Try paper tape in one packing line",
        "held 12 kg",
    ),
    Job(
        "sage",
        "Report on the first quarter",
        "goals",
        ("Grow sales", {"measured_by": "Revenue", "target": "100000", "status": "On track"}),
        ("Loyal customers", {"measured_by": "Repeat orders", "target": "40%", "now": "35%"}),
        "Strategy: grow with customers we already have.",
        ("Sales of the first quarter", "First quarter: 35% of the orders were repeat orders."),
        "financial_commitment",
        "Move 5000 euros to customer loyalty",
        "35% of the orders",
    ),
    Job(
        "grant",
        "Check the green packaging call",
        "funding",
        ("Export call", {"funder": "City", "status": "Declined"}),
        ("Green packaging", {"funder": "Region", "deadline": "2027-09-30", "eligible": "Yes"}),
        "The company has 12 employees and is registered in Kenya.",
        ("Guide of the green packaging call", "Eligible: companies with fewer than 50 employees."),
        "external_message",
        "Submit the application for green packaging",
        "fewer than 50 employees",
    ),
    Job(
        "apollo",
        "Decide about a folding chair",
        "roadmap",
        ("Terrace set", {"customer_problem": "Seats outside", "status": "Launched"}),
        ("Folding chair", {"customer_problem": "No room to store chairs", "value": "High"}),
        "Product goal: furniture for small places.",
        ("Customer feedback of April", "Feedback: 14 of 40 customers want chairs that fold."),
        "financial_commitment",
        "Pay for a prototype of the folding chair",
        "14 of 40 customers",
    ),
    Job(
        "titan",
        "Plan the service of the forklift",
        "maintenance",
        ("Heating", {"asset": "Boiler", "status": "Done"}),
        ("Forklift service", {"asset": "Forklift 2", "due_on": "2027-06-01", "kind": "Planned"}),
        "Maintenance rule: a forklift is serviced every 500 hours.",
        ("Hour counter of forklift 2", "Forklift 2 has run 512 hours since its last service."),
        "financial_commitment",
        "Hire Nosto Oy for the forklift service",
        "512 hours",
    ),
]


@pytest.fixture
def team(owner):
    """The whole default workforce, switched on by the owner."""
    owner.ws("POST", "/agents/default-team").raise_for_status()
    found = owner.ws("GET", "/agents", params={"page_size": 50}).json()["items"]
    for agent in found:
        path = f"/agents/{agent['id']}/status"
        owner.ws("PUT", path, json={"status": "active"}).raise_for_status()
    return {agent["hashtag"]: agent for agent in found}


def register_of(account, code):
    name = next(r.name for r in REGISTERS if r.code == code)
    return next(r for r in account.ws("GET", "/registers").json() if r["name"] == name)


def propose(action, title, system_id=None):
    return use(
        "actions_propose",
        action_type=action,
        title=title,
        reason="The documents show that it is needed.",
        particulars=[{"name": "What", "value": title}],
        impact="Small, and it can be undone.",
        amount=None,
        currency=None,
        risk="low",
        system_id=system_id,
    )


def authorise(account, **more):
    body = {
        "name": "Web shop",
        "kind": "website",
        "address": "https://shop.example.com/",
        "scope": "Look at it from outside",
        "valid_until": str(date.today() + timedelta(days=30)),
        "confirmed": True,
    }
    return account.add("/governance/systems", **{**body, **more})[0]


def give_file(account, run, text):
    """What a person does when an AI employee asks for a document."""
    request = look(account, run)["document_requests"][-1]
    assert (request["status"], request["can_answer"]) == ("requested", True)
    file = account.upload("missing.txt", text.encode()).json()
    path = f"/information-requests/{request['id']}/answer"
    answered = account.ws("POST", path, json={"document_id": file["id"]})
    assert answered.status_code == 200, answered.text
    return answered.json()


def test_every_job_is_complete():
    assert len(AGENTS) == 18 and len(DEPARTMENTS) == 16
    assert {j.code for j in JOBS} | {"chief"} == {a.code for a in AGENTS}
    assert {a.department for a in AGENTS} - {None} == {d.code for d in DEPARTMENTS}
    assert {r.department for r in REGISTERS} == {d.code for d in DEPARTMENTS}
    assert len({r.code for r in REGISTERS}) == len(REGISTERS)
    for agent in AGENTS:
        for part in (agent.responsibilities, agent.knowledge_needs):
            assert len(part) >= 4, agent.code
        assert agent.reports_due and len(agent.escalate_when) >= 3, agent.code
        assert len(agent.kpis) == 5 and set(COMMON) - set(agent.tools) <= {"records.save"}
        assert set(COMMON) <= IMPLEMENTED
    assert "qualified lawyer" in next(a for a in AGENTS if a.code == "justus").notice


@pytest.mark.parametrize("job", JOBS, ids=[j.code for j in JOBS])
def test_does_its_job(owner, team, stand_in, engine, job):
    agent = team[job.code]
    register = register_of(owner, job.register)
    path = f"/registers/{register['id']}/records"
    old = owner.add(path, title=job.earlier[0], values=job.earlier[1])
    known = owner.upload(f"{job.code}.txt", job.known.encode()).json()
    access = {"ai_shared": True}
    owner.ws("PUT", f"/documents/{known['id']}/access", json=access).raise_for_status()
    system = authorise(owner) if job.code == "cyra" else None

    checks = [use("systems_monitor", system_id=system["id"])] if system else []
    stand_in.script = steps(
        use("records_read", register_id=None, words=None),
        use("records_read", register_id=register["id"], words=None),
        use("documents_search", query=job.known.split(":")[0]),
        *checks,
        use("documents_request", title=job.missing[0], reason="I can't finish without it."),
        use("documents_search", query=job.finding),
        use(
            "records_save",
            register_id=register["id"],
            record_id=None,
            version=None,
            title=job.new[0],
            values=[{"field": k, "value": v} for k, v in job.new[1].items()],
            why="So that everyone finds it.",
        ),
        use("messages_post", channel="general", body=f"{job.task}: ready", why="People wait."),
        use("reports_draft", title=f"Report: {job.task}", body=f"We found: {job.finding}."),
        propose(job.action, job.proposal, system and system["id"]),
        lambda asked: result(f"We found: {job.finding}.", sorted(set(refs(asked)))),
    )
    run = start(owner, owner.add("/tasks", title=job.task, assignee_agent_id=agent["id"]))
    engine()

    # It read what it may, and asks a person for what is missing.
    seen = look(owner, run)
    assert seen["status"] == "waiting_approval", seen
    calls = {c["tool"]: c for c in seen["tool_calls"] if c["tool"] != "records.read"}
    records = [c for c in seen["tool_calls"] if c["tool"] == "records.read"][1]["output"]
    assert [r["title"] for r in records["records"]] == [old["title"]]
    assert calls["documents.search"]["output"]["passages"][0]["text"] == job.known
    assert seen["document_requests"][0]["title"] == job.missing[0]
    give_file(owner, run, job.missing[1])
    engine()

    # Its way of working is "assisted": nothing changes before a person confirms it.
    assert owner.ws("GET", path).json()["total"] == 1
    assert decide(owner, run).status_code == 200
    engine()
    saved = owner.ws("GET", path, params={"q": job.new[0]}).json()["items"][0]
    assert saved["title"] == job.new[0]
    assert saved["created_by_name"] == f"{agent['display_name']} (AI) for Olive Owner"
    assert messages(owner) == []
    decide(owner, run)
    engine()
    assert messages(owner)[0]["body"] == f"{job.task}: ready"
    approval = next(c for c in look(owner, run)["tool_calls"] if c["status"] == "waiting_approval")
    asked = owner.ws("GET", f"/approvals/{approval['approval_id']}").json()
    assert (asked["action_type"], asked["needs_person"]) == (job.action, True)
    assert ("Web shop" in asked["details"]) == (job.code == "cyra")
    decide(owner, run)
    engine()

    done = look(owner, run)
    assert (done["status"], done["result"]["outcome"]) == ("succeeded", "completed"), done
    assert job.finding in done["result"]["summary"] and job.finding in done["drafts"][0]["body"]
    assert "missing.txt" in [s["document"] for s in done["result"]["sources"]]
    assert {"record", "document", "message", "approval"} <= {
        e["type"] for e in done["result"]["evidence"]
    }
    # Only the legal texts carry a notice, and Imboni adds it itself.
    assert ("not legal advice" in done["result"]["notice"]) == (job.code == "justus")
    assert ("not legal advice" in done["drafts"][0]["body"]) == (job.code == "justus")
    told = stand_in.requests[0]
    assert agent["job_title"] in str(told.body)
    # Its work counts, from real records.
    scope = {"agent_id": agent["id"]}
    assert owner.ws("GET", "/performance", params=scope).status_code == 200


def test_the_chief_coordinates_departments(owner, team, stand_in, engine):
    """It passes a part on, gets the answer, and reports. The colleague keeps its own limits."""
    chief, finn = team["chief"], team["finn"]
    register = register_of(owner, "invoices")
    owner.add(
        f"/registers/{register['id']}/records", title="Rent", values={"other_party": "Harbour"}
    )

    def script(asked):
        if asked.planning:
            return plan()
        if "FINN" in asked.system.split(",")[0]:
            if not asked.results:
                return use("records_read", register_id=register["id"], words=None)
            return result("One invoice is open: Rent.")
        done = [name for name, _ in asked.results]
        if not done:
            # Not its own records, and not shared with the company.
            return use("records_read", register_id=register["id"], words=None)
        if "work_delegate" not in done:
            return use(
                "work_delegate",
                agent_id=finn["id"],
                work="List the open invoices",
                deliverable="A short list",
                due_on=None,
                priority="normal",
            )
        if "reports_draft" not in done:
            return use("reports_draft", title="Weekly briefing", body="Open: Rent.")
        return result("Finance has one open invoice: Rent.")

    stand_in.script = script
    task = owner.add("/tasks", title="Weekly briefing", assignee_agent_id=chief["id"])
    run = start(owner, task)
    engine()
    done = look(owner, run)
    assert done["status"] == "succeeded", done
    calls = [(c["tool"], c["status"]) for c in done["tool_calls"]]
    assert calls == [
        ("records.read", "failed"),
        ("work.delegate", "succeeded"),
        ("reports.draft", "succeeded"),
    ]
    assert done["colleagues"][0]["agent_name"] == "FINN"


def test_every_part_can_be_changed_and_restored(owner, team):
    justus = owner.ws("GET", f"/agents/{team['justus']['id']}").json()
    assert justus["notice"] and justus["reports_due"] and justus["escalate_when"]
    changed = {
        "display_name": "Lex",
        "hashtag": "lex",
        "notice": "Check with our lawyer.",
        "reports_due": ["Yearly: everything"],
        "escalate_when": ["Always"],
        "knowledge_needs": ["Our contracts"],
    }
    path = f"/agents/{justus['id']}"
    saved = owner.ws("PUT", path, json={**justus, **changed})
    assert saved.status_code == 200, saved.text
    assert {k: saved.json()[k] for k in changed} == changed
    restored = owner.ws("POST", f"{path}/restore-default")
    assert restored.status_code == 200, restored.text
    assert restored.json()["notice"] == justus["notice"]
    assert restored.json()["reports_due"] == justus["reports_due"]
    assert restored.json()["display_name"] == "Lex"
