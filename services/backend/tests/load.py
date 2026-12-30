"""How Imboni behaves with many users and much work at once. Takes about a minute and a half.

Usage: uv run --env-file .env.test python -m tests.load [people] [companies]

Starts real processes (one company API, two engines) against the local database. AI answers come
from the stand-in, which waits 0.2 seconds for each, so the numbers say how much Imboni itself
adds and carries, not how fast a real AI service is. Each company first gets a long history.
"""

import asyncio
import io
import os
import random
import subprocess
import sys
import time
import zipfile
from collections import defaultdict
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
import psycopg

from tests.conftest import (
    ADMIN_DB_URL,
    ENCRYPTION_KEY,
    PASSWORD,
    PUBLISHABLE_KEY,
    SECRET_KEY,
    SUPABASE_URL,
    role_url,
)
from tests.test_workflow_rules import line, node
from tests.test_workforce import READY

API, STAND_IN = 8090, 8290
TASKS, MESSAGES, SECONDS = 5_000, 5_000, 20
times: dict[str, list[float]] = defaultdict(list)
failures: dict[str, int] = defaultdict(int)

# What the pages of the app ask for, and how often compared with each other.
PAGES = [
    ("/dashboard", 6),
    ("/notifications", 8),
    ("/tasks?page_size=50", 5),
    ("/tasks?q=offer&page_size=50", 2),
    ("/tasks?view=mine", 3),
    ("/agents", 3),
    ("/departments", 3),
    ("/channels", 3),
    ("messages", 6),
    ("/documents", 2),
    ("/approvals", 2),
    ("/executions", 2),
    ("/workflow-overview", 1),
    ("/workflow-runs", 1),
    ("/usage", 1),
    ("/ai/usage", 1),
    ("/audit-log", 1),
]
REPORTS = ["/performance", "/performance/records?measure=tasks_completed", "/audit-log/check"]


class Person:
    def __init__(self, http: httpx.AsyncClient, token: str, company: str = "") -> None:
        self.http, self.company = http, company
        self.head = {"Authorization": f"Bearer {token}"}

    async def ask(self, method: str, path: str, name: str = "", **more: Any) -> httpx.Response:
        began = time.perf_counter()
        address = f"/v1/workspaces/{self.company}{path}" if self.company else path
        try:
            answer = await self.http.request(method, address, headers=self.head, **more)
        except httpx.HTTPError as exc:
            failures[f"{name or path}: {type(exc).__name__}"] += 1
            raise
        times[name or f"{method} {path.split('?')[0]}"].append(time.perf_counter() - began)
        if not answer.is_success:
            failures[f"{name or path}: {answer.status_code} {answer.text[:120]}"] += 1
        return answer

    async def make(self, path: str, **body: Any) -> Any:
        answer = await self.ask("POST", path, f"POST {path.split('/')[1]}", json=body)
        answer.raise_for_status()
        return answer.json()


def environment() -> dict[str, str]:
    stand_in = f"http://127.0.0.1:{STAND_IN}"
    return os.environ | {
        "DATABASE_URL": role_url("imboni_api"),
        "WORKER_DATABASE_URL": role_url("imboni_worker"),
        "WEB_ORIGIN": "http://127.0.0.1:3000",
        "IMBONI_ENCRYPTION_KEY": ENCRYPTION_KEY,
        "IMBONI_AI_TEST_SERVER": stand_in,
        "IMBONI_ANTHROPIC_API_KEY": "simulated",
        "RATE_LIMIT_ADDRESS": "10000000",
        "RATE_LIMIT_SIGN_IN": "10000000",
    }


def launch(command: list[str]) -> subprocess.Popen[bytes]:
    quiet = subprocess.DEVNULL
    full = [sys.executable, "-m", *command]
    return subprocess.Popen(full, env=environment(), stdout=quiet, stderr=quiet)


async def sign_up(number: int) -> tuple[str, str]:
    email = f"load-{time.time_ns()}-{number}@example.com"
    async with httpx.AsyncClient(base_url=f"{SUPABASE_URL}/auth/v1/", timeout=60) as http:
        made = await http.post(
            "admin/users",
            headers={"apikey": SECRET_KEY, "Authorization": f"Bearer {SECRET_KEY}"},
            json={"email": email, "password": PASSWORD, "email_confirm": True},
        )
        made.raise_for_status()
        token = await http.post(
            "token?grant_type=password",
            headers={"apikey": PUBLISHABLE_KEY},
            json={"email": email, "password": PASSWORD},
        )
        token.raise_for_status()
    return email, token.json()["access_token"]


