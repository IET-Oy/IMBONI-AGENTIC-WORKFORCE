"""Departments, AI employee profiles, templates, history and pictures."""

import io
import uuid

import httpx
import pytest
from PIL import Image

from tests.conftest import SECRET_KEY, SUPABASE_URL, png
from tests.test_workspace import code

NEW = {"display_name": "Nia", "hashtag": "nia", "job_title": "Analyst"}
READY = {
    **NEW,
    "job_description": "Analyses things.",
    "responsibilities": ["Analyse"],
    "system_instructions": "Check every figure.",
    "model_provider": "anthropic",
    "model": "claude-opus-5-6",
}
ALWAYS = ["financial", "legal", "personnel", "cybersecurity", "production", "accounts"]


def edit(account, agent, **changes):
    return account.ws("PUT", f"/agents/{agent['id']}", json={**agent, **changes})


def status(account, agent, to, **more):
    return account.ws("PUT", f"/agents/{agent['id']}/status", json={"status": to, **more})


def load(account, agent):
    return account.ws("GET", f"/agents/{agent['id']}").json()


# Departments


def test_company_starts_with_the_sixteen_departments_and_can_change_them(owner):
    departments = owner.ws("GET", "/departments").json()
    assert len(departments) == 16
    finance = next(d for d in departments if d["name"] == "Finance & Accounting")
    path = f"/departments/{finance['id']}"
    detail = owner.ws("GET", path).json()
    assert detail["description"] and detail["objectives"] and detail["kpis"]
    assert detail["procedures"]
    document = owner.upload().json()["id"]
    changed = {
        **detail,
        "name": "Money",
        "objectives": ["Stay solvent"],
        "manager_member_id": owner.member_id(),
        "document_ids": [document],
        "max_autonomy": "advisory",
    }
    saved = owner.ws("PUT", path, json=changed).json()
    assert (saved["name"], saved["objectives"]) == ("Money", ["Stay solvent"])
    assert [d["name"] for d in saved["documents"]] == ["plan.txt"]
    # Adding the defaults again doesn't bring the renamed one back.
    assert owner.ws("POST", "/departments/defaults").json() == {"added": 0}
    # An edit that started before that save is refused.
    assert code(owner.ws("PUT", path, json=changed)) == (409, "changed_meanwhile")


def test_departments_can_be_reorganised_without_loops(owner):
    top = owner.add("/departments", name="Top")
    part = owner.add("/departments", name="Part", parent_id=top["id"])
    loop = {**top, "parent_id": part["id"]}
    assert code(owner.ws("PUT", f"/departments/{top['id']}", json=loop)) == (422, "reporting_loop")
    archived = {**top, "status": "archived"}
    assert code(owner.ws("PUT", f"/departments/{top['id']}", json=archived)) == (
        409,
        "department_has_parts",
    )
    paused = owner.ws("PUT", f"/departments/{part['id']}", json={**part, "status": "inactive"})
    assert paused.status_code == 200
    late = {**NEW, "department_id": part["id"]}
    assert code(owner.ws("POST", "/agents", json=late)) == (422, "department_inactive")


def test_department_limits_apply_to_its_ai_employees(owner):
    department = owner.add(
        "/departments", name="Careful", blocked_tools=["email.send"], max_autonomy="assisted"
    )
    agent = owner.add(
        "/agents",
        **NEW,
        department_id=department["id"],
        tools=["email.send", "tasks.read"],
        autonomy="controlled_autonomous",
    )
    assert agent["autonomy"] == "controlled_autonomous"
    assert agent["limits"] == {
        "autonomy": "assisted",
        "tools": ["tasks.read"],
        "autonomy_lowered": True,
        "blocked_tools": ["email.send"],
        "narrower": [],
    }


# Identity


