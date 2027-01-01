"""A stand-in for every AI provider, for tests only. No AI is involved: a script decides.

It speaks each provider's own format, so the real adapters and SDKs are used. It proves what
we send and how we handle answers. It does not prove that the real services accept it.

Run by itself for browser tests: python -m tests.stand_in <port>
"""

import base64
import io
import json
import re
import secrets
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import count
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
from PIL import Image, ImageDraw

from tests.clamd import FakeClamd
from tests.outside import Outsiders

_ids = count(1)
# Words that mean the same, for a search by meaning that no AI is needed for.
_MEANINGS = (
    ("holiday", "holidays", "vacation", "leave", "lomaa"),
    ("salary", "wage", "wages", "pay", "payroll"),
    ("car", "vehicle", "vehicles", "truck"),
)


def vector(text: str, size: int) -> list[float]:
    """Texts about the same thing get nearly the same direction."""
    found = [0.001] * size
    for word in re.findall(r"\w+", text.lower()):
        for place, same in enumerate(_MEANINGS):
            if word in same:
                found[place] += 1
    return found


@dataclass
class Asked:
    """A request to a provider, in one shape."""

    provider: str
    model: str
    system: str
    prompt: str
    tools: list[str]
    schema: dict[str, Any] | None
    # Every tool result so far: (tool, content).
    results: list[tuple[str, str]]
    body: dict[str, Any]
    headers: Any

    @property
    def planning(self) -> bool:
        return self.schema is not None and "steps" in self.schema["properties"]


@dataclass
class Say:
    text: str = ""
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    status: int = 200
    stop: str = ""  # refusal or max_tokens


def result(summary: str = "Done.", refs: list[str] | None = None, **more: Any) -> Say:
    body = {"outcome": "completed", "summary": summary, "answer": "", "open_questions": []}
    return Say(calls=[("submit_result", body | {"source_refs": refs or []} | more)])


def plan(*tools: str) -> Say:
    steps = [{"what": f"Use {t}", "tool": t} for t in tools] or [{"what": "Think", "tool": None}]
    return Say(json.dumps({"steps": steps, "missing": []}))


def refs(asked: Asked) -> list[str]:
    return [r for _, text in asked.results for r in re.findall(r'"ref": "([^"]+)"', text)]


def item(key: str, agent_id: str, after: tuple[str, ...] = (), **more: Any) -> dict[str, Any]:
    """One piece of work in a Chief's plan."""
    base = {"key": key, "agent_id": agent_id, "title": f"Simulated part: {key}"}
    base |= {"instruction": f"Do the {key} part", "context": f"Only for {key}"}
    base |= {"deliverable": f"A {key} note", "due_on": None, "priority": "normal"}
    return base | {"depends_on": list(after), "document_ids": []} | more


def team(asked: Asked) -> dict[str, str]:
    """The Chief's colleagues, as it was told: name -> id."""
    listed = asked.prompt.split("Colleagues you can pass work to:\n")
    found = re.findall(r"- (.+?), .*?\(id ([0-9a-f-]{36})\)", listed[1]) if len(listed) > 1 else []
    return dict(found)


def documents(asked: Asked) -> list[str]:
    listed = asked.prompt.split("Attached documents:\n")
    block = listed[1].split("\n\n")[0] if len(listed) > 1 else ""
    return re.findall(r"\(id ([0-9a-f-]{36})\)", block)


def playbook_items(asked: Asked) -> list[dict[str, Any]]:
    """The company's usual steps, turned into a plan. Every part gets the attached documents."""
    known = team(asked)
    steps = asked.prompt.split("The company's usual steps for:")[1].split("\n\n")[0]
    found = []
    for key, name, rest in re.findall(r"- (\w+): (.+?)\. (.*)", steps):
        after = re.search(r"After: ([\w, ]+)\.", rest)
        before = tuple(after[1].split(", ")) if after else ()
        found.append(
            item(key, known[name], before, instruction=rest, document_ids=documents(asked))
        )
    return found


