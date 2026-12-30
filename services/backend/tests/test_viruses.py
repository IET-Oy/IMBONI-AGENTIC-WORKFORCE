"""Virus scanning. Most tests use tests/clamd.py; the last ones need the real ClamAV and run when
TEST_CLAMAV holds its address, as in CI."""

import asyncio
import io
import os
import zipfile
from datetime import UTC, datetime, timedelta

import psycopg
import pytest

from imboni.adapters.scanner import Scanner
from imboni.core.errors import AppError
from tests.clamd import EICAR, FakeClamd
from tests.conftest import make_engine, role_url
from tests.test_workspace import code

pytestmark = pytest.mark.xdist_group("engine")
NOWHERE = "127.0.0.1:9"


@pytest.fixture
def clamd():
    server = FakeClamd()
    server.start()
    yield server
    server.shutdown()


@pytest.fixture
def scanner(client, clamd):
    client.app.state.scanner = Scanner(clamd.address)
    yield clamd
    client.app.state.scanner = None


def check(address, content):
    return asyncio.run(Scanner(address).find_virus(content))


def stored(admin_db, account):
    return admin_db.execute(
        "select count(*) as n from storage.objects where bucket_id = 'documents' and name like %s",
        (f"{account.workspace}/%",),
    ).fetchone()["n"]


def audit(account, action):
    items = account.ws("GET", "/audit-log", params={"page_size": 100}).json()["items"]
    return [i for i in items if i["action"] == action]


def look_at_files(admin_db, clamd, *mine):
    """The engine looks at these files only: other tests leave files behind as well."""
    admin_db.execute(
        "update app.document_versions set virus_try_at = case when document_id = any(%s::uuid[])"
        " then now() else 'infinity' end where virus_check = 'unchecked'",
        ([m["id"] for m in mine],),
    )

    async def work():
        engine = make_engine("http://127.0.0.1:9", scanner=clamd)
        async with engine.open():
            while await engine.check_file_once():
                pass
            await engine.watch_scanner()

    asyncio.run(work())


def test_a_clean_file_is_marked_as_checked(owner, scanner):
    made = owner.upload("plan.txt", b"plan" * 200_000)
    assert made.status_code == 201, made.text
    assert scanner.seen == [b"plan" * 200_000]
    document = owner.ws("GET", f"/documents/{made.json()['id']}").json()
    assert document["virus_check"] == document["versions"][0]["virus_check"] == "clean"
    assert document["versions"][0]["virus_checked_at"]


def test_a_harmful_file_is_refused_and_never_stored(owner, scanner, admin_db):
    refused = owner.upload("invoice.pdf", b"%PDF " + EICAR)
    assert code(refused) == (422, "harmful_file")
    assert owner.ws("GET", "/documents").json()["total"] == 0 and stored(admin_db, owner) == 0
    (entry,) = audit(owner, "document.virus_refused")
    assert entry["target_label"] == "invoice.pdf"
    assert entry["details"] == {"virus": "Eicar-Test-Signature"}

    kept = owner.upload("good.txt", b"good").json()
    path = f"/documents/{kept['id']}"
    version = owner.ws("POST", f"{path}/versions", files={"file": ("good.txt", EICAR)})
    assert code(version)[1] == "harmful_file"
    now = owner.ws("GET", path).json()
    assert now["version"] == 1 and len(now["versions"]) == 1 and stored(admin_db, owner) == 1


def test_other_ways_to_upload_are_checked_too(owner, scanner, admin_db):
    for origin in ("task", "conversation"):
        assert code(owner.upload("x.txt", EICAR, origin=origin))[1] == "harmful_file"
    assert stored(admin_db, owner) == 0


def test_someone_without_the_right_reaches_neither_scanner_nor_document(
    owner, join, sign_up, scanner
):
    kept = owner.upload("good.txt", b"good").json()
    scanner.seen.clear()
    reader = join(owner, "read_only")
    assert reader.upload("x.txt", EICAR).status_code == 403
    stranger = sign_up("Sam Stranger")
    stranger.create_workspace("Other")
    answer = stranger.ws(
        "POST", f"/documents/{kept['id']}/versions", files={"file": ("x.txt", EICAR)}
    )
    assert answer.status_code == 404 and scanner.seen == []
    assert audit(stranger, "document.virus_refused") == []


@pytest.mark.parametrize("says", ["INSTREAM size limit exceeded. ERROR", "", "stream: OK, maybe"])
def test_an_unclear_answer_is_never_taken_for_clean(owner, scanner, admin_db, says):
    scanner.says = says or "\0"
    refused = owner.upload()
    assert code(refused) == (503, "virus_check_unavailable")
    assert stored(admin_db, owner) == 0


def test_nothing_is_stored_while_the_scanner_is_away(client, owner, scanner, admin_db):
    client.app.state.scanner = Scanner(NOWHERE)
    assert code(owner.upload())[1] == "virus_check_unavailable"
    assert stored(admin_db, owner) == 0


def test_without_a_scanner_a_file_says_that_nobody_checked_it(owner):
    assert owner.upload().json()["virus_check"] == "unchecked"