def test_renaming_breaks_nothing(owner):
    agent = owner.add("/agents", **READY, activate=True)
    task = owner.add("/tasks", title="Count", assignee_agent_id=agent["id"])
    channel = owner.ws("GET", "/channels").json()[0]["id"]
    owner.add(f"/channels/{channel}/messages", body="Ask #Nia, not x#nia or #nobody")
    renamed = edit(owner, agent, display_name="Zuri", hashtag="ZURI").json()
    assert (renamed["id"], renamed["hashtag"]) == (agent["id"], "zuri")
    assert renamed["previous_hashtags"] == ["nia"]

    saved = owner.ws("GET", f"/tasks/{task['id']}").json()
    assert (saved["assignee_agent_id"], saved["assignee_name"]) == (agent["id"], "Zuri")
    assert owner.ws("GET", "/tasks", params={"agent_id": agent["id"]}).json()["total"] == 1
    owner.add(f"/channels/{channel}/messages", body="Thanks #zuri. #nia still works")
    mine = owner.ws("GET", f"/agents/{agent['id']}/messages").json()
    assert [len(m["mentions"]) for m in mine["items"]] == [2, 1]
    assert mine["items"][1]["body"].startswith("Ask #Nia")
    assert mine["items"][1]["mentions"] == [
        {"hashtag": "nia", "agent_id": agent["id"], "display_name": "Zuri"}
    ]
    # The old hashtag still finds it, and nobody else can take it.
    assert owner.ws("GET", "/agents", params={"q": "#nia"}).json()["items"][0]["id"] == agent["id"]
    assert code(owner.ws("POST", "/agents", json=NEW)) == (409, "hashtag_taken")
    # History and the audit log keep what was true then.
    versions = owner.ws("GET", f"/agents/{agent['id']}/versions").json()["items"]
    assert versions[0]["changes"]["display_name"] == {"from": "Nia", "to": "Zuri"}
    log = owner.ws("GET", "/audit-log", params={"action": "agent.created"}).json()["items"]
    assert (log[0]["target_label"], log[0]["target_id"]) == ("Nia", agent["id"])
    # Taking its own old hashtag back is fine.
    assert edit(owner, renamed, hashtag="nia").status_code == 200


def test_hashtags_are_only_unique_within_a_company(owner, sign_up):
    other = sign_up()
    other.create_workspace("Other")
    owner.add("/agents", **NEW)
    other.add("/agents", **NEW)


@pytest.mark.parametrize(
    "change",
    [
        {"hashtag": "no spaces"},
        {"tools": ["launch.rocket"]},
        {"model_provider": "anthropic"},
        {"model_provider": "anthropic", "model": "not-a-model"},
        {"model_provider": "anthropic", "model": "claude-opus-5-6", "temperature": 1},
        {"manager_agent_id": str(uuid.uuid4()), "manager_member_id": str(uuid.uuid4())},
    ],
)
def test_invalid_profiles_are_refused(owner, change):
    assert owner.ws("POST", "/agents", json={**NEW, **change}).status_code == 422


def test_sensitive_approvals_cannot_be_removed(owner):
    agent = owner.add("/agents", **NEW, approval_categories=["data_deletion"])
    assert agent["approval_categories"] == [*ALWAYS, "data_deletion"]
    assert edit(owner, agent, approval_categories=[]).json()["approval_categories"] == ALWAYS


# Employment status


def test_activation_needs_a_complete_profile(owner):
    draft = owner.add("/agents", **NEW)
    assert (draft["status"], len(draft["missing"])) == ("draft", 3)
    assert code(status(owner, draft, "active")) == (422, "profile_incomplete")
    task = {"title": "Too early", "assignee_agent_id": draft["id"]}
    assert code(owner.ws("POST", "/tasks", json=task)) == (422, "agent_not_active")
    ready = edit(owner, draft, **READY).json()
    active = status(owner, ready, "active").json()
    assert active["status"] == "active"
    assert owner.ws("POST", "/tasks", json=task).status_code == 201
    assert code(edit(owner, active, job_description="")) == (422, "profile_incomplete")
    assert status(owner, active, "inactive").json()["status"] == "inactive"
    assert code(owner.ws("POST", "/tasks", json=task)) == (422, "agent_not_active")
    # Tasks it already had stay with it.
    assert load(owner, active)["open_task_count"] == 1


def test_a_task_has_one_assignee(owner):
    agent = owner.add("/agents", **READY, activate=True)
    both = {"title": "Two", "assignee_agent_id": agent["id"]}
    both["assignee_member_id"] = owner.member_id()
    assert owner.ws("POST", "/tasks", json=both).status_code == 422