def give_history(db: psycopg.Connection[Any], company: str) -> None:
    """Years of work, straight into the database. Triggers are off, so nothing starts from it."""
    with db.transaction():
        db.execute("set local session_replication_role = replica")
        db.execute(
            "insert into app.tasks (tenant_id, title, status, created_by, assignee_member_id,"
            " created_at, completed_at, due_on, started_at)"
            " select %(c)s, (array['Offer', 'Invoice', 'Report', 'Call'])[1 + n %% 4] || ' ' || n,"
            " case when n %% 10 = 0 then 'open' else 'done' end, m.user_id, m.id, at,"
            " case when n %% 10 > 0 then at + interval '1 day' end, (at + interval '2 days')::date,"
            " at from generate_series(1, %(n)s) n, lateral (select now() - n * interval '2 hours'"
            " as at) t, (select id, user_id from app.memberships where tenant_id = %(c)s"
            " order by id limit 1) m",
            {"c": company, "n": TASKS},
        )
        db.execute(
            "insert into app.messages (tenant_id, channel_id, author_user_id, author_label, body,"
            " created_at) select %(c)s, c.id, m.user_id, 'Someone', 'Message ' || n,"
            " now() - (%(n)s - n) * interval '1 hour' from generate_series(1, %(n)s) n,"
            " (select id from app.channels where tenant_id = %(c)s limit 1) c,"
            " (select user_id from app.memberships where tenant_id = %(c)s order by id limit 1) m",
            {"c": company, "n": MESSAGES},
        )


def text_file(number: int) -> tuple[str, bytes]:
    words = " ".join(random.choices("offer price travel policy contract supplier".split(), k=4000))
    if number % 2:
        return f"file-{number}.txt", words.encode()
    out = io.BytesIO()
    kind = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body = "".join(
        f"<w:p><w:r><w:t>{words[i : i + 400]}</w:t></w:r></w:p>" for i in range(0, 20000, 400)
    )
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "word/document.xml",
            f'<w:document xmlns:w="{kind}"><w:body>{body}</w:body></w:document>',
        )
    return f"file-{number}.docx", out.getvalue()


async def browse(people: list[Person], channels: dict[str, str], until: float, pause: float) -> int:
    choices = [page for page, weight in PAGES for _ in range(weight)]
    count = 0

    async def one(person: Person) -> None:
        nonlocal count
        while time.perf_counter() < until:
            page = random.choice(choices)
            if page == "messages":
                await person.ask(
                    "GET", f"/channels/{channels[person.company]}/messages", "GET messages"
                )
                if random.random() < 0.2:
                    path = f"/channels/{channels[person.company]}/messages"
                    await person.ask("POST", path, "POST message", json={"body": "Hello"})
            else:
                await person.ask("GET", page)
            count += 1
            await asyncio.sleep(random.uniform(0, 2 * pause))

    await asyncio.gather(*(one(p) for p in people))
    return count


