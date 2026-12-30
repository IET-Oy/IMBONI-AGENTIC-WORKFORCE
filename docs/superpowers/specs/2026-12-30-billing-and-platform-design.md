# Billing and platform administration: design

Status: built (prompt 8). See `docs/status.md` for what works.

## Intent

Imboni must be able to sell itself: a price, a trial, an order, an invoice, a payment, and an end.
Each company sees what it uses and pays. IET sees all companies, without seeing their content.

Non-goals: working out which tax applies, collecting debts, and support by ticket or chat.

## Approaches considered

**Who keeps the subscription.** (a) A provider's own subscriptions: less to build, but the product then depends on
one provider, and customers who pay by bank transfer don't fit. (b) *Chosen:* Imboni keeps plans,
periods and invoices; a provider only collects one invoice at a time. The cost: no automatic card
charging yet.

**When a plan starts.** (a) At the order, trusting the customer to pay. (b) *Chosen:* when the
invoice is paid. Nothing has to be taken back.

**Moving down.** (a) At once, with money back. (b) *Chosen:* at the end of the paid period. No
refunds are needed. Limits then stop additions; nothing is deleted.

**What an unpaid company can do.** (a) Lock it out. (b) *Chosen:* read-only, with billing open. An
administrator has to switch automatic suspension on, so nobody is suspended by surprise.

**Support access.** (a) Administrators may look, with a log. (b) *Chosen:* an owner allows it, for
a limited time, and only names and errors of failed work are shown.

## Rules

- The database works out every amount. The browser sends a plan and an interval, never a price.
- An invoice never changes after it is written. It holds copies of the seller, customer and tax.
- A message from the payment service is only a hint. The payment is checked with the service itself, and counted once.
- A wrong amount, a wrong currency or a second payment is listed, never applied.
- An open renewal invoice is paid or cancelled before another order.
- A subscription without a period is managed by hand and gets no invoices, such as IET Oy's own.
- Amounts in different currencies are never added up.
- Billing needs the permission `billing.manage`.

## Still open

Real prices and tax rates, a Flutterwave account, automatic card charging, credit notes and invoice emails.

The provider was Stripe at first. The product owner chose Flutterwave on 30 December 2026.