def test_replacing_an_agent_moves_its_open_work_and_its_reports(owner):
    boss = owner.add("/agents", **READY, activate=True)
    leaver = owner.add(
        "/agents", **{**READY, "hashtag": "leaver"}, manager_agent_id=boss["id"], activate=True
    )
    successor = owner.add(
        "/agents", **{**READY, "hashtag": "next"}, manager_agent_id=leaver["id"], activate=True
    )
    colleague = owner.add("/agents", **{**NEW, "hashtag": "mate"}, manager_agent_id=leaver["id"])
    opened = owner.add("/tasks", title="Open", assignee_agent_id=leaver["id"])["id"]
    done = owner.add("/tasks", title="Done", assignee_agent_id=leaver["id"])["id"]
    owner.ws("PUT", f"/tasks/{done}/status", json={"status": "done"})
    assert code(status(owner, leaver, "archived", hand_over_to=colleague["id"])) == (
        422,
        "agent_not_active",
    )
    gone = status(owner, leaver, "archived", hand_over_to=successor["id"])
    assert gone.json()["status"] == "archived"
    assert load(owner, successor)["manager_agent_id"] == boss["id"]
    assert load(owner, colleague)["manager_agent_id"] == successor["id"]
    assert owner.ws("GET", f"/tasks/{opened}").json()["assignee_agent_id"] == successor["id"]
    # Finished work stays with whoever did it.
    assert owner.ws("GET", f"/tasks/{done}").json()["assignee_agent_id"] == leaver["id"]
    listed = owner.ws("GET", "/agents").json()["items"]
    assert leaver["id"] not in {a["id"] for a in listed}
    assert owner.ws("GET", "/agents", params={"status": "archived"}).json()["total"] == 1


def test_archiving_without_a_successor_leaves_tasks_unassigned(owner):
    agent = owner.add("/agents", **READY, activate=True)
    task = owner.add("/tasks", title="Open", assignee_agent_id=agent["id"])["id"]
    status(owner, agent, "archived")
    assert owner.ws("GET", f"/tasks/{task}").json()["assignee_name"] is None
    entry = owner.ws("GET", "/audit-log", params={"action": "agent.status_changed"}).json()
    assert entry["items"][0]["details"]["tasks_unassigned"] == 1


def test_reporting_lines_cannot_loop(owner):
    a = owner.add("/agents", **{**NEW, "hashtag": "aa"})
    b = owner.add("/agents", **{**NEW, "hashtag": "bb"}, manager_agent_id=a["id"])
    c = owner.add("/agents", **{**NEW, "hashtag": "cc"}, manager_agent_id=b["id"])
    assert code(edit(owner, a, manager_agent_id=c["id"])) == (422, "reporting_loop")
    assert code(edit(owner, a, manager_agent_id=a["id"])) == (422, "reporting_loop")
    assert load(owner, a)["reports"] == [{"id": b["id"], "name": "Nia"}]


def test_work_figures_come_from_real_tasks(owner):
    agent = owner.add("/agents", **READY, activate=True)
    path = f"/agents/{agent['id']}/work"
    assert owner.ws("GET", path).json()["open"] == 0
    for title, due in (("Late", "2026-01-01"), ("Early", "2099-01-01"), ("Open", "2026-01-01")):
        task = owner.add("/tasks", title=title, due_on=due, assignee_agent_id=agent["id"])["id"]
        if title != "Open":
            owner.ws("PUT", f"/tasks/{task}/status", json={"status": "done"})
    figures = owner.ws("GET", path).json()
    figures.pop("as_of")
    assert figures == {
        "open": 1,
        "overdue": 1,
        "completed": 2,
        "completed_last_30_days": 2,
        "completed_with_due_date": 2,
        "completed_on_time": 1,
    }


# History


def test_stale_edits_are_refused_and_versions_can_be_restored(owner):
    agent = owner.add("/agents", **READY)
    second = edit(owner, agent, biography="Second", skills=["Maths"]).json()
    assert second["version"] == 2
    assert code(edit(owner, agent, biography="Stale")) == (409, "changed_meanwhile")
    # Saving without a change writes nothing.
    assert edit(owner, second).json()["version"] == 2
    restored = owner.ws("POST", f"/agents/{agent['id']}/versions/1/restore").json()
    assert (restored["biography"], restored["skills"], restored["version"]) == ("", [], 3)
    versions = owner.ws("GET", f"/agents/{agent['id']}/versions").json()["items"]
    assert [v["reason"] for v in versions] == ["version_restored", "edited", "created"]
    missing = owner.ws("POST", f"/agents/{agent['id']}/versions/99/restore")
    assert code(missing) == (404, "version_not_found")


def test_restoring_skips_links_that_no_longer_exist(owner):
    department = owner.add("/departments", name="Brief")
    document = owner.upload().json()["id"]
    agent = owner.add("/agents", **NEW, department_id=department["id"], document_ids=[document])
    edit(owner, agent, department_id=None, document_ids=[])
    owner.ws("DELETE", f"/documents/{document}")
    owner.ws("PUT", f"/departments/{department['id']}", json={**department, "status": "archived"})
    restored = owner.ws("POST", f"/agents/{agent['id']}/versions/1/restore")
    assert restored.status_code == 200
    assert (restored.json()["department_id"], restored.json()["document_ids"]) == (None, [])