def report(asked: Asked, **more: Any) -> dict[str, Any]:
    keys = re.findall(r"^\[([a-z0-9_-]+)\] ", asked.prompt, re.M)
    findings = [{"item_key": k, "finding": f"Simulated finding: {k}"} for k in keys]
    body = {"headline": "Simulated report", "summary": "No AI wrote this.", "findings": findings}
    return body | {"decisions": ["Simulated decision"], "next_steps": ["Simulated step"]} | more


def chief(asked: Asked) -> Say:
    """The Chief of Staff in browser tests. A question gets an answer, anything else a plan."""
    if asked.results:
        return result("Simulated answer from the Chief of Staff.")
    if "All work has ended." in asked.prompt:
        return Say(calls=[("chief_report", report(asked))])
    words = asked.prompt.split("Your conversation, oldest first:\n")[1].split("\n\n")
    person = words[0].split(": ")[0]
    latest = [said for said in words if said.startswith(f"{person}: ")][-1]
    known = list(team(asked).values())
    if "The company's usual steps for:" in asked.prompt:
        items = playbook_items(asked)
    elif known and not latest.endswith("?"):
        items = [item("research", known[0]), item("costs", known[-1])]
        items.append(item("advice", known[0], ("research", "costs")))
    else:
        return result("Simulated answer from the Chief of Staff.")
    return Say(calls=[("chief_plan", {"summary": "A simulated plan.", "items": items})])


def daily(asked: Asked, **more: Any) -> dict[str, Any]:
    """A daily report from the facts it was given. Every line cites what it is about."""
    facts = re.findall(r"^\[([A-Z]\d+)\] \((\w+)(?:, ([\w ]+))?\) (.*)$", asked.prompt, re.M)

    def lines(letters: str, words: str, flag: str | None = None) -> list[dict[str, Any]]:
        return [
            {"text": f"{words}: {label.split('. ')[0][:200]}", "label": status, "refs": [ref]}
            for ref, status, flagged, label in facts
            if ref[0] in letters and (flag is None or flagged == flag)
        ][:5]

    trouble = [
        {**line, "severity": "high"}
        for flag in ("overdue", "failed", "off target", "serious")
        for line in lines("OPEWKF", "Simulated problem", flag)
    ]
    waiting = lines("A", "Simulated decision")
    body = {
        "headline": "Simulated report",
        "summary": "Written by a script for tests. No AI wrote this.",
        "activities": lines("CDR", "Simulated activity"),
        "achievements": lines("C", "Simulated achievement"),
        "opportunities": [],
        "performance": lines("K", "Simulated view"),
        "problems": trouble[:10],
        "risks": [],
        "missing_information": lines("M", "Simulated gap"),
        "security": [],
        "decisions": waiting,
        "priorities": lines("PO", "Simulated priority"),
        "recommendations": [
            {"text": "Simulated recommendation", "why": "Simulated reason", "refs": []}
        ],
    }
    if "Systems that may be checked:" in asked.prompt:
        body["security"] = lines("YSF", "Simulated security note") or [
            {"text": "Simulated: nothing to report", "label": "unverified", "refs": []}
        ]
    return body | more


def daily_briefing(asked: Asked, **more: Any) -> dict[str, Any]:
    known = re.findall(r"^\[(T\d+)\] \(\w+\) (.*?)\. ", asked.prompt, re.M)
    first = [{"text": f"Simulated point from {name}", "refs": [ref]} for ref, name in known[:2]]
    body = {"headline": "Simulated briefing", "summary": "Written by a script. No AI wrote this."}
    body |= {"risks": first, "decisions": first[:1], "recommendations": [], "inconsistencies": []}
    return body | more