def show(title: str, seconds: float, extra: str = "") -> None:
    every = sorted(t for found in times.values() for t in found)
    print(
        f"\n{title}: {len(every)} requests in {seconds:.0f} s, {len(every) / seconds:.0f} a second. {extra}"
    )
    print(f"{'':44}{'times':>7}{'half':>8}{'95%':>8}{'slowest':>9}  (ms)")
    rows = sorted(times.items(), key=lambda item: -sorted(item[1])[int(len(item[1]) * 0.95)])
    for name, found in [("All", every), *rows[:12]]:
        found = sorted(found)
        half, most = found[len(found) // 2], found[int(len(found) * 0.95)]
        print(
            f"{name[:43]:44}{len(found):>7}{half * 1000:>8.0f}{most * 1000:>8.0f}{found[-1] * 1000:>9.0f}"
        )
    for name, n in failures.items():
        print(f"  FAILED {n}x {name}")
    times.clear()
    failures.clear()


async def wait_for(done: Callable[[], Awaitable[bool]], limit: float = 60) -> float | None:
    began = time.perf_counter()
    while time.perf_counter() - began < limit:
        if await done():
            return time.perf_counter() - began
        await asyncio.sleep(0.5)
    return None


async def main() -> None:
    people_wanted = int(sys.argv[1]) if len(sys.argv) > 1 else 60
    company_count = int(sys.argv[2]) if len(sys.argv) > 2 else 6
    api = [
        "uvicorn",
        "--factory",
        "imboni.main:create_app",
        "--port",
        str(API),
        "--log-level",
        "error",
    ]
    processes = [
        launch(["tests.stand_in", str(STAND_IN)]),
        launch([*api]),
    ]
    db = psycopg.connect(ADMIN_DB_URL, autocommit=True)
    limits = httpx.Limits(max_connections=300)
    http = httpx.AsyncClient(base_url=f"http://127.0.0.1:{API}", timeout=30, limits=limits)

    def scalar(query: str, *values: Any) -> Any:
        row = db.execute(query, values).fetchone()
        return row[0] if row else None

    try:
        for _ in range(60):
            with_answer = None
            try:
                with_answer = await http.get("/ready")
            except httpx.HTTPError:
                await asyncio.sleep(0.5)
            if with_answer is not None and with_answer.is_success:
                break

        db.execute(
            "insert into app.plans (code, name, max_users, max_agents, max_storage_mb, trial_days,"
            " max_ai_runs_per_day, monthly_ai_credit_usd, max_workflows, max_workflow_runs_per_day,"
            " max_files_per_month, max_api_requests_per_day)"
            " values ('loadtest', 'Load test', 1000, 100, 10000, 0, 100000, 100000, 1000, 100000,"
            " 100000, 10000000) on conflict (code) do nothing"
        )
        signed = await asyncio.gather(*(sign_up(n) for n in range(people_wanted)))
        people = [Person(http, token) for _, token in signed]
        owners, channels, agents, flows = people[:company_count], {}, {}, {}
        for number, person in enumerate(owners):
            body = {"name": f"Load {number}", "country": "FI", "currency": "EUR"}
            made = await person.ask(
                "POST", "/v1/workspaces", json=body | {"timezone": "Europe/Helsinki"}
            )
            company = person.company = made.json()["workspace_id"]
            db.execute(
                "update app.subscriptions set plan_code = 'loadtest' where tenant_id = %s",
                (company,),
            )
            give_history(db, company)
            channels[company] = str(
                scalar("select id from app.channels where tenant_id = %s", company)
            )
            tools = {
                "tools": ["documents.search", "reports.draft"],
                "autonomy": "approved_autonomous",
            }
            agent = await person.make(
                "/agents",
                **{**READY, **tools, "display_name": "Nia", "hashtag": "nia"},
                activate=True,
            )
            agents[company] = agent["id"]
            flow = await person.make("/workflows", name="Load")
            nodes = [node("start"), node("task", title="Look at this"), node("end")]
            graph = {
                "nodes": nodes,
                "edges": [line(a["id"], b["id"]) for a, b in zip(nodes, nodes[1:], strict=False)],
            }
            saved = await person.ask(
                "PUT",
                f"/workflows/{flow['id']}",
                "PUT workflow",
                json={"name": "Load", "graph": graph, "revision": 1},
            )
            if saved.is_success and not saved.json()["problems"]:
                version = await person.make(f"/workflows/{flow['id']}/versions", revision=2)
                await person.make(
                    f"/workflows/{flow['id']}/activate", version_id=version["versions"][0]["id"]
                )
                flows[company] = flow["id"]
            else:
                print("workflow not used:", saved.text[:300])
        for number, person in enumerate(people[company_count:]):
            boss = owners[number % company_count]
            roles = (await boss.ask("GET", "/roles")).json()
            role = next(r["id"] for r in roles if r["name"] == "Company Administrator")
            invited = await boss.make(
                "/invitations", email=signed[company_count + number][0], role_id=role
            )
            token = invited["accept_url"].split("token=")[1]
            await person.ask("POST", "/v1/invitations/accept", json={"token": token})
            person.company = boss.company
        db.execute("analyze app.tasks, app.messages")
        failures.clear()
        times.clear()
        db.execute("select extensions.pg_stat_statements_reset()")
        print(
            f"{people_wanted} people in {company_count} companies, each with {TASKS} tasks and {MESSAGES} messages."
        )

        await browse(people, channels, time.perf_counter() + SECONDS, 1)
        show("1. People using the app, a page or so a second each", SECONDS)

        began = time.perf_counter()
        await browse(people, channels, began + 10, 0)
        show(
            "2. The same without a pause: the most that one API process does",
            time.perf_counter() - began,
        )

        began = time.perf_counter()
        await asyncio.gather(*(p.ask("GET", path) for p in people[:20] for path in REPORTS))
        await asyncio.gather(
            *(
                p.make("/reports", period_start="2026-10-01", period_end="2026-12-30")
                for p in people[:20]
            ),
            return_exceptions=True,
        )
        show("3. Reports, 20 people at once", time.perf_counter() - began)

        engine = ["imboni.engine"]
        processes += [launch(engine) for _ in range(2)]
        runs, files, starts = company_count * 8, company_count * 8, company_count * 10
        mine = [p.company for p in owners]
        began = time.perf_counter()

        async def work(person: Person) -> None:
            for number in range(8):
                task = await person.make(
                    "/tasks", title=f"Load {number}", assignee_agent_id=agents[person.company]
                )
                await person.ask(
                    "POST", f"/tasks/{task['id']}/executions", "POST execution", json={}
                )
                name, content = text_file(number)
                await person.ask("POST", "/documents", files={"file": (name, content)})
            for _ in range(10):
                if person.company in flows:
                    await person.ask(
                        "POST",
                        f"/workflows/{flows[person.company]}/runs",
                        "POST workflow run",
                        json={"input": {}},
                    )

        async def finished(query: str) -> float | None:
            async def none_left() -> bool:
                return scalar(query, mine) == 0

            return await wait_for(none_left)

        busy = asyncio.create_task(browse(people, channels, time.perf_counter() + 20, 1))
        await asyncio.gather(*(work(p) for p in owners))
        asked = time.perf_counter() - began
        waits = await asyncio.gather(
            finished(
                "select count(*) from app.executions where finished_at is null and tenant_id = any(%s)"
            ),
            finished(
                "select count(*) from app.documents where text_status = 'pending' and tenant_id = any(%s)"
            ),
            finished(
                "select count(*) from app.workflow_runs r where tenant_id = any(%s) and finished_at is null"
                " and not exists (select from app.workflow_steps s where s.run_id = r.id and s.task_id is not null)"
            ),
        )
        await busy
        show("4. People using the app while the engines are busy", time.perf_counter() - began)
        for what, count, wait in zip(
            ("AI runs", "files read", "workflow runs to their task"),
            (runs, files, starts),
            waits,
            strict=True,
        ):
            print(
                f"  {count} {what}: "
                + (
                    f"all within {asked + wait:.0f} s"
                    if wait is not None
                    else "NOT finished in 60 s"
                )
            )
        ends = db.execute(
            "select status, count(*) from app.executions where tenant_id = any(%s) group by 1",
            (mine,),
        ).fetchall()
        texts = db.execute(
            "select text_status, count(*) from app.documents where tenant_id = any(%s) group by 1",
            (mine,),
        ).fetchall()
        print("  AI runs ended as", dict(ends), "| files", dict(texts))
        print(
            "  seals out of order:",
            scalar(
                "select count(*) from app.audit_log l where tenant_id = any(%s)"
                " and not exists (select from app.audit_seals s where s.entry_id = l.id)",
                mine,
            ),
        )

        print("\nWhat the database spent most time on (total ms, times, average ms):")
        for total, calls, mean, query in db.execute(
            "select total_exec_time, calls, mean_exec_time, query from extensions.pg_stat_statements s"
            " join pg_roles r on r.oid = s.userid where r.rolname like 'imboni%' order by 1 desc limit 14"
        ).fetchall():
            print(f"{total:>9.0f}{calls:>8}{mean:>8.1f}  {' '.join(query.split())[:170]}")
    finally:
        for process in processes:
            process.terminate()
        for process in processes:
            process.wait(20)
        await http.aclose()


if __name__ == "__main__":
    asyncio.run(main())
