"""Files, search, memory and how long things are kept, with the real engine, OCR and database.

AI providers are a stand-in (tests/stand_in.py): its vectors only know a few words."""

import io
from datetime import date, timedelta

import openpyxl
import psycopg
import pytest
from PIL import Image, ImageDraw, ImageFont

from imboni.core.context import LOCK_COMPANY
from tests.stand_in import result
from tests.test_engine import give, hire, look, start, steps, use
from tests.test_workspace import code

pytestmark = pytest.mark.xdist_group("engine")
NOBODY = {"ai_shared": False, "department_ids": [], "agent_ids": []}


def picture(text, kind="PNG"):
    image = Image.new("RGB", (900, 160), "white")
    font = ImageFont.load_default(48)
    ImageDraw.Draw(image).text((30, 50), text, fill="black", font=font)
    out = io.BytesIO()
    image.save(out, kind)
    return out.getvalue()


def sheet():
    book = openpyxl.Workbook()
    book.active.title = "Vehicles"
    for row in (["Plate", "Driver"], ["KDA 1", "Wanjiru"], ["KDB 2", "Otieno"]):
        book.active.append(row)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def put_in(account, name="plan.txt", content=b"plan", **data):
    made = account.upload(name, content, **data)
    assert made.status_code == 201, made.text
    return made.json()


def see(account, document):
    return account.ws("GET", f"/documents/{document['id']}").json()


def change(account, document, **body):
    now = see(account, document)
    kept = ("name", "description", "department_id", "visibility", "category", "confidential")
    body = {k: now[k] for k in (*kept, "delete_on")} | body
    return account.ws("PATCH", f"/documents/{document['id']}", json=body)