def weekly(asked: Asked, **more: Any) -> dict[str, Any]:
    """The same for a week, with a line for each earlier decision."""
    earlier = re.findall(r"^\[(U\d+)\] \((\w+)[^)]*\) (.*)$", asked.prompt, re.M)
    body = {
        "developments": [],
        "follow_up": [
            {"text": f"Simulated follow-up: {said[:300]}", "label": status, "refs": [ref]}
            for ref, status, said in earlier
        ],
    }
    return daily(asked) | body | more


def executive(asked: Asked, **more: Any) -> dict[str, Any]:
    """The Chief of Staff's weekly report. It cites the evidence that the departments cited."""
    reports = re.findall(r"^\[(T\d+)\] \(\w+\) (.*?)\. ", asked.prompt, re.M)
    absent = re.findall(r"^\[(N\d+)\] \(\w+\) (.*?)\. ", asked.prompt, re.M)
    evidence = re.findall(r"(T\d+\.[A-Z]\d+): (\w+)", asked.prompt)

    def proof(ref: str) -> list[tuple[str, str]]:
        return [one for one in dict.fromkeys(evidence) if one[0].startswith(f"{ref}.")]

    def proposal(words: str, ref: str, **ratings: str) -> dict[str, Any]:
        given = {"urgency": "low", "financial": "low", "operational": "low", "objectives": "none"}
        return {
            "action": words,
            "reason": "Simulated reason",
            "refs": [proof(ref)[0][0] if proof(ref) else ref],
            "assumptions": ["Simulated assumption"],
            "department": ref,
            **given,
            **ratings,
            "benefit": "Simulated benefit",
            "due_in_days": 14,
            "needs_approval": True,
        }

    body: dict[str, Any] = {
        "headline": "Simulated executive report",
        "summary": "Written by a script for tests. No AI wrote this.",
        "performance": [
            {"text": "Simulated view of the company", "label": "verified", "refs": ["Z1"]}
        ],
        "departments": [
            {
                "report": ref,
                "summary": f"Simulated summary of {name}",
                "points": [
                    {"text": "Simulated point", "label": status, "refs": [cited]}
                    for cited, status in proof(ref)[:3]
                ],
            }
            for ref, name in reports
        ],
        "not_covered": [
            {"department": ref, "implication": f"Simulated: nobody knows how {name} did"}
            for ref, name in absent
        ],
        "issues": [
            {
                "text": "Simulated: the picture is incomplete",
                "label": "missing",
                "refs": [ref for ref, _ in absent],
                "severity": "medium",
            }
        ]
        if absent
        else [],
        "decisions": [],
        "inconsistencies": [],
        "recommendations": [
            proposal(f"Simulated minor step for {reports[-1][1]}", reports[-1][0]),
            proposal(
                f"Simulated urgent step for {reports[0][1]}",
                reports[0][0],
                urgency="high",
                financial="high",
            ),
        ],
    }
    return body | more


def reporting(asked: Asked) -> Say | None:
    """The tools to submit are only offered to work that writes a report."""
    done = [name for name, _ in asked.results]
    writers = {
        "report_submit": daily,
        "report_brief": daily_briefing,
        "report_week": weekly,
        "report_executive": executive,
    }
    for tool, write in writers.items():
        if tool in asked.tools:
            return result("Simulated.") if tool in done else Say(calls=[(tool, write(asked))])
    return None