def test_files_from_before_are_checked_later(client, owner, join, clamd, admin_db, engine):
    good = owner.upload("good.txt", b"good").json()
    bad = owner.upload("bad.txt", b"Secret recipe " + EICAR).json()
    path = f"/documents/{bad['id']}"
    engine()  # Reads both, as it did before there was a scanner.
    assert owner.ws("GET", f"{path}/text").json()
    employee = join(owner, "employee")

    # Not checked yet, but nobody gets it any more once there is a scanner.
    client.app.state.scanner = Scanner(clamd.address)
    try:
        assert code(owner.ws("GET", f"{path}/content"))[1] == "harmful_file"
        assert owner.ws("GET", f"/documents/{good['id']}/content").content == b"good"
    finally:
        client.app.state.scanner = None

    look_at_files(admin_db, clamd.address, good, bad)
    assert owner.ws("GET", f"/documents/{good['id']}").json()["virus_check"] == "clean"
    seen = owner.ws("GET", path).json()
    assert seen["virus_check"] == "harmful" and seen["text_status"] == "failed"
    assert seen["versions"][0]["virus_name"] == "Eicar-Test-Signature"
    assert owner.ws("GET", f"{path}/text").json() == []
    for way in ("/content", "/versions/1/content"):
        assert owner.ws("GET", path + way).status_code == 403
    assert code(owner.ws("POST", f"{path}/read-again"))[1] == "harmful_file"
    assert len(audit(owner, "document.virus_found")) == 1
    told = owner.ws("GET", "/notifications").json()["items"]
    assert [n["kind"] for n in told] == ["harmful_file"] and "bad.txt" in told[0]["title"]
    assert employee.ws("GET", "/notifications").json()["items"] == []

    # A good version makes the document usable again, and the harmful one can't come back.
    better = owner.ws("POST", f"{path}/versions", files={"file": ("bad.txt", b"clean now")})
    assert better.status_code == 201
    assert code(owner.ws("POST", f"{path}/versions/1/restore"))[1] == "harmful_file"
    assert owner.ws("GET", f"{path}/content").content == b"clean now"


def test_the_engine_tries_again_when_the_scanner_is_away(owner, clamd, admin_db):
    made = owner.upload("later.txt", b"later").json()
    look_at_files(admin_db, NOWHERE, made)
    state = "select virus_check, virus_try_at > now() as later from app.document_versions where document_id = %s"
    assert admin_db.execute(state, (made["id"],)).fetchone() == {
        "virus_check": "unchecked",
        "later": True,
    }
    look_at_files(admin_db, clamd.address, made)
    assert admin_db.execute(state, (made["id"],)).fetchone()["virus_check"] == "clean"


@pytest.mark.parametrize("role", ["imboni_api", "imboni_platform"])
def test_only_the_engine_can_change_what_was_found(role):
    with (
        psycopg.connect(role_url(role)) as conn,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        conn.execute("select app.engine_virus_checked(gen_random_uuid(), 1, null)")
    with (
        psycopg.connect(role_url(role)) as conn,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        conn.execute("update app.document_versions set virus_check = 'clean'")


def test_the_health_page_says_how_the_scanner_is(staff, clamd, admin_db):
    def state():
        services = staff.call("GET", "/v1/reports/health")
        assert services.status_code == 200, services.text
        found = {s["name"]: s for s in services.json()}
        # A scanner in trouble doesn't make the engine look broken.
        assert "virus" not in found["engine"]["detail"]
        return found["virus_scanner"]

    admin_db.execute("delete from app.worker_jobs where name = 'engine_virus_scanner'")
    assert state()["state"] == "unknown" and "Not set up" in state()["detail"]
    clamd.version = datetime.now(UTC).strftime("ClamAV 1.5.5/28210/%a %b %d %H:%M:%S %Y")
    look_at_files(admin_db, clamd.address)
    assert state()["state"] == "ok"
    old = datetime.now(UTC) - timedelta(days=9, hours=1)
    clamd.version = old.strftime("ClamAV 1.5.5/28210/%a %b %d %H:%M:%S %Y")
    look_at_files(admin_db, clamd.address)
    assert state()["state"] == "late" and "9 days old" in state()["detail"]
    look_at_files(admin_db, NOWHERE)
    assert state()["state"] == "down"
    admin_db.execute("delete from app.worker_jobs where name = 'engine_virus_scanner'")


# The real one --------------------------------------------------------------------------------

REAL = os.environ.get("TEST_CLAMAV", "")
real = pytest.mark.skipif(not REAL, reason="needs a running ClamAV")


@real
def test_the_real_clamav_finds_the_test_virus_even_in_a_zip():
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as box:
        box.writestr("folder/readme.txt", EICAR)
    assert "Eicar" in str(check(REAL, EICAR))
    assert "Eicar" in str(check(REAL, packed.getvalue()))
    assert check(REAL, b"An ordinary letter") is None


@real
def test_the_real_clamav_takes_the_largest_file_and_tells_the_age_of_its_list():
    assert check(REAL, os.urandom(20 * 1024 * 1024)) is None
    assert asyncio.run(Scanner(REAL).list_age_days()) >= 0


@real
def test_a_refusal_with_the_real_clamav(client, owner, admin_db):
    client.app.state.scanner = Scanner(REAL)
    try:
        assert owner.upload("letter.txt", b"Dear Amina").json()["virus_check"] == "clean"
        assert code(owner.upload("bad.txt", EICAR))[1] == "harmful_file"
    finally:
        client.app.state.scanner = None
    assert stored(admin_db, owner) == 1


def test_an_address_that_makes_no_sense_stops_the_start():
    with pytest.raises(ValueError, match="host:3310"):
        Scanner("clamav")
    assert AppError(503, "x", "y").status == 503
