"""The default departments. Starting points only. The AI employees are in default_agents.py.

A company gets its own copy, so changing this file never changes a company's records.
"""

import re
from dataclasses import dataclass
from typing import Literal

from imboni.modules.workforce.catalogue import KpiPeriod
from imboni.modules.workforce.profile import Kpi

Goal = tuple[str, str, KpiPeriod]


def kpi(goal: Goal) -> Kpi:
    """A target that is a plain number becomes one that results can be compared with."""
    name, target, period = goal
    if name == "Work delivered on time":
        return Kpi(name=name, goal=95, period=period, measure="on_time_rate")
    if name == "Work accepted the first time":
        return Kpi(name=name, goal=85, period=period, measure="first_time_rate")
    if share := re.fullmatch(r"(Below )?([\d.]+)%", target):
        way: Literal["at_least", "at_most"] = "at_most" if share[1] else "at_least"
        return Kpi(name=name, goal=float(share[2]), unit="%", direction=way, period=period)
    if days := re.fullmatch(r"(\d+) days or less", target):
        return Kpi(name=name, goal=float(days[1]), unit="days", direction="at_most", period=period)
    return Kpi(name=name, target=target, period=period)


@dataclass(frozen=True)
class DefaultDepartment:
    code: str
    name: str
    description: str
    objectives: tuple[str, ...]
    kpis: tuple[Goal, ...]
    procedure: tuple[str, str]