def employee(asked: Asked, **more: Any) -> dict[str, Any]:
    """What the assistant writes in tests. The codes are looked up in the lists it was given."""

    def code(kind: str, words: str) -> str:
        found = re.search(rf"^({kind}\d+): .*{words}", asked.prompt, re.M)
        return found[1] if found else ""

    kpi = {"name": "Complaints answered in time", "period": "monthly", "measure": "on_time_rate"}
    kpi |= {"goal": 90, "direction": "at_least", "unit": "%", "target": ""}
    body = {
        "display_name": "Echo",
        "hashtag": "echo",
        "job_title": "Customer Feedback Analyst",
        "department": code("D", "Customer Service"),
        "biography": "Simulated: Echo listens to customers.",
        "job_description": "Simulated: analyses customer feedback.",
        "responsibilities": ["Find recurring complaints", "Prepare satisfaction reports"],
        "skills": ["Feedback analysis", "Reporting"],
        "knowledge_needs": ["Customer survey results"],
        "documents": [],
        "system_instructions": "Check every figure. Leave decisions to people.",
        "tone": "empathetic",
        "model": "automatic",
        "tools": ["documents.search", "reports.draft", "messages.post"],
        "autonomy": "assisted",
        "ask_first": ["external_communication"],
        "kpis": [kpi],
        "manager": code("P", "the person asking you"),
        "reasons": {
            "department": "Simulated reason: customers write to this department.",
            "model": "Simulated reason: the work differs from day to day.",
            "tools": "Simulated reason: it reads files and prepares reports.",
            "permissions": "Simulated reason: people confirm what others see.",
            "manager": "Simulated reason: you asked for it.",
        },
    }
    return body | more


def drawing() -> str:
    """A picture that no AI drew: a head and shoulders in two plain shapes."""
    image = Image.new("RGB", (1024, 1024), "#d8d2c4")
    pen = ImageDraw.Draw(image)
    pen.ellipse((330, 200, 694, 600), fill="#184878")
    pen.ellipse((150, 660, 874, 1500), fill="#083868")
    out = io.BytesIO()
    image.save(out, "PNG")
    return base64.b64encode(out.getvalue()).decode()


def expenses(asked: Asked, done: list[str]) -> Say:
    """Asks for a missing receipt, reads it and writes the claim into the department's records."""
    if "documents_request" not in done:
        wanted = {"title": "Receipt of the train ticket", "reason": "The claim has no receipt."}
        return Say(calls=[("documents_request", wanted)])
    if "documents_search" not in done:
        return Say(calls=[("documents_search", {"query": "receipt"})])
    if "records_read" not in done:
        return Say(calls=[("records_read", {"register_id": None, "words": None})])
    if "records_save" not in done:
        listed = json.loads(dict(asked.results)["records_read"])["registers"]
        register = next(r for r in listed if r["name"] == "Expenses")
        claim = {"register_id": register["id"], "record_id": None, "version": None}
        claim |= {"title": "Train to Mombasa", "why": "Simulated reason: it is a new claim."}
        values = [{"field": "amount", "value": "41"}, {"field": "claimed_by", "value": "Baraka"}]
        return Say(calls=[("records_save", claim | {"values": values})])
    return result("Simulated result: the claim matches its receipt.", refs(asked)[:2])


def verdict(asked: Asked, said: str = "good", **more: Any) -> Say:
    """What an AI employee says about a file that somebody gave it."""
    file = asked.prompt.split("<file>\n")[1].split("\n</file>")[0]
    body = {"verdict": said, "reason": "Simulated check: it is what was asked for."}
    quote = file.strip().splitlines()[0][:200]
    return Say(json.dumps({**body, "quotes": [quote], "valid_until": "", **more}))


