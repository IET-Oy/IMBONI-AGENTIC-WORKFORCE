"""What each default department needs to begin with. The company changes all of it."""

from typing import Literal, NamedTuple

Kind = Literal["record", "standing", "period"]
Use = Literal["entries", "activity"]
Frequency = Literal["event", "daily", "weekly", "monthly", "quarterly", "yearly", "custom"]


class Default(NamedTuple):
    code: str
    department: str
    title: str
    reason: str
    kind: Kind
    frequency: Frequency
    register: str | None = None
    use: Use | None = None
    only: tuple[str, str] | None = None
    # Fields of the entry whose values have to stand in the file.
    matches: tuple[str, ...] = ()
    words: tuple[str, ...] = ()
    person: bool = False
    update: tuple[str, str] | None = None
    agent: str | None = None


def _each(
    code: str,
    department: str,
    register: str,
    only: tuple[str, str] | None,
    title: str,
    reason: str,
    matches: tuple[str, ...] = (),
    *,
    person: bool = False,
    update: tuple[str, str] | None = None,
    agent: str | None = None,
) -> Default:
    """A file for every entry of a list, once there is something to prove."""
    return Default(
        code, department, title, reason, "record", "event", register, None, only, matches, (),
        person, update, agent,
    )  # fmt: skip


def _kept(
    code: str, department: str, register: str, every: Frequency, title: str, reason: str
) -> Default:
    """A list that people keep up to date."""
    return Default(code, department, title, reason, "period", every, register, "entries")


def _every(
    code: str,
    department: str,
    every: Frequency,
    title: str,
    reason: str,
    register: str | None = None,
    *,
    person: bool = False,
    agent: str | None = None,
) -> Default:
    """A file for each period. With a list: only if something happened there."""
    return Default(
        code, department, title, reason, "period", every, register,
        "activity" if register else None, person=person, agent=agent,
    )  # fmt: skip


def _standing(
    code: str,
    department: str,
    title: str,
    reason: str,
    every: Frequency = "yearly",
    *,
    person: bool = False,
    agent: str | None = None,
) -> Default:
    return Default(
        code, department, title, reason, "standing", every, person=person, agent=agent
    )  # fmt: skip