def test_history_cannot_be_rewritten(admin_db):
    allowed = admin_db.execute(
        "select has_table_privilege('imboni_api', 'app.agent_versions', 'update')"
        " or has_table_privilege('imboni_api', 'app.agent_versions', 'delete')"
        " or has_table_privilege('imboni_api', 'app.agent_hashtags', 'update')"
        " or has_table_privilege('imboni_api', 'app.agent_hashtags', 'delete')"
        " or has_column_privilege('imboni_api', 'app.agents', 'id', 'update') as allowed"
    ).fetchone()
    assert allowed == {"allowed": False}


# Templates


def test_the_default_team(owner):
    assert owner.ws("POST", "/agents/default-team").json() == {"added": 18}
    assert owner.ws("POST", "/agents/default-team").json() == {"added": 0}
    team = {
        a["hashtag"]: load(owner, a)
        for a in owner.ws("GET", "/agents", params={"page_size": 50}).json()["items"]
    }
    assert set(team) == set(
        "finn hera atlas maya amara orion pulse mercury ada nexus justus nova sage grant apollo"
        " titan cyra chief".split()
    )
    assert team["finn"]["department_name"] == "Finance & Accounting"
    assert team["cyra"]["manager_name"] == "NEXUS"
    assert team["nexus"]["manager_name"] == "CHIEF"
    assert team["chief"]["manager_name"] is None
    for agent in team.values():
        # Texts never use the default name, so renaming leaves nothing behind.
        written = " ".join(
            [agent["biography"], agent["job_description"], agent["system_instructions"]]
        )
        assert agent["display_name"] not in written
        assert (agent["status"], agent["missing"], agent["autonomy"]) == ("draft", [], "assisted")


def test_templates_are_copies(owner):
    templates = owner.ws("GET", "/agent-templates").json()
    finn = next(t for t in templates if t["code"] == "finn")
    agent = owner.add("/agents", **finn["profile"], template_code="finn", activate=True)
    changed = edit(owner, agent, job_title="Money Person", display_name="Fiona").json()
    owner.picture(agent["id"])
    saved = owner.add("/agent-templates", agent_id=agent["id"], name="Our finance")
    assert saved["profile"]["job_title"] == "Money Person"
    assert saved["profile"]["hashtag"] == "finn_2"
    assert code(
        owner.ws("POST", "/agent-templates", json={"agent_id": agent["id"], "name": "our FINANCE"})
    ) == (409, "name_taken")

    restored = owner.ws("POST", f"/agents/{agent['id']}/restore-default").json()
    assert (restored["job_title"], restored["display_name"]) == ("AI Finance Officer", "Fiona")
    assert (restored["id"], restored["status"]) == (changed["id"], "active")
    listed = owner.ws("GET", "/agent-templates").json()
    assert listed[0]["name"] == "Our finance"
    assert listed[0]["profile"]["job_title"] == "Money Person"

    second = owner.add("/agents", **saved["profile"], template_id=saved["id"])
    assert second["portrait_id"] == saved["portrait_id"] is not None
    assert second["template_code"] == "finn"
    assert owner.ws("DELETE", f"/agent-templates/{saved['id']}").status_code == 204
    # The picture stays while someone uses it.
    assert owner.ws("GET", f"/portraits/{second['portrait_id']}").status_code == 200


def test_private_templates_stay_private(owner, sign_up):
    agent = owner.add("/agents", **NEW)
    owner.add("/agent-templates", agent_id=agent["id"], name="Private")
    other = sign_up()
    other.create_workspace("Other")
    assert {t["kind"] for t in other.ws("GET", "/agent-templates").json()} == {"default"}


def test_duplicate_is_an_independent_draft(owner):
    agent = owner.add("/agents", **READY, activate=True)
    copy = owner.ws("POST", f"/agents/{agent['id']}/duplicate").json()
    assert (copy["display_name"], copy["hashtag"], copy["status"]) == (
        "Nia (copy)",
        "nia_copy",
        "draft",
    )
    assert owner.ws("POST", f"/agents/{agent['id']}/duplicate").json()["hashtag"] == "nia_copy_2"
    edit(owner, copy, job_title="Changed")
    assert load(owner, agent)["job_title"] == "Analyst"
    assert code(owner.ws("POST", f"/agents/{copy['id']}/restore-default")) == (409, "no_default")


# Pictures


def opened(response):
    assert response.headers["content-type"] == "image/webp"
    return Image.open(io.BytesIO(response.content))