def helpful(asked: Asked) -> Say:
    """The script for browser tests: search, draft, post if there is a channel to post in."""
    time.sleep(0.2)
    if asked.schema and "knowledge_needs" in asked.schema["properties"]:
        return Say(json.dumps(employee(asked)))
    if "This is a test conversation" in asked.system:
        done = [name for name, _ in asked.results]
        if "documents_search" in asked.tools and "documents_search" not in done:
            return Say(calls=[("documents_search", {"query": asked.prompt})])
        if "messages_post" in asked.tools and "messages_post" not in done:
            post = {"channel": "general", "body": "Simulated"}
            return Say(calls=[("messages_post", post)])
        return Say("This is a simulated answer.")
    if asked.schema and "biography" in asked.schema["properties"]:
        draft = {"biography": "A simulated biography.", "job_description": "A simulated job."}
        lists = {"responsibilities": ["Simulated work"], "skills": ["Simulation"]}
        return Say(json.dumps(draft | lists | {"system_instructions": "Check every figure."}))
    usable = ["integrations_read", "documents_search", "reports_draft", "messages_post"]
    service = re.search(
        r"Outside services.*?\(id ([0-9a-f-]+)\)\. Actions: (\w+)", asked.system, re.S
    )
    if service is None:
        usable.remove("integrations_read")
    # A post waits for a person, so only the test about posting makes one.
    if not re.search(r"Task: .*campaign", asked.prompt):
        usable.remove("messages_post")
    if asked.planning:
        named = asked.prompt.rsplit("Tools you can plan with:", 1)[1]
        return plan(*[t for t in usable if t in named])
    if not asked.tools:
        return Say("This is a simulated answer.")
    if "chief_plan" in asked.tools:
        return chief(asked)
    if (said := reporting(asked)) is not None:
        return said
    done = [name for name, _ in asked.results]
    title = (re.search(r"Task: (.*)", asked.prompt) or [""] * 2)[1]
    arguments: dict[str, dict[str, Any]] = {
        "documents_search": {"query": title},
        "reports_draft": {
            "title": f"Report: {title}",
            "body": "# Simulated report\n\nNo AI wrote this.",
        },
        "messages_post": {"channel": "general", "body": f"Simulated update: {title}"},
    }
    if service:
        read = {"connection_id": service[1], "action": service[2], "words": ""}
        arguments["integrations_read"] = read
    if "actions_propose" in asked.tools and "invoice" in title.lower():
        usable = ["documents_search"]
        answers = [text for name, text in asked.results if name == "actions_propose"]
        if "documents_search" in done and (not answers or "Friday" in answers[-1]):
            when = " on Friday" if answers else ""
            payment: dict[str, Any] = {
                "action_type": "payment",
                "title": f"{title}{when}",
                "reason": "Simulated reason: the invoice is due.",
                "particulars": [{"name": "Payee", "value": "Acacia Oy"}],
                "impact": "The bank balance goes down.",
                "amount": 1200.0,
                "currency": "EUR",
                "risk": "low",
                "system_id": None,
            }
            return Say(calls=[("actions_propose", payment)])
    if "records_save" in asked.tools and "expenses" in title.lower():
        return expenses(asked, done)
    for tool in usable:
        if tool in asked.tools and tool not in done:
            return Say(calls=[(tool, arguments[tool])])
    return result(f"Simulated result for: {title}", refs(asked)[:2])


class PaymentStandIn:
    """Stands in for Flutterwave: a page to pay on, a message about it, and the answer when asked
    whether that is true. No money moves."""

    HASH = "word_stand_in"

    def __init__(self) -> None:
        self.pages: dict[str, dict[str, Any]] = {}
        self.payments: dict[int, dict[str, Any]] = {}
        self.keys: list[str] = []
        self.broken = False
        # Where the message goes when someone pays in a browser.
        self.api = "http://127.0.0.1:8000"

    def answer(self, path: str, raw: bytes, headers: Any, url: str) -> tuple[int, Any]:
        self.keys.append(headers["authorization"])
        if self.broken:
            return 500, {"status": "error", "message": "account secret", "data": None}
        address = urlsplit(path)
        if address.path.endswith("/payments"):
            asked = json.loads(raw)
            self.pages[asked["tx_ref"]] = asked
            link = f"{url}/flutterwave/pay/{asked['tx_ref']}"
            return 200, {"status": "success", "message": "Hosted Link", "data": {"link": link}}
        if address.path.endswith("/verify_by_reference"):
            (reference,) = parse_qs(address.query)["tx_ref"]
            found = [p for p in self.payments.values() if p["tx_ref"] == reference][-1:]
        else:
            found = [p for n, p in self.payments.items() if str(n) == address.path.split("/")[-2]]
        if not found:
            return 404, {"status": "error", "message": "No transaction was found", "data": None}
        return 200, {"status": "success", "message": "Transaction fetched", "data": found[0]}

    def pay(self, reference: str, status: str = "successful", **more: Any) -> int:
        """Someone pays on a page. Returns Flutterwave's number of the payment."""
        asked = self.pages[reference]
        number = secrets.randbelow(10**12)
        self.payments[number] = {
            "id": number,
            "tx_ref": reference,
            "amount": asked["amount"],
            "charged_amount": asked["amount"] + 1,
            "currency": asked["currency"],
            "status": status,
        } | more
        return number

    def message(self, number: int) -> bytes:
        return json.dumps({"event": "charge.completed", "data": self.payments[number]}).encode()

    def finish(self, path: str) -> str:
        reference = path.rsplit("/", 1)[1]
        number = self.pay(reference)
        httpx.post(
            f"{self.api}/v1/payments/flutterwave",
            content=self.message(number),
            headers={"verif-hash": self.HASH},
        ).raise_for_status()
        back = self.pages[reference]["redirect_url"]
        return f"{back}?status=completed&tx_ref={reference}&transaction_id={number}"


