"""The services a company can connect, and exactly what Imboni does with each.

Every action only reads. Three connectors send email
instead, for notifications only. A new connector is one entry here: how to sign in, how to learn
whose account it is, and its actions. Endpoints were taken from each service's own SDK or API
description where one was at hand, on 30 December 2026. None was tried against the real
service from here, which is why a connection only counts as working after its own test."""

import asyncio
import base64
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from typing import Any, Literal
from urllib.parse import quote, urlsplit
from uuid import uuid4

from imboni.adapters.outside import Outside, OutsideError
from imboni.adapters.webhooks import BadAddress, host_of

Category = Literal["email", "calendar", "chat", "files", "sales", "accounting", "shop", "other"]
AppName = Literal["google", "microsoft", "slack", "salesforce", "quickbooks", "xero"]
Item = dict[str, str]
MOST = 20


@dataclass(frozen=True)
class Account:
    """An open connection, for one request."""

    outside: Outside
    token: str = field(repr=False)
    # What is no secret: a shop's address, a company number at the service.
    settings: dict[str, str]

    async def get(self, url: str, **query: str) -> Any:
        return await self.outside.call("GET", url, query=query, headers=self.headers())

    async def post(self, url: str, body: Any, **headers: str) -> Any:
        return await self.outside.call(
            "POST", url, body=body, headers={**self.headers(), **headers}
        )

    def headers(self) -> dict[str, str]:
        name = self.settings.get("header") or "Authorization"
        prefix = self.settings.get("prefix", "Bearer" if name == "Authorization" else "")
        extra = {}
        if tenant := self.settings.get("xero_tenant"):
            extra["Xero-tenant-id"] = tenant
        return {name: f"{prefix} {self.token}".strip(), **extra}


@dataclass(frozen=True)
class Identity:
    """Whose account it is, as the service says."""

    label: str
    settings: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Action:
    code: str
    name: str
    # What the words mean for this action.
    asks_for: str
    run: Callable[[Account, str], Awaitable[list[Item]]]


@dataclass(frozen=True)
class Email:
    to: str
    subject: str
    text: str
    # The same for every try, so that a service that looks at it sends it once.
    key: str


@dataclass(frozen=True)
class OAuth:
    app: AppName
    authorize_url: str
    token_url: str
    scopes: tuple[str, ...]
    extra: dict[str, str] = field(default_factory=dict)
    # How the app proves itself when it fetches a token.
    basic: bool = False
    pkce: bool = True
    revoke_url: str = ""


@dataclass(frozen=True)
class Field:
    code: str
    label: str
    help: str
    secret: bool = False
    required: bool = True


@dataclass(frozen=True)
class Connector:
    code: str
    name: str
    category: Category
    description: str
    identify: Callable[[Account], Awaitable[Identity]]
    actions: tuple[Action, ...]
    # In plain words, what the sign-in allows.
    access: str
    oauth: OAuth | None = None
    fields: tuple[Field, ...] = ()
    # Checks and completes what a person typed. Raises ValueError with a message for them.
    clean: Callable[[dict[str, str]], dict[str, str]] = lambda values: values
    # Turns saved credentials into a short-lived token, for services that work that way.
    exchange: Callable[[Outside, dict[str, str]], Awaitable[tuple[str, int]]] | None = None
    # Only for Imboni's own notifications. AI employees can't use it.
    send: Callable[[Account, Email], Awaitable[None]] | None = None
    # The service recognises a repeated email, so trying again is safe.
    sends_once: bool = False


def _text(value: Any, most: int = 500) -> str:
    return "" if value is None else str(value).replace("\x00", "")[:most]


def _items(rows: Any, **fields: Callable[[Any], Any]) -> list[Item]:
    """Only the named fields, cut to a sensible length. Nothing else of an answer is kept."""
    found = []
    for row in (rows or [])[:MOST]:
        try:
            found.append({name: _text(pick(row)) for name, pick in fields.items()})
        except (KeyError, TypeError, IndexError, AttributeError):
            continue
    return found


# Google -------------------------------------------------------------------------------


def _google(*scopes: str) -> OAuth:
    return OAuth(
        "google",
        "https://accounts.google.com/o/oauth2/v2/auth",
        "https://oauth2.googleapis.com/token",
        tuple(f"https://www.googleapis.com/auth/{s}" for s in scopes),
        # Without these there is no way to renew the sign-in later.
        {"access_type": "offline", "prompt": "consent"},
        revoke_url="https://oauth2.googleapis.com/revoke",
    )


_GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
_CALENDAR = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
_DRIVE = "https://www.googleapis.com/drive/v3"


async def _gmail_who(account: Account) -> Identity:
    return Identity((await account.get(f"{_GMAIL}/profile"))["emailAddress"])


async def _gmail_search(account: Account, words: str) -> list[Item]:
    found = await account.get(f"{_GMAIL}/messages", maxResults="10", q=words)
    wanted = "&".join(f"metadataHeaders={h}" for h in ("From", "Subject", "Date"))
    messages = await asyncio.gather(
        *(
            account.get(f"{_GMAIL}/messages/{quote(m['id'], safe='')}?format=metadata&{wanted}")
            for m in found.get("messages", [])
        )
    )

    def header(name: str) -> Callable[[Any], Any]:
        return lambda m: next(
            (h["value"] for h in m["payload"]["headers"] if h["name"].lower() == name), ""
        )

    return _items(
        messages,
        subject=header("subject"),
        sender=header("from"),
        date=header("date"),
        preview=lambda m: m.get("snippet"),
    )


async def _google_events(account: Account, words: str) -> Any:
    query = {"q": words} if words else {}
    return await account.get(
        _CALENDAR,
        timeMin=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        singleEvents="true",
        orderBy="startTime",
        maxResults=str(MOST),
        **query,
    )


async def _calendar_who(account: Account) -> Identity:
    return Identity(_text((await _google_events(account, "")).get("summary"), 200))


async def _calendar_events(account: Account, words: str) -> list[Item]:
    return _items(
        (await _google_events(account, words)).get("items"),
        title=lambda e: e.get("summary"),
        starts=lambda e: e["start"].get("dateTime") or e["start"].get("date"),
        ends=lambda e: e["end"].get("dateTime") or e["end"].get("date"),
        location=lambda e: e.get("location"),
    )


async def _drive_who(account: Account) -> Identity:
    answer = await account.get(f"{_DRIVE}/about", fields="user(emailAddress)")
    return Identity(answer["user"]["emailAddress"])


async def _drive_files(account: Account, words: str) -> list[Item]:
    escaped = words.replace("\\", "\\\\").replace("'", "\\'")
    only = "trashed = false" + (f" and name contains '{escaped}'" if words else "")
    answer = await account.get(
        f"{_DRIVE}/files",
        q=only,
        pageSize=str(MOST),
        orderBy="modifiedTime desc",
        fields="files(name,mimeType,modifiedTime,webViewLink)",
    )
    return _items(
        answer.get("files"),
        name=lambda f: f["name"],
        kind=lambda f: f.get("mimeType"),
        changed=lambda f: f.get("modifiedTime"),
        link=lambda f: f.get("webViewLink"),
    )


# Microsoft ----------------------------------------------------------------------------


def _microsoft(scope: str) -> OAuth:
    base = "https://login.microsoftonline.com/common/oauth2/v2.0"
    return OAuth(
        "microsoft",
        f"{base}/authorize",
        f"{base}/token",
        ("offline_access", "User.Read", scope),
        {"prompt": "select_account"},
    )


_GRAPH = "https://graph.microsoft.com/v1.0/me"


async def _graph_who(account: Account) -> Identity:
    me = await account.get(_GRAPH)
    return Identity(_text(me.get("mail") or me.get("userPrincipalName"), 200))


async def _outlook_search(account: Account, words: str) -> list[Item]:
    query = {"$top": str(MOST), "$select": "subject,from,receivedDateTime,bodyPreview"}
    if words:
        query["$search"] = '"' + words.replace('"', " ") + '"'
    return _items(
        (await account.get(f"{_GRAPH}/messages", **query)).get("value"),
        subject=lambda m: m.get("subject"),
        sender=lambda m: m["from"]["emailAddress"]["address"],
        date=lambda m: m.get("receivedDateTime"),
        preview=lambda m: m.get("bodyPreview"),
    )