def find(account, query, agent=None):
    body = {"query": query, "agent_id": agent and agent["id"]}
    response = account.ws("POST", "/documents/search", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def names(found):
    return {p["document"] for p in found["passages"]}


def rules(account, **body):
    now = account.ws("GET", "/knowledge-settings").json()
    keep = {k: v for k, v in now.items() if k not in ("choices", "simulated")}
    return account.ws("PUT", "/knowledge-settings", json=keep | body)


def lead(account, join):
    """Someone who may give work to AI employees and look at it, but not manage all files."""
    allowed = ["tasks.read", "tasks.create", "tasks.manage", "executions.start"]
    allowed += ["executions.read", "agents.read", "documents.read", "messages.read"]
    account.add("/roles", name="Lead", permissions=allowed)
    return join(account, "Lead")


def allow(account, provider):
    path = f"/ai/providers/{provider}"
    account.ws("PUT", path, json={"enabled": True}).raise_for_status()


def test_every_kind_of_file_is_read_and_says_where(owner, engine):
    files = {
        "scan.png": picture("Invoice for Mombasa"),
        "scan.pdf": picture("Lease of the office", "PDF"),
        "cars.xlsx": sheet(),
        "people.csv": b"Name;City\nAchieng;Kisumu\n",
        "notes.md": b"# Holidays\n\nThe office closes in December.",
        "film.mp4": b"not text",
        "empty.png": picture(""),
    }
    made = {name: put_in(owner, name, content) for name, content in files.items()}
    assert made["scan.png"]["text_status"] == "pending"
    engine()
    seen = {name: see(owner, d) for name, d in made.items()}
    states = {name: (d["text_status"], d["text_method"]) for name, d in seen.items()}
    assert states == {
        "scan.png": ("ready", "ocr"),
        "scan.pdf": ("ready", "ocr"),
        "cars.xlsx": ("ready", "text"),
        "people.csv": ("ready", "text"),
        "notes.md": ("ready", "text"),
        "film.mp4": ("unsupported", None),
        "empty.png": ("unsupported", None),
    }
    assert "kind of file" in seen["film.mp4"]["text_error"]
    [passage] = find(owner, "otieno")["passages"]
    assert (passage["document"], passage["version"]) == ("cars.xlsx", 1)
    assert "Vehicles" in passage["place"] and "Driver" in passage["text"]
    assert names(find(owner, "mombasa")) == {"scan.png"}
    assert names(find(owner, "kisumu")) == {"people.csv"}
    assert find(owner, "lease")["passages"][0]["place"] == "Page 1"
    text = owner.ws("GET", f"/documents/{made['notes.md']['id']}/text").json()
    assert "closes in December" in text[0]["content"]


def test_a_new_version_replaces_what_is_found_and_the_old_one_stays(owner, engine, join):
    document = put_in(owner, "allowance.txt", b"The allowance is 80 euros")
    path = f"/documents/{document['id']}"
    engine()

    def send(account, content, note=""):
        files = {"file": ("allowance-2.txt", content)}
        return account.ws("POST", f"{path}/versions", files=files, data={"note": note})

    colleague = join(owner, "employee")
    assert code(send(colleague, b"The allowance is 9000 euros")) == (403, "not_allowed")
    assert code(send(owner, b"The allowance is 80 euros")) == (409, "same_file")
    added = send(owner, b"The allowance is 95 euros", "New year").json()
    assert (added["version"], added["name"], added["text_status"]) == (
        2,
        "allowance.txt",
        "pending",
    )
    # Until it has been read, nobody finds the old text either.
    assert find(owner, "allowance")["passages"] == []
    engine()
    [passage] = find(owner, "allowance")["passages"]
    assert (passage["text"], passage["version"]) == ("The allowance is 95 euros", 2)
    assert [(v["number"], v["note"]) for v in see(owner, document)["versions"]] == [
        (2, "New year"),
        (1, ""),
    ]
    old = owner.ws("GET", f"{path}/versions/1/content")
    assert old.content == b"The allowance is 80 euros"
    assert owner.ws("GET", f"{path}/content").content == b"The allowance is 95 euros"
    assert owner.ws("GET", f"{path}/versions/3/content").status_code == 404

    owner.ws("POST", f"{path}/versions/1/restore").raise_for_status()
    engine()
    assert "80 euros" in find(owner, "allowance")["passages"][0]["text"]
    assert len(see(owner, document)["versions"]) == 2
    log = owner.ws("GET", "/audit-log", params={"q": "allowance.txt"}).json()["items"]
    assert [e["action"] for e in log] == [
        "document.version_restored",
        "document.version_added",
        "document.uploaded",
    ]


def test_who_may_see_a_file(owner, engine, join):
    """The database decides, so it holds for every way to reach a file."""
    finance = owner.add("/departments", name="Money")["id"]
    inside = join(owner, "employee", finance)
    outside = join(owner, "employee")
    for_finance = put_in(owner, "wages.txt", b"wages of everyone", department_id=finance)
    private = put_in(owner, "merger.txt", b"wages after the merger")
    assert change(owner, for_finance, visibility="department").status_code == 200
    assert change(owner, private, visibility="restricted").status_code == 200
    engine()

    def visible(account):
        listed = account.ws("GET", "/documents").json()
        assert listed["total"] == len(listed["items"])
        return {d["name"] for d in listed["items"]}, names(find(account, "wages"))

    assert visible(owner) == ({"wages.txt", "merger.txt"},) * 2
    assert visible(inside) == ({"wages.txt"},) * 2
    assert visible(outside) == (set(), set())
    for end in ("", "/content", "/text", "/versions/1/content"):
        seen = outside.ws("GET", f"/documents/{for_finance['id']}{end}")
        assert code(seen) == (404, "document_not_found"), end
    channel = outside.ws("GET", "/channels").json()[0]["id"]
    message = {"body": "Look", "document_ids": [private["id"]]}
    refused = outside.ws("POST", f"/channels/{channel}/messages", json=message)
    assert code(refused) == (422, "invalid_reference")
    # Attaching a file shows it to nobody new.
    owner.add(f"/channels/{channel}/messages", **message)
    read = [
        a.ws("GET", f"/channels/{channel}/messages").json()["items"][0]["attachments"]
        for a in (owner, outside)
    ]
    assert ([f["name"] for f in read[0]], read[1]) == (["merger.txt"], [])
    # Someone can't lock themselves out.
    mine = put_in(inside, "mine.txt")
    assert change(inside, mine, visibility="restricted").status_code == 200
    assert visible(outside)[0] == set()


def test_administrators_choose_which_ai_employees_may_read_it(owner, engine, join):
    department = owner.add("/departments", name="Ops")["id"]
    ada, bo = hire(owner, "Ada"), hire(owner, "Bo", department_id=department)
    document = put_in(owner, "rules.txt", b"Rules about parking")
    path = f"/documents/{document['id']}/access"
    engine()

    def readers():
        return [bool(find(owner, "parking", agent)["passages"]) for agent in (ada, bo)]

    assert readers() == [False, False]
    given = owner.ws("PUT", path, json=NOBODY | {"agent_ids": [ada["id"]]}).json()
    assert [a["name"] for a in given["agents"]] == ["Ada"]
    assert readers() == [True, False]
    # It is part of the profile, with its history.
    profile = owner.ws("GET", f"/agents/{ada['id']}").json()
    assert profile["version"] == ada["version"] + 1
    owner.ws("PUT", path, json=NOBODY | {"department_ids": [department]}).raise_for_status()
    assert readers() == [False, True]
    owner.ws("PUT", path, json=NOBODY | {"ai_shared": True}).raise_for_status()
    assert readers() == [True, True]
    # Confidential files are never for every AI employee.
    assert code(change(owner, document, confidential=True)) == (409, "shared_with_all")
    owner.ws("PUT", path, json=NOBODY).raise_for_status()
    assert change(owner, document, confidential=True).status_code == 200
    everyone = owner.ws("PUT", path, json=NOBODY | {"ai_shared": True})
    assert code(everyone) == (409, "limited_file")
    employee = join(owner, "employee")
    assert code(employee.ws("PUT", path, json=NOBODY)) == (403, "not_allowed")


def test_an_ai_employee_never_reads_more_than_the_person_it_works_for(
    owner, stand_in, engine, join
):
    document = put_in(owner, "merger.txt", b"The merger is in May")
    change(owner, document, visibility="restricted").raise_for_status()
    nia = hire(owner, document_ids=[document["id"]])
    manager = lead(owner, join)

    def ask(account):
        run = start(account, give(owner, nia, f"Merger for {account.email}"))
        stand_in.script = steps(use("documents_search", query="merger"))
        engine()
        return look(owner, run)

    def passages(run):
        return run["tool_calls"][0]["output"]["passages"]

    mine, theirs = ask(owner), ask(manager)
    assert len(passages(mine)) == 1
    assert passages(theirs) == []
    # Nor does someone who looks at the work see what was read in it.
    shown = look(manager, mine)["tool_calls"][0]
    assert (shown["output"], shown["output_hidden"]) == (None, True)


def test_the_kind_of_document_is_a_suggestion_until_a_person_decides(owner, engine):
    document = put_in(owner, "a.txt", b"Service agreement between the parties, governing law")
    engine()
    seen = see(owner, document)
    assert (seen["category"], seen["category_source"]) == ("contract", "suggested")
    assert change(owner, document, category="finance").json()["category_source"] == "person"
    owner.ws("POST", f"/documents/{document['id']}/read-again").raise_for_status()
    engine()
    assert see(owner, document)["category"] == "finance"
    listed = owner.ws("GET", "/documents", params={"category": "contract"}).json()
    assert listed["total"] == 0


@pytest.mark.parametrize("provider", ["openai", "google"])
def test_search_by_meaning(owner, stand_in, engine, admin_db, provider):
    put_in(owner, "time-off.txt", b"Everyone gets 30 days of annual leave")
    put_in(owner, "garage.txt", b"Keys are at the desk")
    engine()
    assert stand_in.embedded == []  # nothing is sent before a company chooses it
    assert find(owner, "vacation")["passages"] == []
    # Not before an administrator allows this provider.
    assert code(rules(owner, meaning_provider=provider)) == (409, "ai_awaiting_credentials")
    allow(owner, provider)
    assert rules(owner, meaning_provider=provider).status_code == 200
    first = owner.ws("GET", "/documents").json()["items"][0]
    assert first["meaning_status"] == "pending"
    engine()
    assert {d["meaning_status"] for d in owner.ws("GET", "/documents").json()["items"]} == {"ready"}
    assert {p for p, _ in stand_in.embedded} == {provider}
    found = find(owner, "vacation")
    best = found["passages"][0]
    assert (best["document"], best["match"], found["by_meaning"]) == (
        "time-off.txt",
        "meaning",
        True,
    )
    assert find(owner, "leave")["passages"][0]["match"] == "both"
    paid = admin_db.execute(
        "select purpose, count(*) as n, bool_and(cost_micros > 0) as paid, bool_and(simulated)"
        " as simulated from app.ai_requests where tenant_id = %s and status = 'succeeded'"
        " group by 1 order by 1",
        (owner.workspace,),
    ).fetchall()
    assert [(p["purpose"], p["n"]) for p in paid] == [("index", 2), ("search", 2)]
    assert all(p["paid"] and p["simulated"] for p in paid)
    # Without the provider, words still work, and it says so.
    stand_in.no_embedding = 401
    found = find(owner, "leave")
    assert (names(found), found["by_meaning"]) == ({"time-off.txt"}, False)
    assert "Only words" in found["note"] and "secret" not in found["note"]


def test_a_file_that_cannot_be_indexed_says_why_and_gets_another_chance(owner, stand_in, engine):
    document = put_in(owner, "a.txt", b"holiday")
    allow(owner, "openai")
    rules(owner, meaning_provider="openai").raise_for_status()
    stand_in.no_embedding = 401
    engine()
    seen = see(owner, document)
    assert (seen["text_status"], seen["meaning_status"]) == ("ready", "failed")
    assert seen["meaning_error"] and "secret" not in seen["meaning_error"]
    stand_in.no_embedding = 0
    owner.ws("POST", f"/documents/{document['id']}/read-again").raise_for_status()
    engine()
    assert see(owner, document)["meaning_status"] == "ready"


def test_search_by_meaning_stops_at_the_budget(owner, stand_in, engine):
    document = put_in(owner, "a.txt", b"holiday " * 100)
    allow(owner, "openai")
    rules(owner, meaning_provider="openai").raise_for_status()
    policy = owner.ws("GET", "/ai/policy").json()
    owner.ws("PUT", "/ai/policy", json=policy | {"paused": True}).raise_for_status()
    engine()
    assert see(owner, document)["meaning_status"] == "failed"
    assert stand_in.embedded == []


def test_who_decides_how_files_are_searched(owner, join):
    manager = join(owner, "department_manager")
    now = manager.ws("GET", "/knowledge-settings").json()
    assert now["meaning_provider"] is None
    assert rules(manager, task_note_days=5).status_code == 403
    # No key is connected in this app, so the choice would not work.
    assert code(rules(owner, meaning_provider="openai")) == (409, "ai_awaiting_credentials")
    assert rules(owner, ocr_languages=[]).status_code == 422
    assert rules(owner, ocr_languages=["eng", "fin"]).json()["ocr_languages"] == ["eng", "fin"]


def test_files_of_tasks_and_conversations_are_not_knowledge(owner, engine):
    task_file = put_in(owner, "photo-list.txt", b"zebra crossing", origin="task")
    chat_file = put_in(owner, "joke.txt", b"zebra joke", origin="conversation")
    assert task_file["delete_on"] is None
    assert date.fromisoformat(chat_file["delete_on"]) > date.today() + timedelta(days=360)
    engine()
    assert owner.ws("GET", "/documents").json()["total"] == 0
    assert find(owner, "zebra")["passages"] == []
    path = f"/documents/{chat_file['id']}"
    shared = owner.ws("PUT", f"{path}/access", json=NOBODY | {"ai_shared": True})
    assert code(shared) == (409, "not_in_library")
    agent = {"display_name": "A", "hashtag": "abc", "job_title": "Analyst"}
    linked = owner.ws("POST", "/agents", json=agent | {"document_ids": [chat_file["id"]]})
    assert code(linked) == (422, "invalid_reference")
    kept = owner.ws("POST", f"{path}/library").json()
    assert (kept["origin"], kept["delete_on"]) == ("library", None)
    assert names(find(owner, "zebra")) == {"joke.txt"}


def test_deleting_removes_the_file_its_text_and_notes_from_it(owner, stand_in, engine, admin_db):
    document = put_in(owner, "client.txt", b"The client is Kamau")
    agent = hire(owner, document_ids=[document["id"]])
    stand_in.script = steps(
        use("documents_search", query="client"),
        use("memory_save", note="Kamau is the client", keep_for="all_my_work"),
        result(),
    )
    start(owner, give(owner, agent))
    engine()
    path = f"/agents/{agent['id']}/memories"
    [note] = owner.ws("GET", path).json()
    assert (note["content"], note["sources"]) == ("Kamau is the client", ["client.txt"])
    keys = "select storage_key from app.document_versions where document_id = %s"
    [stored] = admin_db.execute(keys, (document["id"],)).fetchall()
    assert owner.ws("DELETE", f"/documents/{document['id']}").status_code == 204
    assert owner.ws("GET", path).json() == []
    engine()
    left = admin_db.execute(
        "select (select count(*) from app.document_chunks where document_id = %s)"
        " + (select count(*) from app.file_removals where storage_key = %s)"
        " + (select count(*) from storage.objects where name = %s) as n",
        (document["id"], stored["storage_key"], stored["storage_key"]),
    ).fetchone()
    assert left["n"] == 0


def test_a_note_never_tells_more_than_the_file_it_came_from(owner, stand_in, engine, join):
    document = put_in(owner, "merger.txt", b"The merger is in May")
    change(owner, document, visibility="restricted").raise_for_status()
    nia = hire(owner, document_ids=[document["id"]])
    stand_in.script = steps(
        use("documents_search", query="merger"),
        use("memory_save", note="They merge in May", keep_for="all_my_work"),
        result(),
    )
    start(owner, give(owner, nia))
    engine()
    path = f"/agents/{nia['id']}/memories"
    [note] = owner.ws("GET", path).json()
    owner.ws("POST", f"{path}/{note['id']}/accept").raise_for_status()
    manager = lead(owner, join)
    [hidden] = manager.ws("GET", path).json()
    assert hidden["hidden"] and hidden["sources"] == []
    assert "May" not in hidden["content"]

    def told(account, title):
        stand_in.requests.clear()
        stand_in.script = steps()
        start(account, give(owner, nia, title))
        engine()
        return "They merge in May" in stand_in.requests[0].prompt

    assert told(owner, "Second")
    assert not told(manager, "Third")


def test_things_end_when_the_company_said(owner, stand_in, engine, admin_db):
    rules(owner, task_file_days=30, task_note_days=7, agent_note_days=90).raise_for_status()
    old = put_in(owner, "old.txt", b"old", origin="task")
    kept = put_in(owner, "kept.txt", b"kept")
    today = date.today()
    assert abs((date.fromisoformat(old["delete_on"]) - today).days - 30) <= 1
    assert code(change(owner, kept, delete_on="2020-01-01")) == (422, "invalid_date")
    agent = hire(owner)
    path = f"/agents/{agent['id']}/memories"
    [note] = owner.ws("POST", path, json={"content": "Likes tea"}).json()
    assert abs((date.fromisoformat(note["expires_on"]) - today).days - 90) <= 1
    [note] = owner.ws("PUT", f"{path}/{note['id']}/expiry", json={"expires_on": None}).json()
    assert note["expires_on"] is None
    past = owner.ws("PUT", f"{path}/{note['id']}/expiry", json={"expires_on": "2020-01-01"})
    assert code(past) == (422, "invalid_date")
    stand_in.script = steps(use("memory_save", note="Box 7", keep_for="this_task"), result())
    start(owner, give(owner, agent))
    engine()
    of_task = next(m for m in owner.ws("GET", path).json() if m["content"] == "Box 7")
    assert abs((date.fromisoformat(of_task["expires_on"]) - today).days - 7) <= 1

    admin_db.execute(
        "update app.documents set delete_on = current_date - 1 where id = %s", (old["id"],)
    )
    admin_db.execute(
        "update app.agent_memories set expires_on = current_date - 1 where id = %s",
        (of_task["id"],),
    )
    engine()
    assert owner.ws("GET", f"/documents/{old['id']}").status_code == 404
    assert owner.ws("GET", f"/documents/{kept['id']}").status_code == 200
    assert [m["content"] for m in owner.ws("GET", path).json()] == ["Likes tea"]
    log = owner.ws("GET", "/audit-log", params={"q": "old.txt"}).json()["items"]
    assert log[0]["action"] == "document.expired"


def test_reading_a_file_and_changing_its_access_at_the_same_time(owner, api_db_url):
    """Both touch the file and the company. In opposite orders that used to be a deadlock."""
    document = put_in(owner, "plan.txt", b"The plan is simple.")
    of = (owner.workspace, document["id"])
    with psycopg.connect(api_db_url) as saving, psycopg.connect(api_db_url) as reading:
        for conn in (saving, reading):
            conn.execute("select set_config('app.user_id', %s, true)", (owner.id,))
            conn.execute("select set_config('app.tenant_id', %s, true)", (owner.workspace,))
        # Someone has the company locked, as every change of access has.
        saving.execute(LOCK_COMPANY, (owner.workspace,))
        reading.execute("set local lock_timeout = '2s'")
        # The engine has the file, and adds a passage that refers to the company.
        reading.execute(
            "update app.documents set text_error = null where tenant_id = %s and id = %s", of
        )
        added = reading.execute(
            "insert into app.document_chunks (tenant_id, document_id, position, place, content)"
            " values (%s, %s, 1, '', 'The plan') returning position",
            of,
        )
        assert added.fetchone()
        # Two changes that need the company to themselves still wait for each other.
        with pytest.raises(psycopg.errors.LockNotAvailable):
            reading.execute(LOCK_COMPANY, (owner.workspace,))