class StandIn:
    def __init__(self, port: int = 0) -> None:
        self.payments = PaymentStandIn()
        self.script: Callable[[Asked], Say] = helpful
        # Files that were asked for are checked with this, apart from the script.
        self.checker: Callable[[Asked], Say] = verdict
        # Whether the engine fixture lets Imboni look for missing information by itself.
        self.looks = False
        self.requests: list[Asked] = []
        self.failed: set[str] = set()
        self.embedded: list[tuple[str, list[str]]] = []
        self.no_embedding = 0  # a status to refuse with
        self.drawn: list[tuple[str, str]] = []
        self.no_drawing = 0  # a status to refuse with
        self.outside = Outsiders()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def _outside(self) -> bool:
                """A service that a company connected, or the page to sign in there."""
                if not self.path.startswith("/outside/"):
                    return False
                raw = self.rfile.read(int(self.headers.get("content-length") or 0))
                headers = {k.lower(): v for k, v in self.headers.items()}
                target = self.path.removeprefix("/outside")
                status, answer = outer.outside.answer(self.command, target, headers, raw)
                if isinstance(answer, str):
                    self.send_response(status)
                    self.send_header("location", answer)
                    self.send_header("content-length", "0")
                    self.end_headers()
                else:
                    self._send(status, answer)
                return True

            def do_GET(self) -> None:
                if self.path.startswith("/flutterwave/pay/"):
                    self.send_response(302)
                    self.send_header("location", outer.payments.finish(self.path))
                    self.send_header("content-length", "0")
                    self.end_headers()
                    return
                if self.path.startswith("/flutterwave/v3/"):
                    self._send(*outer.payments.answer(self.path, b"", self.headers, outer.url))
                    return
                if self._outside():
                    return
                self._send(200, {"data": [], "models": [], "has_more": False, "object": "list"})

            def do_POST(self) -> None:
                if self._outside():
                    return
                if self.path.startswith("/flutterwave/v3/"):
                    raw = self.rfile.read(int(self.headers["content-length"]))
                    self._send(*outer.payments.answer(self.path, raw, self.headers, outer.url))
                    return
                body = json.loads(self.rfile.read(int(self.headers["content-length"])))
                provider = self.path.split("/")[1]
                if "embed" in self.path.lower():
                    self._embed(provider, body)
                    return
                if "images/generations" in self.path or "imageConfig" in body.get(
                    "generationConfig", {}
                ):
                    self._draw(provider, body)
                    return
                if provider == "fails-once" and self.path not in outer.failed:
                    outer.failed.add(self.path)
                    self._send(400, {"received": False, "simulated": True})
                    return
                if provider not in _READ:  # an outside system, in browser tests
                    self._send(200, {"received": True, "simulated": True})
                    return
                asked = _READ[provider](self.path, body, self.headers)
                outer.requests.append(asked)
                checks = asked.schema is not None and "verdict" in asked.schema["properties"]
                said = outer.checker(asked) if checks else outer.script(asked)
                if said.status != 200:
                    error = {"type": "x", "message": "account secret", "code": said.status}
                    self._send(said.status, {"type": "error", "error": error})
                else:
                    self._send(200, _WRITE[provider](asked, said))

            def _draw(self, provider: str, body: dict[str, Any]) -> None:
                google = provider == "google"
                prompt = body["contents"][0]["parts"][0]["text"] if google else body["prompt"]
                outer.drawn.append((provider, prompt))
                if outer.no_drawing:
                    error = {"message": "account secret", "code": outer.no_drawing}
                    self._send(outer.no_drawing, {"error": error})
                elif google:
                    part = {"inlineData": {"mimeType": "image/png", "data": drawing()}}
                    found = {"content": {"role": "model", "parts": [part]}, "finishReason": "STOP"}
                    used = {"promptTokenCount": 100, "candidatesTokenCount": 1200}
                    self._send(200, {"candidates": [found], "usageMetadata": used})
                else:
                    split = {"text_tokens": 100, "image_tokens": 0}
                    used = {"input_tokens": 100, "output_tokens": 1200, "total_tokens": 1300}
                    used |= {"input_tokens_details": split}
                    answer = {"created": 0, "data": [{"b64_json": drawing()}], "usage": used}
                    self._send(200, answer)

            def _embed(self, provider: str, body: dict[str, Any]) -> None:
                if provider == "openai":
                    texts, size = body["input"], body["dimensions"]
                else:
                    texts = [r["content"]["parts"][0]["text"] for r in body["requests"]]
                    size = body["requests"][0]["outputDimensionality"]
                outer.embedded.append((provider, texts))
                if outer.no_embedding:
                    error = {"message": "account secret", "code": outer.no_embedding}
                    self._send(outer.no_embedding, {"error": error})
                    return
                values = [vector(text, size) for text in texts]
                if provider == "google":
                    self._send(200, {"embeddings": [{"values": v} for v in values]})
                    return
                data = [
                    {"object": "embedding", "index": i, "embedding": v}
                    for i, v in enumerate(values)
                ]
                usage = {"prompt_tokens": 1000, "total_tokens": 1000}
                self._send(
                    200, {"object": "list", "data": data, "model": body["model"], "usage": usage}
                )

            def _send(self, status: int, value: Any) -> None:
                content = json.dumps(value).encode()
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(content)))
                self.end_headers()
                try:
                    self.wfile.write(content)
                except (BrokenPipeError, ConnectionResetError):
                    pass  # the caller stopped waiting, as some tests intend

            def log_message(self, *_: Any) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def start(self) -> None:
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