async def _graph_events(account: Account, words: str) -> list[Item]:
    now = datetime.now(UTC)
    answer = await account.get(
        f"{_GRAPH}/calendarView",
        **{
            "startDateTime": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "endDateTime": (now + timedelta(days=60)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "$top": "50",
            "$orderby": "start/dateTime",
            "$select": "subject,start,end,location",
        },
    )
    events = [
        e
        for e in answer.get("value") or []
        if words.lower() in _text(e.get("subject")).lower()  # this view can't be searched
    ]
    return _items(
        events,
        title=lambda e: e.get("subject"),
        starts=lambda e: f"{e['start']['dateTime']} {e['start']['timeZone']}",
        ends=lambda e: f"{e['end']['dateTime']} {e['end']['timeZone']}",
        location=lambda e: (e.get("location") or {}).get("displayName"),
    )


async def _onedrive_files(account: Account, words: str) -> list[Item]:
    where = f"search(q='{quote(words.replace(chr(39), chr(39) * 2), safe='')}')"
    path = f"root/{where}" if words else "root/children"
    query = {"$top": str(MOST), "$select": "name,lastModifiedDateTime,webUrl,size"}
    return _items(
        (await account.get(f"{_GRAPH}/drive/{path}", **query)).get("value"),
        name=lambda f: f["name"],
        changed=lambda f: f.get("lastModifiedDateTime"),
        link=lambda f: f.get("webUrl"),
    )


async def _teams_chats(account: Account, words: str) -> list[Item]:
    query = {"$expand": "lastMessagePreview", "$top": "50"}
    chats = (await account.get(f"{_GRAPH}/chats", **query)).get("value") or []

    def said(chat: Any) -> str:
        body = ((chat.get("lastMessagePreview") or {}).get("body") or {}).get("content")
        return re.sub(r"<[^>]+>", " ", _text(body, 5000)).strip()

    chosen = [c for c in chats if words.lower() in (_text(c.get("topic")) + said(c)).lower()]
    return _items(
        chosen,
        topic=lambda c: c.get("topic"),
        kind=lambda c: c.get("chatType"),
        last_message=said,
        changed=lambda c: c.get("lastUpdatedDateTime"),
    )


# Slack --------------------------------------------------------------------------------

_SLACK = "https://slack.com/api"


async def _slack(account: Account, method: str, **query: str) -> Any:
    """Slack says what went wrong inside a normal answer."""
    answer = await account.get(f"{_SLACK}/{method}", **query)
    if not answer.get("ok"):
        error = answer.get("error")
        if error in ("invalid_auth", "token_revoked", "account_inactive", "token_expired"):
            raise OutsideError("rejected", "Slack")
        if error in ("missing_scope", "not_in_channel", "channel_not_found"):
            raise OutsideError("not_allowed", "Slack")
        raise OutsideError("busy" if error == "ratelimited" else "unexpected", "Slack")
    return answer


async def _slack_who(account: Account) -> Identity:
    return Identity(_text((await _slack(account, "auth.test")).get("team"), 200))


async def _slack_channels(account: Account, words: str) -> list[Item]:
    query = {"limit": "200", "exclude_archived": "true"}
    channels = (await _slack(account, "conversations.list", **query))["channels"]
    return _items(
        [c for c in channels if words.lstrip("#").lower() in c["name"].lower()],
        name=lambda c: c["name"],
        purpose=lambda c: (c.get("purpose") or {}).get("value"),
        imboni_was_added=lambda c: "yes" if c.get("is_member") else "no",
    )


async def _slack_messages(account: Account, words: str) -> list[Item]:
    query = {"limit": "200", "exclude_archived": "true"}
    channels = (await _slack(account, "conversations.list", **query))["channels"]
    name = words.lstrip("#").lower()
    chosen = next((c for c in channels if c["name"].lower() == name), None)
    if chosen is None:
        raise OutsideError("missing", "Slack")
    query = {"channel": chosen["id"], "limit": str(MOST)}
    return _items(
        (await _slack(account, "conversations.history", **query)).get("messages"),
        text=lambda m: m.get("text"),
        date=lambda m: datetime.fromtimestamp(float(m["ts"]), UTC).isoformat(timespec="seconds"),
    )


# Sales --------------------------------------------------------------------------------

_HUBSPOT = "https://api.hubapi.com/crm/v3/objects"


def _hubspot(kind: str, *properties: str) -> Callable[[Account, str], Awaitable[list[Item]]]:
    async def run(account: Account, words: str) -> list[Item]:
        # A search. It is sent with POST and changes nothing.
        body: dict[str, Any] = {"limit": MOST, "properties": list(properties)}
        answer = await account.post(
            f"{_HUBSPOT}/{kind}/search", body | ({"query": words} if words else {})
        )
        return [
            {p: _text((row.get("properties") or {}).get(p)) for p in properties}
            for row in (answer.get("results") or [])[:MOST]
        ]

    return run


async def _hubspot_who(account: Account) -> Identity:
    details = await account.get("https://api.hubapi.com/account-info/v3/details")
    return Identity(f"Account {_text(details.get('portalId'), 40)}")


async def _salesforce_who(account: Account) -> Identity:
    base = _salesforce_base(account)
    me = await account.get(f"{base}/services/oauth2/userinfo")
    return Identity(_text(me.get("preferred_username") or me.get("email"), 200))


def _salesforce_base(account: Account) -> str:
    """The service says which address to use. Only its own addresses are accepted."""
    parts = urlsplit(account.settings.get("instance_url", ""))
    if parts.scheme != "https" or not (parts.hostname or "").endswith(".salesforce.com"):
        raise OutsideError("unexpected", "Salesforce")
    return f"https://{parts.hostname}"


def _salesforce(
    table: str, columns: str, order: str
) -> Callable[[Account, str], Awaitable[list[Item]]]:
    async def run(account: Account, words: str) -> list[Item]:
        safe = re.sub(r"([\\'\"%_])", r"\\\1", words)
        where = f" where Name like '%{safe}%'" if words else ""
        query = f"select {columns} from {table}{where} order by {order} desc limit {MOST}"  # noqa: S608 - only the words vary, and they are escaped
        answer = await account.get(
            f"{_salesforce_base(account)}/services/data/v60.0/query", q=query
        )
        names = columns.split(", ")
        return [{n: _text(r.get(n)) for n in names} for r in (answer.get("records") or [])[:MOST]]

    return run


# Accounting ---------------------------------------------------------------------------


def _quickbooks_base(account: Account) -> str:
    realm = account.settings.get("realm", "")
    if not realm.isdigit():
        raise OutsideError("unexpected", "QuickBooks")
    return f"https://quickbooks.api.intuit.com/v3/company/{realm}"


async def _quickbooks_who(account: Account) -> Identity:
    base = _quickbooks_base(account)
    answer = await account.get(f"{base}/companyinfo/{account.settings['realm']}")
    return Identity(_text(answer["CompanyInfo"].get("CompanyName"), 200))


async def _quickbooks_invoices(account: Account, words: str) -> list[Item]:
    answer = await account.get(
        f"{_quickbooks_base(account)}/query",
        query="select * from Invoice where Balance > '0' order by DueDate maxresults 100",
    )
    rows = answer["QueryResponse"].get("Invoice") or []

    def customer(row: Any) -> str:
        return _text((row.get("CustomerRef") or {}).get("name"))

    return _items(
        [r for r in rows if words.lower() in customer(r).lower()],
        number=lambda i: i.get("DocNumber"),
        customer=customer,
        due_on=lambda i: i.get("DueDate"),
        total=lambda i: i.get("TotalAmt"),
        unpaid=lambda i: i.get("Balance"),
        currency=lambda i: (i.get("CurrencyRef") or {}).get("value"),
    )


async def _xero_who(account: Account) -> Identity:
    companies = await account.get("https://api.xero.com/connections")
    if not companies:
        raise OutsideError("not_allowed", "Xero")
    first = companies[0]
    return Identity(_text(first.get("tenantName"), 200), {"xero_tenant": first["tenantId"]})


async def _xero_invoices(account: Account, words: str) -> list[Item]:
    query = {"Statuses": "AUTHORISED", "page": "1", "order": "DueDate"}
    if words:
        query["searchTerm"] = words
    answer = await account.get("https://api.xero.com/api.xro/2.0/Invoices", **query)
    return _items(
        answer.get("Invoices"),
        number=lambda i: i.get("InvoiceNumber"),
        kind=lambda i: {"ACCREC": "to a customer", "ACCPAY": "from a supplier"}[i["Type"]],
        contact=lambda i: i["Contact"].get("Name"),
        due_on=lambda i: i.get("DueDateString"),
        total=lambda i: i.get("Total"),
        unpaid=lambda i: i.get("AmountDue"),
        currency=lambda i: i.get("CurrencyCode"),
    )


# Shops and payments -------------------------------------------------------------------

_SHOP = re.compile(r"[a-z0-9][a-z0-9-]*\.myshopify\.com")


def _clean_shop(values: dict[str, str]) -> dict[str, str]:
    shop = values["shop"].lower().removeprefix("https://").rstrip("/")
    if "." not in shop:
        shop += ".myshopify.com"
    if not _SHOP.fullmatch(shop):
        raise ValueError("Enter the shop's address, such as my-shop.myshopify.com.")
    return {**values, "shop": shop, "header": "X-Shopify-Access-Token"}


async def _shop_token(outside: Outside, saved: dict[str, str]) -> tuple[str, int]:
    answer = await outside.call(
        "POST",
        f"https://{saved['shop']}/admin/oauth/access_token",
        body={
            "client_id": saved["client_id"],
            "client_secret": saved["client_secret"],
            "grant_type": "client_credentials",
        },
    )
    return answer["access_token"], int(answer.get("expires_in", 3600))


async def _shop(account: Account, query: str, words: str) -> Any:
    # Only fixed questions. The words are sent apart from them.
    answer = await account.post(
        f"https://{account.settings['shop']}/admin/api/2026-10/graphql.json",
        {"query": query, "variables": {"words": words} if "$words" in query else {}},
    )
    if answer.get("errors"):
        raise OutsideError("not_allowed", "Shopify")
    return answer["data"]


async def _shop_who(account: Account) -> Identity:
    return Identity(_text((await _shop(account, "{ shop { name } }", ""))["shop"]["name"], 200))


async def _shop_orders(account: Account, words: str) -> list[Item]:
    data = await _shop(
        account,
        "query ($words: String) { orders(first: 20, sortKey: CREATED_AT, reverse: true,"
        " query: $words) { nodes { name createdAt displayFinancialStatus"
        " displayFulfillmentStatus totalPriceSet { shopMoney { amount currencyCode } } } } }",
        words,
    )
    return _items(
        data["orders"]["nodes"],
        number=lambda o: o["name"],
        date=lambda o: o["createdAt"],
        payment=lambda o: o["displayFinancialStatus"],
        delivery=lambda o: o["displayFulfillmentStatus"],
        total=lambda o: " ".join(o["totalPriceSet"]["shopMoney"].values()),
    )


async def _shop_products(account: Account, words: str) -> list[Item]:
    data = await _shop(
        account,
        "query ($words: String) { products(first: 20, query: $words)"
        " { nodes { title status totalInventory } } }",
        words,
    )
    return _items(
        data["products"]["nodes"],
        title=lambda p: p["title"],
        status=lambda p: p["status"],
        in_stock=lambda p: p["totalInventory"],
    )


def _clean_stripe(values: dict[str, str]) -> dict[str, str]:
    if not values["key"].startswith("rk_"):
        raise ValueError(
            "Use a restricted key, which starts with rk_. Give it read access to balance,"
            " charges and invoices only."
        )
    return values


async def _stripe_who(account: Account) -> Identity:
    live = (await account.get("https://api.stripe.com/v1/balance")).get("livemode")
    return Identity("Live account" if live else "Test account")


def _money(minor: Any, currency: Any) -> str:
    """Stripe counts in the smallest unit, and some currencies have no smaller one."""
    whole = {"bif", "clp", "djf", "gnf", "jpy", "kmf", "krw", "mga", "pyg", "rwf", "ugx", "vnd"}
    whole |= {"vuv", "xaf", "xof", "xpf"}
    code = str(currency).lower()
    amount = str(minor) if code in whole else f"{int(minor) / 100:.2f}"
    return f"{amount} {code.upper()}"


async def _stripe_payments(account: Account, words: str) -> list[Item]:
    rows = (await account.get("https://api.stripe.com/v1/charges", limit="100")).get("data")
    return _items(
        [r for r in rows or [] if words.lower() in _text(r.get("description")).lower()],
        amount=lambda c: _money(c["amount"], c["currency"]),
        status=lambda c: c.get("status"),
        refunded=lambda c: "yes" if c.get("refunded") else "no",
        description=lambda c: c.get("description"),
        date=lambda c: datetime.fromtimestamp(c["created"], UTC).isoformat(),
    )


async def _stripe_invoices(account: Account, words: str) -> list[Item]:
    rows = (await account.get("https://api.stripe.com/v1/invoices", limit="100")).get("data")
    return _items(
        [r for r in rows or [] if words.lower() in _text(r.get("customer_name")).lower()],
        number=lambda i: i.get("number"),
        customer=lambda i: i.get("customer_name"),
        status=lambda i: i.get("status"),
        unpaid=lambda i: _money(i["amount_remaining"], i["currency"]),
    )


# Any REST API -------------------------------------------------------------------------

_HEADER = re.compile(r"[A-Za-z][A-Za-z0-9-]{0,59}")
_FORBIDDEN = {"host", "cookie", "content-length", "content-type", "transfer-encoding", "connection"}


def _clean_api(values: dict[str, str]) -> dict[str, str]:
    base = values["base_url"].rstrip("/")
    try:
        host_of(base)
    except BadAddress as exc:
        raise ValueError(str(exc)) from exc
    if "?" in base or "#" in base:
        raise ValueError("Leave out everything from the ? on.")
    header = values.get("header") or "Authorization"
    if not _HEADER.fullmatch(header) or header.lower() in _FORBIDDEN:
        raise ValueError("Enter the name of the header that carries the key.")
    _safe_path(values["test_path"])
    prefix = "Bearer" if header.lower() == "authorization" else ""
    return {**values, "base_url": base, "header": header, "prefix": prefix}


def _safe_path(path: str) -> str:
    """Stays below the address that a person entered."""
    if not re.fullmatch(r"/?[A-Za-z0-9._~!$&'()*+,;=:@/?-]*", path) or "//" in path:
        raise ValueError("Enter a path such as /orders?status=open.")
    if any(part in (".", "..") for part in path.split("?")[0].split("/")):
        raise ValueError("A path can't lead outside the address.")
    return path if path.startswith("/") else f"/{path}"


async def _api_who(account: Account) -> Identity:
    await account.get(account.settings["base_url"] + _safe_path(account.settings["test_path"]))
    return Identity(urlsplit(account.settings["base_url"]).hostname or "")


async def _api_get(account: Account, words: str) -> list[Item]:
    try:
        path = _safe_path(words or account.settings["test_path"])
    except ValueError as exc:
        raise OutsideError("missing", "The service") from exc
    answer = await account.get(account.settings["base_url"] + path)
    rows = answer if isinstance(answer, list) else [answer]
    return [
        {_text(k, 60): _text(v) for k, v in list(row.items())[:30]}
        if isinstance(row, dict)
        else {"value": _text(row)}
        for row in rows[:MOST]
    ]


# The registry -------------------------------------------------------------------------

_SECRET = "Kept encrypted. It is never shown again."  # noqa: S105 - a help text
# Sending email -----------------------------------------------------------------------------


async def _google_who(account: Account) -> Identity:
    answer = await account.get("https://www.googleapis.com/oauth2/v2/userinfo")
    return Identity(answer["email"])


async def _gmail_send(account: Account, email: Email) -> None:
    letter = EmailMessage()
    letter["To"], letter["Subject"] = email.to, email.subject
    letter.set_content(email.text)
    raw = base64.urlsafe_b64encode(letter.as_bytes()).decode()
    await account.post(f"{_GMAIL}/messages/send", {"raw": raw})


async def _outlook_send(account: Account, email: Email) -> None:
    await account.post(
        f"{_GRAPH}/sendMail",
        {
            "message": {
                "subject": email.subject,
                "body": {"contentType": "Text", "content": email.text},
                "toRecipients": [{"emailAddress": {"address": email.to}}],
            }
        },
    )


async def _resend_send(account: Account, email: Email) -> None:
    answer = await account.post(
        "https://api.resend.com/emails",
        {
            "from": account.settings["sender"],
            "to": [email.to],
            "subject": email.subject,
            "text": email.text,
        },
        **{"Idempotency-Key": email.key},
    )
    if not answer.get("id"):
        raise OutsideError("unexpected", "Resend", maybe_done=True)


async def _resend_who(account: Account) -> Identity:
    """Its keys can be limited to sending, so the only way to check one is to send. This is the
    address that Resend keeps for tests."""
    await _resend_send(
        account,
        Email("delivered@resend.dev", "Imboni is connected", "Nothing to do.", str(uuid4())),
    )
    return Identity(account.settings["sender"])


def _clean_resend(values: dict[str, str]) -> dict[str, str]:
    if not re.fullmatch(r"[^@\s<>,;]+@[^@\s<>,;]+\.[^@\s<>,;]+", values["sender"]):
        raise ValueError("Enter one email address as the sender.")
    return values


CONNECTORS: dict[str, Connector] = {
    c.code: c
    for c in (
        Connector(
            "gmail",
            "Gmail",
            "email",
            "Find emails in one mailbox.",
            _gmail_who,
            (Action("messages", "Find emails", "Words, as in Gmail's search", _gmail_search),),
            "Read the emails of the account you sign in with. It can't send or delete.",
            _google("gmail.readonly"),
        ),
        Connector(
            "outlook",
            "Outlook",
            "email",
            "Find emails in one mailbox.",
            _graph_who,
            (Action("messages", "Find emails", "Words in the email", _outlook_search),),
            "Read the emails of the account you sign in with. It can't send or delete.",
            _microsoft("Mail.Read"),
        ),
        Connector(
            "google_calendar",
            "Google Calendar",
            "calendar",
            "See what is coming up.",
            _calendar_who,
            (Action("events", "Coming events", "Words in the event, or none", _calendar_events),),
            "Read the events of your main calendar. It can't change them.",
            _google("calendar.events.readonly"),
        ),
        Connector(
            "microsoft_calendar",
            "Microsoft Calendar",
            "calendar",
            "See what is coming up in the next 60 days.",
            _graph_who,
            (Action("events", "Coming events", "Words in the title, or none", _graph_events),),
            "Read the events of your calendar. It can't change them.",
            _microsoft("Calendars.Read"),
        ),
        Connector(
            "slack",
            "Slack",
            "chat",
            "Read public channels that Imboni was added to.",
            _slack_who,
            (
                Action("channels", "List channels", "Part of a name, or none", _slack_channels),
                Action("messages", "Latest messages", "The channel's name", _slack_messages),
            ),
            "See public channels, and read those where someone adds the Imboni app.",
            OAuth(
                "slack",
                "https://slack.com/oauth/v2/authorize",
                f"{_SLACK}/oauth.v2.access",
                ("channels:read", "channels:history"),
                pkce=False,
            ),
        ),
        Connector(
            "microsoft_teams",
            "Microsoft Teams",
            "chat",
            "See your latest chats.",
            _graph_who,
            (Action("chats", "Latest chats", "Words in the chat, or none", _teams_chats),),
            "Read the chats of the account you sign in with. It can't write.",
            _microsoft("Chat.Read"),
        ),
        Connector(
            "google_drive",
            "Google Drive",
            "files",
            "Find files by name.",
            _drive_who,
            (Action("files", "Find files", "Part of the name, or none", _drive_files),),
            "See names and links of your files. It can't open or change them.",
            _google("drive.metadata.readonly"),
        ),
        Connector(
            "onedrive",
            "OneDrive",
            "files",
            "Find files by name or content.",
            _graph_who,
            (Action("files", "Find files", "Words, or none", _onedrive_files),),
            "Read your files. Imboni only uses names and links.",
            _microsoft("Files.Read"),
        ),
        Connector(
            "hubspot",
            "HubSpot",
            "sales",
            "Look up contacts and deals.",
            _hubspot_who,
            (
                Action(
                    "contacts",
                    "Find contacts",
                    "A name, email or company, or none",
                    _hubspot("contacts", "firstname", "lastname", "email", "company"),
                ),
                Action(
                    "deals",
                    "Find deals",
                    "Words in the deal, or none",
                    _hubspot("deals", "dealname", "dealstage", "amount", "closedate"),
                ),
            ),
            "What the key allows. Give it read access to contacts and deals only.",
            fields=(Field("key", "Private app access token", _SECRET, secret=True),),
        ),
        Connector(
            "salesforce",
            "Salesforce",
            "sales",
            "Look up opportunities and accounts.",
            _salesforce_who,
            (
                Action(
                    "opportunities",
                    "Find opportunities",
                    "Part of the name, or none",
                    _salesforce(
                        "Opportunity",
                        "Name, StageName, Amount, CloseDate",
                        "LastModifiedDate",
                    ),
                ),
                Action(
                    "accounts",
                    "Find accounts",
                    "Part of the name, or none",
                    _salesforce("Account", "Name, Industry, BillingCountry", "LastModifiedDate"),
                ),
            ),
            "Salesforce has no read-only sign-in. Imboni only reads, but sign in with a user"
            " that can't change records to be sure.",
            OAuth(
                "salesforce",
                "https://login.salesforce.com/services/oauth2/authorize",
                "https://login.salesforce.com/services/oauth2/token",
                ("api", "refresh_token", "openid"),
            ),
        ),
        Connector(
            "quickbooks",
            "QuickBooks Online",
            "accounting",
            "Look up unpaid invoices.",
            _quickbooks_who,
            (
                Action(
                    "invoices",
                    "Unpaid invoices",
                    "A customer's name, or none",
                    _quickbooks_invoices,
                ),
            ),
            "QuickBooks has no read-only sign-in. Imboni only reads.",
            OAuth(
                "quickbooks",
                "https://appcenter.intuit.com/connect/oauth2",
                "https://oauth.platform.intuit.com/oauth2/v1/tokens/bearer",
                ("com.intuit.quickbooks.accounting",),
                basic=True,
                pkce=False,
            ),
        ),
        Connector(
            "xero",
            "Xero",
            "accounting",
            "Look up open invoices.",
            _xero_who,
            (Action("invoices", "Open invoices", "Words, or none", _xero_invoices),),
            "Read invoices of the first company you choose. It can't change them.",
            OAuth(
                "xero",
                "https://login.xero.com/identity/connect/authorize",
                "https://identity.xero.com/connect/token",
                ("offline_access", "accounting.transactions.read"),
                basic=True,
            ),
        ),
        Connector(
            "shopify",
            "Shopify",
            "shop",
            "Look up orders and products.",
            _shop_who,
            (
                Action("orders", "Find orders", "Shopify search words, or none", _shop_orders),
                Action("products", "Find products", "Words in the title, or none", _shop_products),
            ),
            "What your app in Shopify allows. Give it read_orders and read_products only.",
            fields=(
                Field("shop", "Shop address", "For example my-shop.myshopify.com"),
                Field("client_id", "Client ID", "Of an app you made for this shop"),
                Field("client_secret", "Client secret", _SECRET, secret=True),
            ),
            clean=_clean_shop,
            exchange=_shop_token,
        ),
        Connector(
            "stripe",
            "Stripe",
            "accounting",
            "Look up payments and invoices.",
            _stripe_who,
            (
                Action("payments", "Latest payments", "Words or none", _stripe_payments),
                Action(
                    "invoices", "Latest invoices", "A customer's name or none", _stripe_invoices
                ),
            ),
            "What the restricted key allows. Give it read access only.",
            fields=(Field("key", "Restricted key", _SECRET, secret=True),),
            clean=_clean_stripe,
        ),
        Connector(
            "rest_api",
            "Any REST API",
            "other",
            "Read from another system that has a web address and a key.",
            _api_who,
            (Action("get", "Read a path", "The path, such as /orders?status=open", _api_get),),
            "What the key allows. Imboni only sends GET requests, below the address you enter.",
            fields=(
                Field("base_url", "Address", "For example https://api.example.com/v1"),
                Field("test_path", "Path for testing", "For example /status"),
                Field(
                    "header",
                    "Header for the key",
                    "Leave empty for the usual one, Authorization",
                    required=False,
                ),
                Field("key", "Key", _SECRET, secret=True),
            ),
            clean=_clean_api,
        ),
        Connector(
            "resend",
            "Resend",
            "email",
            "Sends Imboni's notifications as emails from your own domain.",
            _resend_who,
            (),
            "Send emails from the address you enter. AI employees can't use it.",
            fields=(
                Field("sender", "Sender", "An address on a domain you verified at Resend"),
                Field("key", "API key", _SECRET, secret=True),
            ),
            clean=_clean_resend,
            send=_resend_send,
            sends_once=True,
        ),
        Connector(
            "gmail_send",
            "Gmail for notifications",
            "email",
            "Sends Imboni's notifications from one Google account.",
            _google_who,
            (),
            "Send emails as the account you sign in with. It can't read any."
            " AI employees can't use it.",
            _google("gmail.send", "userinfo.email"),
            send=_gmail_send,
        ),
        Connector(
            "outlook_send",
            "Outlook for notifications",
            "email",
            "Sends Imboni's notifications from one Microsoft account.",
            _graph_who,
            (),
            "Send emails as the account you sign in with. It can't read any."
            " AI employees can't use it.",
            _microsoft("Mail.Send"),
            send=_outlook_send,
        ),
    )
}