def test_picture_is_cropped_cleaned_replaced_and_removed(owner):
    agent = owner.add("/agents", **NEW)
    exif = Image.Exif()
    exif[0x010E] = "secret place"
    photo = png(kind="JPEG", exif=exif)
    first = owner.picture(agent["id"], photo, left=0.7, top=0, width=0.3).json()
    response = owner.ws("GET", f"/portraits/{first['portrait_id']}")
    image = opened(response)
    assert image.size == (512, 512)
    red, _, blue = image.convert("RGB").getpixel((256, 256))
    assert blue > 200 > 60 > red
    assert b"secret place" not in response.content

    second = owner.picture(agent["id"]).json()
    assert second["portrait_id"] != first["portrait_id"]
    key = f"{SUPABASE_URL}/storage/v1/object/authenticated/portraits/{owner.workspace}"
    headers = {"apikey": SECRET_KEY, "Authorization": f"Bearer {SECRET_KEY}"}
    assert httpx.get(f"{key}/{second['portrait_id']}", headers=headers).status_code == 200
    assert httpx.get(f"{key}/{first['portrait_id']}", headers=headers).status_code >= 400
    assert owner.ws("GET", f"/portraits/{first['portrait_id']}").status_code == 404
    removed = owner.ws("DELETE", f"/agents/{agent['id']}/portrait").json()
    assert removed["portrait_id"] is None
    assert httpx.get(f"{key}/{second['portrait_id']}", headers=headers).status_code >= 400


def test_a_sideways_photo_is_turned_upright(owner):
    agent = owner.add("/agents", **NEW)
    exif = Image.Exif()
    exif[0x0112] = 6  # turn a quarter clockwise, so red ends up on top
    owner_photo = png(kind="JPEG", exif=exif)
    saved = owner.picture(agent["id"], owner_photo).json()
    image = opened(owner.ws("GET", f"/portraits/{saved['portrait_id']}")).convert("RGB")
    assert image.getpixel((256, 100))[0] > 200
    assert image.getpixel((256, 412))[2] > 200


@pytest.mark.parametrize("content", [b"", b"<svg/>", b"GIF89a", png()[:60]])
def test_files_that_are_not_pictures_are_refused(owner, content):
    agent = owner.add("/agents", **NEW)
    assert code(owner.picture(agent["id"], content)) == (422, "invalid_image")
    assert load(owner, agent)["portrait_id"] is None


def test_pictures_that_are_too_big_are_refused(owner):
    agent = owner.add("/agents", **NEW)
    assert code(owner.picture(agent["id"], b"x" * (5 * 1024 * 1024 + 1))) == (413, "file_too_large")
    assert code(owner.picture(agent["id"], png(9000, 9000))) == (422, "image_too_large")
    assert code(owner.picture(agent["id"], left=2, top=0, width=1)) == (422, "invalid_crop")


# Permissions


def test_only_people_who_manage_ai_employees_can_change_them(owner, join):
    agent = owner.add("/agents", **READY, activate=True)
    department = owner.ws("GET", "/departments").json()[0]
    reader = join(owner, "employee")
    assert load(reader, agent)["id"] == agent["id"]
    attempts = [
        edit(reader, agent, job_title="Mine"),
        status(reader, agent, "inactive"),
        reader.ws("POST", "/agents", json=NEW),
        reader.ws("POST", "/agents/default-team"),
        reader.ws("POST", f"/agents/{agent['id']}/duplicate"),
        reader.ws("POST", f"/agents/{agent['id']}/versions/1/restore"),
        reader.ws("POST", "/agent-templates", json={"agent_id": agent["id"], "name": "Mine"}),
        reader.picture(agent["id"]),
        reader.ws("POST", "/agent-studio/draft", json={"job_title": "Analyst"}),
        reader.ws("POST", "/departments/defaults"),
        reader.ws(
            "PUT",
            f"/departments/{department['id']}",
            json={**department, "updated_at": "2026-01-01T00:00:00Z"},
        ),
    ]
    assert {code(a) for a in attempts} == {(403, "not_allowed")}


def test_file_names_need_the_documents_permission(owner, join):
    document = owner.upload("salaries.csv").json()["id"]
    agent = owner.add("/agents", **NEW, document_ids=[document])
    owner.add("/roles", name="Agent admin", permissions=["agents.read", "agents.manage"])
    admin = join(owner, "Agent admin")
    seen = load(admin, agent)
    assert [d["name"] for d in seen["documents"]] == ["Restricted document"]
    # Editing something else leaves the link alone; adding one is refused.
    kept = edit(admin, seen, biography="New")
    assert kept.json()["document_ids"] == [document]
    linked = {**NEW, "hashtag": "other", "document_ids": [document]}
    assert code(admin.ws("POST", "/agents", json=linked)) == (403, "not_allowed")