class Receiver:
    """Stands in for systems outside that workflows send to. Set .answers for what comes first."""

    def __init__(self) -> None:
        self.received: list[tuple[str, dict[str, str], dict[str, Any], bytes]] = []
        self.answers: list[tuple[int, bytes]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                raw = self.rfile.read(int(self.headers["content-length"]))
                outer.received.append((self.path, dict(self.headers), json.loads(raw), raw))
                status, content = outer.answers.pop(0) if outer.answers else (200, b"thanks")
                if status == 0:  # hangs up without an answer
                    self.connection.close()
                    return
                self.send_response(status)
                self.send_header("content-length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)

            def log_message(self, *_: Any) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def start(self) -> None:
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


# Reading each provider's format -----------------------------------------------------------


def _read_anthropic(_: str, body: dict[str, Any], headers: Any) -> Asked:
    names, results = {}, []
    for message in body["messages"]:
        for block in message["content"] if isinstance(message["content"], list) else []:
            if block["type"] == "tool_use":
                names[block["id"]] = block["name"]
            elif block["type"] == "tool_result":
                results.append((names[block["tool_use_id"]], block["content"]))
    shape = body.get("output_config", {}).get("format")
    return Asked(
        "anthropic",
        body["model"],
        body["system"],
        body["messages"][0]["content"],
        [t["name"] for t in body.get("tools", [])],
        shape and shape["schema"],
        results,
        body,
        headers,
    )


def _read_openai(_: str, body: dict[str, Any], headers: Any) -> Asked:
    names, results = {}, []
    for item in body["input"]:
        if item.get("type") == "function_call":
            names[item["call_id"]] = item["name"]
        elif item.get("type") == "function_call_output":
            results.append((names[item["call_id"]], item["output"]))
    shape = body.get("text", {}).get("format")
    return Asked(
        "openai",
        body["model"],
        body["instructions"],
        body["input"][0]["content"],
        [t["name"] for t in body.get("tools", [])],
        shape and shape["schema"],
        results,
        body,
        headers,
    )


def _read_google(path: str, body: dict[str, Any], headers: Any) -> Asked:
    results = []
    for content in body["contents"]:
        for part in content["parts"]:
            if answer := part.get("functionResponse"):
                results.append((answer["name"], next(iter(answer["response"].values()))))
    config = body["generationConfig"]
    return Asked(
        "google",
        path.split("/models/")[1].split(":")[0],
        body["systemInstruction"]["parts"][0]["text"],
        body["contents"][0]["parts"][0]["text"],
        [f["name"] for t in body.get("tools", []) for f in t["functionDeclarations"]],
        config.get("responseJsonSchema"),
        results,
        body,
        headers,
    )


# Writing each provider's format -------------------------------------------------------------


def _write_anthropic(asked: Asked, said: Say) -> dict[str, Any]:
    content: list[Any] = [{"type": "text", "text": said.text}] if said.text else []
    content += [
        {"type": "tool_use", "id": f"toolu_{next(_ids)}", "name": n, "input": a}
        for n, a in said.calls
    ]
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": asked.model,
        "content": content,
        "stop_reason": said.stop or ("tool_use" if said.calls else "end_turn"),
        "stop_sequence": None,
        "usage": {"input_tokens": 1200, "output_tokens": 300},
    }


def _write_openai(asked: Asked, said: Say) -> dict[str, Any]:
    output: list[Any] = []
    if said.text:
        part = {"type": "output_text", "text": said.text, "annotations": []}
        output.append(
            {"type": "message", "id": "msg_1", "role": "assistant", "status": "completed"}
            | {"content": [part]}
        )
    output += [
        {"type": "function_call", "id": f"fc_{(i := next(_ids))}", "call_id": f"call_{i}"}
        | {"name": n, "arguments": json.dumps(a), "status": "completed"}
        for n, a in said.calls
    ]
    return {
        "id": "resp_1",
        "object": "response",
        "created_at": 0,
        "model": asked.model,
        "status": "completed",
        "output": output,
        "parallel_tool_calls": True,
        "tool_choice": "auto",
        "tools": [],
        "usage": {
            "input_tokens": 1200,
            "input_tokens_details": {"cached_tokens": 200},
            "output_tokens": 300,
            "output_tokens_details": {"reasoning_tokens": 0},
            "total_tokens": 1500,
        },
    }


def _write_google(asked: Asked, said: Say) -> dict[str, Any]:
    parts: list[Any] = [{"text": said.text}] if said.text else []
    parts += [
        {"functionCall": {"name": n, "args": a}, "thoughtSignature": "c2lnbmVk"}
        for n, a in said.calls
    ]
    return {
        "candidates": [{"content": {"role": "model", "parts": parts}, "finishReason": "STOP"}],
        "modelVersion": asked.model,
        "usageMetadata": {"promptTokenCount": 1200, "candidatesTokenCount": 300},
    }


_READ = {"anthropic": _read_anthropic, "openai": _read_openai, "google": _read_google}
_WRITE = {"anthropic": _write_anthropic, "openai": _write_openai, "google": _write_google}

if __name__ == "__main__":
    stand_in = StandIn(int(sys.argv[1]))
    print(f"Stand-in for AI providers on {stand_in.url}", flush=True)
    FakeClamd(int(sys.argv[1]) + 1).start()
    stand_in.server.serve_forever()