DEPARTMENTS = (
    DefaultDepartment(
        "finance",
        "Finance & Accounting",
        "Keeps the accounts accurate, manages cash and explains the company's financial position.",
        ("Close the books on time", "Keep cash flow visible", "Meet tax and reporting deadlines"),
        (
            ("Month-end close", "Within 5 working days", "monthly"),
            ("Overdue customer invoices", "Below 10% of the total", "monthly"),
            ("Budget variance explained", "Every variance above 5%", "monthly"),
        ),
        (
            "Paying a supplier",
            "1. Match the invoice to the order and the delivery.\n2. Check the bank details against"
            " the supplier record.\n3. Ask the budget holder to approve.\n4. Pay on the due date"
            " and file the receipt.",
        ),
    ),
    DefaultDepartment(
        "hr",
        "Human Resources",
        "Finds, supports and develops people, and keeps employment practices fair.",
        (
            "Fill open roles with good people",
            "Give every new starter a solid start",
            "Keep people records accurate and private",
        ),
        (
            ("Time to fill a role", "45 days or less", "quarterly"),
            ("New starters with a completed onboarding plan", "100%", "monthly"),
            ("Voluntary staff turnover", "Below 10%", "yearly"),
        ),
        (
            "Welcoming a new employee",
            "1. Send the signed contract and start details.\n2. Prepare accounts and equipment.\n"
            "3. Plan the first week with the manager.\n4. Check in after 30, 60 and 90 days.",
        ),
    ),
    DefaultDepartment(
        "sales",
        "Sales & Business Development",
        "Finds new customers, looks after opportunities and grows revenue.",
        ("Build a healthy pipeline", "Turn qualified leads into customers", "Open new markets"),
        (
            ("Pipeline compared with target", "3 times the quarterly target", "monthly"),
            ("Leads answered within one working day", "95%", "weekly"),
            ("Win rate on qualified opportunities", "25%", "quarterly"),
        ),
        (
            "Handling a new lead",
            "1. Check who they are and what they need.\n2. Record the lead and its source.\n"
            "3. Reply within one working day.\n4. Agree a next step with a date.",
        ),
    ),
    DefaultDepartment(
        "marketing",
        "Marketing & Communications",
        "Builds the brand, creates demand and speaks for the company.",
        (
            "Make the brand easy to recognise",
            "Bring in qualified interest",
            "Publish accurate, useful content",
        ),
        (
            ("Qualified leads from marketing", "Agree a target with Sales", "monthly"),
            ("Planned content published on time", "90%", "monthly"),
            ("Campaigns with measured results", "100%", "quarterly"),
        ),
        (
            "Publishing content",
            "1. Write a brief with the audience and goal.\n2. Draft and check every fact.\n"
            "3. Get approval from the content owner.\n4. Publish, then review results after 30"
            " days.",
        ),
    ),
    DefaultDepartment(
        "customer_service",
        "Customer Service",
        "Helps customers quickly and turns their feedback into improvements.",
        ("Resolve questions at first contact", "Keep customers informed", "Learn from complaints"),
        (
            ("First reply time", "Under 4 working hours", "weekly"),
            ("Solved at first contact", "70%", "monthly"),
            ("Customer satisfaction", "90% positive", "monthly"),
        ),
        (
            "Handling a complaint",
            "1. Thank the customer and confirm the problem.\n2. Check the order or account.\n"
            "3. Offer a solution within policy, or escalate.\n4. Record the cause and follow up.",
        ),
    ),
    DefaultDepartment(
        "operations",
        "Operations",
        "Keeps daily work running smoothly and improves how things are done.",
        ("Deliver on time and to standard", "Remove bottlenecks", "Keep procedures current"),
        (
            ("Work delivered on time", "95%", "weekly"),
            ("Repeat incidents", "Falling each quarter", "quarterly"),
            ("Procedures reviewed", "Each one yearly", "yearly"),
        ),
        (
            "Handling a disruption",
            "1. Record what stopped and who is affected.\n2. Name one person in charge.\n"
            "3. Restore service and tell those affected.\n4. Review the cause within a week.",
        ),
    ),
    DefaultDepartment(
        "projects",
        "Project Management",
        "Plans projects, follows progress and makes risks visible early.",
        ("Deliver projects as agreed", "Show progress honestly", "Deal with risks early"),
        (
            ("Milestones met", "90%", "monthly"),
            ("Projects within budget", "90%", "quarterly"),
            ("Open risks with an owner", "100%", "weekly"),
        ),
        (
            "Starting a project",
            "1. Agree the goal, scope, budget and owner.\n2. Set milestones and dates.\n"
            "3. List risks and who handles each.\n4. Hold a kick-off and publish the plan.",
        ),
    ),
    DefaultDepartment(
        "supply_chain",
        "Supply Chain & Procurement",
        "Buys well, manages suppliers and keeps goods moving.",
        ("Get good value", "Avoid shortages", "Work with reliable suppliers"),
        (
            ("Supplier deliveries on time", "95%", "monthly"),
            ("Purchases with a comparison of offers", "All above the agreed limit", "monthly"),
            ("Stock-outs of key items", "None", "monthly"),
        ),
        (
            "Choosing a supplier",
            "1. Write down what is needed and by when.\n2. Ask at least three suppliers.\n"
            "3. Compare price, quality, risk and terms.\n4. Get approval, then place the order.",
        ),
    ),
    DefaultDepartment(
        "administration",
        "Administration",
        "Keeps calendars, records, correspondence and the office in order.",
        ("Keep records easy to find", "Answer internal requests quickly", "Run meetings well"),
        (
            ("Requests answered within one working day", "95%", "weekly"),
            ("Meeting notes shared within a day", "100%", "weekly"),
            ("Records filed correctly", "98%", "monthly"),
        ),
        (
            "Organising a meeting",
            "1. Confirm the purpose and who must attend.\n2. Send the agenda two days before.\n"
            "3. Record decisions and actions.\n4. Share notes within a day.",
        ),
    ),
    DefaultDepartment(
        "it",
        "IT & Technology",
        "Runs the systems people rely on and protects the company's data.",
        ("Keep systems available", "Fix problems quickly", "Protect data and accounts"),
        (
            ("Availability of key systems", "99.5%", "monthly"),
            ("Urgent requests started within an hour", "95%", "weekly"),
            ("Critical updates installed", "Within 14 days", "monthly"),
        ),
        (
            "Changing a live system",
            "1. Describe the change, risk and way back.\n2. Test it outside the live system.\n"
            "3. Get approval and agree a time.\n4. Make the change, check it and record it.",
        ),
    ),
    DefaultDepartment(
        "legal",
        "Legal & Compliance",
        "Reviews commitments, follows the rules that apply and reduces legal risk.",
        (
            "Review contracts before signing",
            "Know which rules apply",
            "Keep evidence of compliance",
        ),
        (
            ("Contracts reviewed within 5 working days", "95%", "monthly"),
            ("Compliance deadlines met", "100%", "quarterly"),
            ("Contracts with a known renewal date", "100%", "quarterly"),
        ),
        (
            "Reviewing a contract",
            "1. Identify the parties, value and end date.\n2. Compare it with company standards.\n"
            "3. List risks and suggested changes.\n4. A qualified person decides before signing.",
        ),
    ),
    DefaultDepartment(
        "research",
        "Research & Development",
        "Explores ideas, tests them and turns the good ones into something useful.",
        ("Test ideas quickly and cheaply", "Record what is learned", "Feed the product roadmap"),
        (
            ("Experiments with a written conclusion", "100%", "monthly"),
            ("Ideas moved to development", "Agree a target yearly", "quarterly"),
            ("Time from idea to first test", "30 days or less", "quarterly"),
        ),
        (
            "Running an experiment",
            "1. Write the question and what would prove you wrong.\n2. Set a time and cost limit.\n"
            "3. Run it and keep the raw results.\n4. Record the conclusion and the next step.",
        ),
    ),
    DefaultDepartment(
        "strategy",
        "Strategy & Business Intelligence",
        "Turns data and market knowledge into choices for the leadership.",
        ("Give leaders reliable figures", "Track progress on the strategy", "Spot changes early"),
        (
            ("Management reports on time", "100%", "monthly"),
            ("Figures traceable to a source", "100%", "monthly"),
            ("Strategic goals reviewed", "All of them", "quarterly"),
        ),
        (
            "Preparing a management report",
            "1. Agree the questions it must answer.\n2. Collect figures and note each source.\n"
            "3. Check anything unusual.\n4. Lead with the conclusion and the decision needed.",
        ),
    ),
    DefaultDepartment(
        "grants",
        "Grants & Funding",
        "Finds funding, prepares applications and reports to funders.",
        ("Find funding that fits", "Submit strong applications on time", "Keep funders informed"),
        (
            ("Applications submitted before the deadline", "100%", "quarterly"),
            ("Application success rate", "30%", "yearly"),
            ("Funder reports on time", "100%", "quarterly"),
        ),
        (
            "Applying for a grant",
            "1. Check every eligibility rule.\n2. Decide whether it is worth applying.\n"
            "3. Draft, budget and collect evidence.\n4. Get approval and submit two days early.",
        ),
    ),
    DefaultDepartment(
        "product",
        "Product & Service Management",
        "Decides what to build and improve, based on what customers need.",
        ("Solve real customer problems", "Keep a clear roadmap", "Launch well"),
        (
            ("Roadmap items linked to customer evidence", "100%", "quarterly"),
            ("Launches meeting their goal", "70%", "quarterly"),
            ("Customer feedback reviewed", "On time", "weekly"),
        ),
        (
            "Adding something to the roadmap",
            "1. Describe the customer problem and evidence.\n2. Estimate value and effort.\n"
            "3. Compare it with what is already planned.\n4. Record the decision and the reason.",
        ),
    ),
    DefaultDepartment(
        "facilities",
        "Facilities & Asset Management",
        "Looks after buildings, equipment and vehicles so they stay safe and useful.",
        ("Keep workplaces safe", "Maintain assets before they fail", "Know what the company owns"),
        (
            ("Planned maintenance done on time", "95%", "monthly"),
            ("Assets with a current record", "98%", "quarterly"),
            ("Safety issues closed within 7 days", "100%", "monthly"),
        ),
        (
            "Reporting a fault",
            "1. Record the place, asset and risk.\n2. Make it safe first.\n"
            "3. Assign the repair with a date.\n4. Check the work and update the asset record.",
        ),
    ),
)
