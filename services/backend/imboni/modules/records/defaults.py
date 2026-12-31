"""The records each default department starts with. Empty lists: a company fills them itself."""

from typing import NamedTuple

from imboni.modules.records.fields import Field, Kind


class DefaultRegister(NamedTuple):
    code: str
    department: str
    name: str
    description: str
    fields: tuple[Field, ...]
    # Whether everyone in the company who may see records sees it, or only the department.
    shared: bool = False


def _field(name: str, kind: Kind = "text", required: bool = False) -> Field:
    return Field(key=Field.key_of(name), name=name, kind=kind, required=required)


def _choice(name: str, *options: str) -> Field:
    return Field(key=Field.key_of(name), name=name, kind="choice", options=list(options))


_MONEY = (_field("Amount", "number"), _field("Currency"))
_OWNER = _field("Owner")
_NOTES = _field("Notes")

REGISTERS = (
    DefaultRegister(
        "invoices",
        "finance",
        "Invoices and bills",
        "What customers owe the company and what it owes suppliers.",
        (
            _choice("Direction", "To a customer", "From a supplier"),
            _field("Other party", required=True),
            _field("Invoice number"),
            *_MONEY,
            _field("Issued on", "date"),
            _field("Due on", "date"),
            _choice("Status", "Received", "Matched", "Approved", "Paid", "Overdue", "Disputed"),
            _field("Missing documents"),
        ),
    ),
    DefaultRegister(
        "expenses",
        "finance",
        "Expenses",
        "Claims with their receipt and the result of the check.",
        (
            _field("Claimed by", required=True),
            *_MONEY,
            _field("Spent on", "date"),
            _field("Purpose"),
            _choice("Receipt", "Attached", "Missing"),
            _choice("Status", "To check", "Verified", "Questioned", "Refunded", "Refused"),
        ),
    ),
    DefaultRegister(
        "employees",
        "hr",
        "Employee records",
        "Who works here, in what role and since when.",
        (
            _field("Role", required=True),
            _field("Team"),
            _field("Started on", "date"),
            _field("Probation ends", "date"),
            _choice("Contract", "Permanent", "Fixed term", "Contractor", "Intern"),
            _field("Next review", "date"),
            _field("Missing documents"),
        ),
    ),
    DefaultRegister(
        "candidates",
        "hr",
        "Recruitment",
        "Applicants for open roles. A person decides at every stage.",
        (
            _field("Role", required=True),
            _choice("Stage", "Applied", "Interview", "Reference check", "Offer", "Hired", "Closed"),
            _field("Next step"),
            _field("Next step on", "date"),
            _field("Decided by"),
        ),
    ),
    DefaultRegister(
        "leave",
        "hr",
        "Leave and attendance",
        "Requested and approved time away.",
        (
            _field("Employee", required=True),
            _choice("Kind", "Holiday", "Sick leave", "Parental leave", "Unpaid", "Other"),
            _field("From", "date"),
            _field("To", "date"),
            _choice("Status", "Requested", "Approved", "Refused", "Cancelled"),
        ),
    ),
    DefaultRegister(
        "opportunities",
        "sales",
        "Leads and opportunities",
        "The sales pipeline, from first contact to the result.",
        (
            _field("Customer", required=True),
            _field("Source"),
            _choice("Stage", "Lead", "Qualified", "Proposal", "Negotiation", "Won", "Lost"),
            *_MONEY,
            _field("Chance in percent", "number"),
            _field("Next step"),
            _field("Next step on", "date"),
            _OWNER,
        ),
    ),
    DefaultRegister(
        "quotations",
        "sales",
        "Quotations and proposals",
        "What was offered, to whom and until when.",
        (
            _field("Customer", required=True),
            *_MONEY,
            _field("Valid until", "date"),
            _choice("Status", "Draft", "To approve", "Sent", "Accepted", "Declined", "Expired"),
        ),
    ),
    DefaultRegister(
        "campaigns",
        "marketing",
        "Campaigns",
        "Each campaign with its goal, budget and measured result.",
        (
            _field("Goal", required=True),
            _field("Audience"),
            _field("Channel"),
            _field("Starts on", "date"),
            _field("Ends on", "date"),
            _field("Budget", "number"),
            _field("Result"),
            _choice("Status", "Idea", "Planned", "Running", "Ended", "Measured"),
        ),
        shared=True,
    ),
    DefaultRegister(
        "content",
        "marketing",
        "Content calendar",
        "What will be published, where and when.",
        (
            _field("Channel"),
            _field("Publish on", "date"),
            _OWNER,
            _choice("Status", "Idea", "Draft", "To approve", "Approved", "Published"),
        ),
        shared=True,
    ),
    DefaultRegister(
        "cases",
        "customer_service",
        "Support cases",
        "Questions and complaints, with their cause and solution.",
        (
            _field("Customer", required=True),
            _choice("Kind", "Question", "Problem", "Complaint", "Feedback"),
            _choice("Urgency", "Low", "Normal", "High", "Urgent"),
            _field("Received on", "date"),
            _field("Cause"),
            _field("Solution"),
            _choice(
                "Status", "New", "Working on it", "Waiting for customer", "Escalated", "Solved"
            ),
        ),
    ),
    DefaultRegister(
        "daily_log",
        "operations",
        "Operations log",
        "Daily activity, disruptions and quality findings.",
        (
            _field("Happened on", "date", required=True),
            _choice("Kind", "Activity", "Disruption", "Quality finding", "Improvement"),
            _field("Affected"),
            _field("Cause"),
            _field("Action"),
            _OWNER,
            _choice("Status", "Open", "Being solved", "Closed"),
        ),
        shared=True,
    ),
    DefaultRegister(
        "milestones",
        "projects",
        "Milestones",
        "What each project has to reach, and when.",
        (
            _field("Project", required=True),
            _field("Planned for", "date"),
            _field("Expected on", "date"),
            _field("Reached on", "date"),
            _OWNER,
            _choice("Status", "Planned", "On track", "At risk", "Late", "Reached"),
        ),
        shared=True,
    ),
    DefaultRegister(
        "risks",
        "projects",
        "Project risks",
        "What could go wrong, who handles it and what happens next.",
        (
            _field("Project", required=True),
            _choice("Likelihood", "Low", "Medium", "High"),
            _choice("Impact", "Low", "Medium", "High"),
            _OWNER,
            _field("Next step"),
            _choice("Status", "Open", "Being reduced", "Happened", "Closed"),
        ),
        shared=True,
    ),
    DefaultRegister(
        "purchases",
        "supply_chain",
        "Purchase requests and orders",
        "From the request to the delivery.",
        (
            _field("Requested by", required=True),
            _field("Supplier"),
            _field("Quantity", "number"),
            *_MONEY,
            _field("Needed by", "date"),
            _field("Expected on", "date"),
            _field("Delivered on", "date"),
            _choice(
                "Status", "Requested", "Comparing", "To approve", "Ordered", "Delivered", "Late"
            ),
        ),
        shared=True,
    ),
    DefaultRegister(
        "suppliers",
        "supply_chain",
        "Suppliers",
        "Who the company buys from and how well they deliver.",
        (
            _field("Supplies", required=True),
            _field("Contact"),
            _field("Terms"),
            _field("Last reviewed", "date"),
            _choice("Rating", "Preferred", "Approved", "On watch", "Not used"),
            _NOTES,
        ),
    ),
    DefaultRegister(
        "stock",
        "supply_chain",
        "Stock",
        "What is in stock and when to order again.",
        (
            _field("In stock", "number", required=True),
            _field("Order again below", "number"),
            _field("Unit"),
            _field("Place"),
            _field("Counted on", "date"),
        ),
        shared=True,
    ),
    DefaultRegister(
        "meetings",
        "administration",
        "Meetings and actions",
        "Decisions and actions, each with an owner and a date.",
        (
            _field("Held on", "date", required=True),
            _field("Took part"),
            _field("Decisions"),
            _field("Actions"),
            _field("Minutes shared on", "date"),
        ),
    ),
    DefaultRegister(
        "correspondence",
        "administration",
        "Correspondence",
        "Letters and official messages that need an answer or a place in the archive.",
        (
            _field("From or to", required=True),
            _choice("Direction", "Received", "Sent"),
            _field("Dated", "date"),
            _field("Answer by", "date"),
            _choice("Status", "New", "Being answered", "Answered", "Filed"),
        ),
    ),
    DefaultRegister(
        "technology",
        "it",
        "Software and equipment",
        "What the company uses, who looks after it and when it has to be renewed.",
        (
            _choice("Kind", "Software", "Computer", "Phone", "Network", "Server", "Other"),
            _field("Used by"),
            _field("Version"),
            _field("Renew by", "date"),
            _OWNER,
            _choice("Status", "In use", "To update", "To replace", "Retired"),
        ),
    ),
    DefaultRegister(
        "access",
        "it",
        "Access rights",
        "Who may use which system, and when that was last checked. Never write a password here.",
        (
            _field("Person", required=True),
            _field("System", required=True),
            _field("Level"),
            _field("Given on", "date"),
            _field("Checked on", "date"),
            _choice("Status", "Active", "To review", "To remove", "Removed"),
        ),
    ),
    DefaultRegister(
        "security",
        "it",
        "Security findings",
        "Weaknesses and incidents, by likely harm, with the suggested fix.",
        (
            _field("System", required=True),
            _choice("Kind", "Weakness", "Incident", "Policy gap"),
            _choice("Harm", "Low", "Medium", "High", "Critical"),
            _field("Found on", "date"),
            _field("Suggested fix"),
            _field("Approved by"),
            _choice("Status", "New", "Confirmed", "Fix approved", "Fixed", "Accepted"),
        ),
    ),
    DefaultRegister(
        "contracts",
        "legal",
        "Contracts",
        "Agreements with their value, dates and open points.",
        (
            _field("Other party", required=True),
            _field("Value", "number"),
            _field("Currency"),
            _field("Signed on", "date"),
            _field("Ends on", "date"),
            _field("Notice by", "date"),
            _choice("Risk", "Low", "Medium", "High"),
            _choice("Status", "Draft", "In review", "With legal adviser", "Signed", "Ended"),
        ),
    ),
    DefaultRegister(
        "obligations",
        "legal",
        "Compliance duties",
        "Rules the company has to follow, and the evidence that it does.",
        (
            _field("Rule", required=True),
            _field("Country"),
            _field("Due on", "date"),
            _field("Evidence"),
            _OWNER,
            _choice("Status", "To check", "Met", "At risk", "Not met"),
        ),
    ),
    DefaultRegister(
        "experiments",
        "research",
        "Research and experiments",
        "Questions, how they were tested and what was learned.",
        (
            _field("Question", required=True),
            _field("Method"),
            _field("Started on", "date"),
            _field("Conclusion"),
            _field("Sources"),
            _choice("Status", "Idea", "Planned", "Running", "Concluded", "Stopped"),
        ),
    ),
    DefaultRegister(
        "goals",
        "strategy",
        "Strategic goals",
        "Where the company wants to be, and how far it is.",
        (
            _field("Measured by", required=True),
            _field("Target"),
            _field("Now"),
            _field("Source"),
            _field("Reviewed on", "date"),
            _choice("Status", "On track", "Behind", "Reached", "Dropped"),
        ),
        shared=True,
    ),
    DefaultRegister(
        "funding",
        "grants",
        "Funding calls and applications",
        "Calls that may fit, their deadline and where each application stands.",
        (
            _field("Funder", required=True),
            *_MONEY,
            _field("Deadline", "date"),
            _choice("Eligible", "To check", "Yes", "No"),
            _field("Missing documents"),
            _field("Next report", "date"),
            _choice(
                "Status", "Found", "Preparing", "To approve", "Submitted", "Granted", "Declined"
            ),
        ),
    ),
    DefaultRegister(
        "roadmap",
        "product",
        "Product roadmap",
        "Requirements and features, with the evidence behind them.",
        (
            _field("Customer problem", required=True),
            _field("Evidence"),
            _choice("Value", "Low", "Medium", "High"),
            _choice("Effort", "Low", "Medium", "High"),
            _field("Planned for", "date"),
            _choice("Status", "Idea", "Planned", "Being built", "Launched", "Not now"),
        ),
        shared=True,
    ),
    DefaultRegister(
        "assets",
        "facilities",
        "Asset register",
        "What the company owns, where it is and in what state.",
        (
            _choice("Kind", "Building", "Vehicle", "Machine", "Furniture", "Other"),
            _field("Place", required=True),
            _field("Serial number"),
            _field("Bought on", "date"),
            _field("Value", "number"),
            _field("Currency"),
            _choice("Condition", "Good", "Needs work", "Unsafe", "Retired"),
        ),
    ),
    DefaultRegister(
        "maintenance",
        "facilities",
        "Maintenance and repairs",
        "Planned maintenance, faults and safety issues until they are done.",
        (
            _field("Asset", required=True),
            _choice("Kind", "Planned", "Repair", "Safety"),
            _field("Due on", "date"),
            _field("Done on", "date"),
            _field("Done by"),
            _field("Cost", "number"),
            _choice("Status", "Planned", "Reported", "To approve", "Being done", "Done"),
        ),
    ),
)