REQUIREMENTS = (
    # FINN
    _each(
        "expense_receipt",
        "finance",
        "expenses",
        ("receipt", "Missing"),
        "Receipt for the expense",
        "An expense needs its receipt before it can be checked and booked.",
        ("amount",),
        update=("receipt", "Attached"),
    ),
    _each(
        "expense_claim",
        "finance",
        "expenses",
        ("status", "Questioned"),
        "Supporting document for the expense claim",
        "The claim was questioned, so it needs proof of what it was for.",
        ("amount",),
    ),
    _each(
        "invoice_file",
        "finance",
        "invoices",
        ("status", "Received"),
        "Invoice",
        "The invoice itself is needed to check and book it.",
        ("amount", "invoice_number"),
    ),
    _each(
        "payment_confirmation",
        "finance",
        "invoices",
        ("status", "Paid"),
        "Payment confirmation",
        "A paid invoice needs proof of the payment.",
        ("amount",),
    ),
    _each(
        "credit_note",
        "finance",
        "invoices",
        ("status", "Disputed"),
        "Credit note or supporting document",
        "A disputed invoice needs what the parties agreed on.",
    ),
    _every(
        "bank_statement",
        "finance",
        "monthly",
        "Bank statement",
        "Invoices and payments are compared with the bank account.",
        "invoices",
        person=True,
    ),
    _every(
        "sales_receipts",
        "finance",
        "monthly",
        "Sales receipts",
        "The sales of the month are compared with the invoices.",
        "invoices",
    ),
    # HERA
    _each(
        "employment_contract",
        "hr",
        "employees",
        None,
        "Employment contract",
        "Every employee needs a signed contract on file.",
        person=True,
    ),
    _each(
        "onboarding",
        "hr",
        "employees",
        None,
        "Onboarding information",
        "A good start needs the agreed tasks, equipment and contacts.",
    ),
    _kept(
        "personnel_changes",
        "hr",
        "employees",
        "monthly",
        "Personnel changes",
        "Employee records have to show who joined, left or changed role.",
    ),
    _kept(
        "attendance",
        "hr",
        "leave",
        "monthly",
        "Attendance and leave",
        "Leave and absences have to be complete before payroll.",
    ),
    _every(
        "payroll_inputs",
        "hr",
        "monthly",
        "Approved payroll inputs",
        "Payroll can only use what a person approved.",
        "employees",
        person=True,
    ),
    _standing(
        "performance_reviews",
        "hr",
        "Performance reviews",
        "Reviews show who needs support and who is ready for more.",
        person=True,
    ),
    # ATLAS
    _each(
        "signed_agreement",
        "sales",
        "opportunities",
        ("stage", "Won"),
        "Signed agreement",
        "A won customer needs a signed agreement.",
        ("customer",),
    ),
    _each(
        "sent_quotation",
        "sales",
        "quotations",
        ("status", "Sent"),
        "Quotation as it was sent",
        "The customer holds us to exactly this text.",
        ("customer",),
    ),
    _each(
        "customer_order",
        "sales",
        "quotations",
        ("status", "Accepted"),
        "Customer's order",
        "An accepted quotation needs the customer's order.",
        ("customer",),
    ),
    _kept(
        "enquiries",
        "sales",
        "opportunities",
        "weekly",
        "New enquiries and contacts",
        "Every enquiry has to be in the list, or nobody follows it up.",
    ),
    _every(
        "sale_confirmations",
        "sales",
        "monthly",
        "Payment and delivery confirmations",
        "Sales are only finished once they are delivered and paid.",
        "quotations",
    ),
    # MAYA
    _each(
        "campaign_brief",
        "marketing",
        "campaigns",
        ("status", "Planned"),
        "Campaign brief",
        "A campaign needs an agreed goal, audience and message.",
    ),
    _each(
        "campaign_results",
        "marketing",
        "campaigns",
        ("status", "Ended"),
        "Campaign results",
        "Without results nobody knows whether it was worth it.",
    ),
    _each(
        "approved_content",
        "marketing",
        "content",
        ("status", "Approved"),
        "Approved content",
        "Only the approved version may be published.",
        person=True,
    ),
    _every(
        "marketing_budget",
        "marketing",
        "quarterly",
        "Marketing budget",
        "Campaigns are planned within the agreed budget.",
        "campaigns",
    ),
    _standing(
        "brand_guidelines",
        "marketing",
        "Brand guidelines",
        "All content has to look and sound like the company.",
    ),
    _standing(
        "audience",
        "marketing",
        "Audience information",
        "Messages are written for a known audience.",
    ),
    # AMARA
    _kept(
        "support_tickets",
        "customer_service",
        "cases",
        "weekly",
        "Customer enquiries and support tickets",
        "Every enquiry has to be in the list, or nobody answers it.",
    ),
    _each(
        "complaint",
        "customer_service",
        "cases",
        ("kind", "Complaint"),
        "Complaint as it was received",
        "A complaint is answered by what the customer really wrote.",
    ),
    _every(
        "service_outcomes",
        "customer_service",
        "monthly",
        "Service outcomes",
        "They show whether problems are really solved.",
        "cases",
    ),
    _every(
        "customer_feedback",
        "customer_service",
        "monthly",
        "Customer feedback",
        "Feedback shows what to improve first.",
        "cases",
    ),
    # ORION
    _kept(
        "operations_log",
        "operations",
        "daily_log",
        "weekly",
        "Operational activity",
        "The log has to show what happened in the week.",
    ),
    _each(
        "incident_report",
        "operations",
        "daily_log",
        ("kind", "Disruption"),
        "Incident report",
        "A disruption needs its cause and what was done.",
    ),
    _every(
        "work_completion",
        "operations",
        "weekly",
        "Work completion records",
        "Finished work needs proof.",
        "daily_log",
    ),
    _every(
        "quality_records",
        "operations",
        "monthly",
        "Quality control records",
        "They show whether the work meets the standard.",
        "daily_log",
    ),
    _every(
        "resource_use",
        "operations",
        "monthly",
        "Resource use",
        "People, machines and material are planned with it.",
        "daily_log",
    ),
    _standing(
        "procedures",
        "operations",
        "Standard operating procedures",
        "Work is checked against the agreed way of doing it.",
    ),
    # PULSE
    _each(
        "milestone_evidence",
        "projects",
        "milestones",
        ("status", "Reached"),
        "Milestone evidence",
        "A milestone only counts as reached with proof.",
        ("project",),
    ),
    _kept(
        "project_progress",
        "projects",
        "milestones",
        "weekly",
        "Project progress",
        "Milestones have to show where each project stands.",
    ),
    _kept(
        "project_risks",
        "projects",
        "risks",
        "monthly",
        "Project risks",
        "New and changed risks have to be in the list.",
    ),
    _every(
        "project_costs",
        "projects",
        "monthly",
        "Project expenditure",
        "Spending is compared with the budget.",
        "milestones",
    ),
    _every(
        "project_approvals",
        "projects",
        "quarterly",
        "Project approvals and resources",
        "Projects go on with what was approved for them.",
        "milestones",
        person=True,
    ),
    # MERCURY
    _each(
        "supplier_quotations",
        "supply_chain",
        "purchases",
        ("status", "Comparing"),
        "Supplier quotations",
        "Suppliers can only be compared by their quotations.",
    ),
    _each(
        "purchase_approval",
        "supply_chain",
        "purchases",
        ("status", "Ordered"),
        "Purchase approval",
        "An order needs the approval it was placed with.",
        person=True,
    ),
    _each(
        "delivery_note",
        "supply_chain",
        "purchases",
        ("status", "Delivered"),
        "Delivery note and supplier invoice",
        "What was delivered is compared with the order and the invoice.",
    ),
    _kept(
        "purchase_requests",
        "supply_chain",
        "purchases",
        "monthly",
        "Purchase requests",
        "Every request has to be in the list before something is ordered.",
    ),
    _kept(
        "inventory",
        "supply_chain",
        "stock",
        "monthly",
        "Inventory records",
        "Stock has to be counted for orders to be right.",
    ),
    # ADA
    _each(
        "minutes",
        "administration",
        "meetings",
        None,
        "Minutes of the meeting",
        "Decisions only count if they are written down.",
    ),
    _each(
        "letter",
        "administration",
        "correspondence",
        ("status", "New"),
        "The letter or message",
        "An answer needs what was really written.",
    ),
    _kept(
        "internal_requests",
        "administration",
        "correspondence",
        "monthly",
        "Correspondence and internal requests",
        "What came in has to be in the list, or nobody answers it.",
    ),
    _standing(
        "admin_documents",
        "administration",
        "Approved administrative documents",
        "Everyone has to work with the approved version.",
        "quarterly",
        person=True,
    ),
    # NEXUS and CYRA
    _kept(
        "it_assets",
        "it",
        "technology",
        "quarterly",
        "IT equipment and software list",
        "Updates and licences are planned with this list.",
    ),
    _each(
        "access_request",
        "it",
        "access",
        ("status", "Active"),
        "Approved access request",
        "Every access right needs the approval it was given with.",
        ("person",),
        person=True,
    ),
    _every(
        "backup_evidence",
        "it",
        "monthly",
        "Backup report",
        "A backup only counts if somebody has seen that it worked.",
    ),
    _standing(
        "security_policies",
        "it",
        "Security policies",
        "Security is checked against the company's own rules.",
        person=True,
        agent="cyra",
    ),
    _each(
        "incident_record",
        "it",
        "security",
        ("kind", "Incident"),
        "Security incident record",
        "An incident needs what happened, when and who was affected.",
        agent="cyra",
    ),
    _each(
        "remediation",
        "it",
        "security",
        ("status", "Fixed"),
        "Proof of the fix",
        "A weakness only counts as fixed with proof.",
        person=True,
        agent="cyra",
    ),
    _standing(
        "recovery_test",
        "it",
        "Recovery test result",
        "A backup is only worth something if it can be restored.",
        "quarterly",
        agent="cyra",
    ),
    # JUSTUS
    _each(
        "signed_contract",
        "legal",
        "contracts",
        ("status", "Signed"),
        "Signed contract",
        "The signed version is the one that counts.",
        ("other_party",),
        person=True,
    ),
    _each(
        "compliance_certificate",
        "legal",
        "obligations",
        ("status", "Met"),
        "Compliance certificate or evidence",
        "A duty only counts as met with proof.",
        person=True,
    ),
    _every(
        "legal_notices",
        "legal",
        "quarterly",
        "Regulatory correspondence and legal notices",
        "Deadlines in them can't be missed.",
        "obligations",
    ),
    _standing(
        "policy_updates", "legal", "Company policies", "Policies have to follow the current rules."
    ),
    _standing(
        "insurance",
        "legal",
        "Insurance documents",
        "The company has to know what is insured and until when.",
        person=True,
    ),
    # NOVA
    _each(
        "research_brief",
        "research",
        "experiments",
        ("status", "Planned"),
        "Research brief",
        "An experiment needs an agreed question and method.",
    ),
    _each(
        "research_data",
        "research",
        "experiments",
        ("status", "Concluded"),
        "Research data and experiment record",
        "A conclusion has to be checked against its data.",
    ),
    _every(
        "technical_documents",
        "research",
        "quarterly",
        "Publications and technical documentation",
        "Results have to be written down for others to use.",
        "experiments",
    ),
    # SAGE
    _standing(
        "strategic_objectives",
        "strategy",
        "Strategic objectives",
        "Everything else is measured against them.",
        person=True,
    ),
    _kept(
        "business_performance",
        "strategy",
        "goals",
        "monthly",
        "Business performance data",
        "Goals have to show where the company stands now.",
    ),
    _standing(
        "market_information",
        "strategy",
        "Market information",
        "Advice has to fit today's market.",
        "quarterly",
    ),
    _every(
        "management_decisions",
        "strategy",
        "monthly",
        "Management decisions",
        "Advice has to start from what was decided.",
        "goals",
    ),
    # GRANT
    _standing(
        "eligibility",
        "grants",
        "Company eligibility documents",
        "Every funder asks for them.",
        person=True,
    ),
    _standing(
        "financial_statements",
        "grants",
        "Financial statements",
        "Funders ask for the latest accounts.",
        person=True,
    ),
    _each(
        "funding_requirements",
        "grants",
        "funding",
        ("status", "Preparing"),
        "Funding requirements and project budget",
        "An application has to meet the funder's own rules.",
    ),
    _each(
        "application",
        "grants",
        "funding",
        ("status", "Submitted"),
        "Application as it was submitted",
        "Later reports are compared with it.",
        person=True,
    ),
    _each(
        "funding_evidence",
        "grants",
        "funding",
        ("status", "Granted"),
        "Reporting evidence",
        "A funder wants proof of what the money did.",
    ),
    # APOLLO
    _each(
        "product_requirements",
        "product",
        "roadmap",
        ("status", "Planned"),
        "Product requirements",
        "A feature needs agreed requirements before it is built.",
    ),
    _each(
        "specification",
        "product",
        "roadmap",
        ("status", "Being built"),
        "Specification",
        "What is built is checked against it.",
    ),
    _each(
        "release_notes",
        "product",
        "roadmap",
        ("status", "Launched"),
        "Release notes and quality record",
        "Customers and support need to know what changed.",
    ),
    _kept(
        "roadmap",
        "product",
        "roadmap",
        "quarterly",
        "Product roadmap",
        "The roadmap has to show what is planned now.",
    ),
    _every(
        "product_feedback",
        "product",
        "quarterly",
        "Customer feedback on the product",
        "It decides what is built next.",
        "roadmap",
    ),
    # TITAN
    _each(
        "equipment_details",
        "facilities",
        "assets",
        None,
        "Equipment details",
        "Maintenance needs the manual, the warranty or the purchase document.",
    ),
    _each(
        "maintenance_record",
        "facilities",
        "maintenance",
        ("status", "Done"),
        "Maintenance record",
        "Work on equipment needs proof.",
    ),
    _kept(
        "asset_register",
        "facilities",
        "assets",
        "quarterly",
        "Asset register",
        "The list has to show what the company has now.",
    ),
    _standing(
        "inspection",
        "facilities",
        "Facility inspection",
        "Safety problems are found by looking.",
        "quarterly",
    ),
    _standing(
        "service_contracts",
        "facilities",
        "Service contracts",
        "They say who comes when something breaks.",
    ),
)
