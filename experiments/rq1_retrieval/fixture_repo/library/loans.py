"""Borrowing and bringing back books."""
from datetime import date, timedelta

from library.fines import calculate_late_fee, outstanding_balance
from library.inventory import CopyTracker

LOAN_DAYS = 21
MAX_ACTIVE_LOANS = 5
MAX_RENEWALS = 2
BLOCKING_BALANCE_CENTS = 500


class LoanLimitExceeded(Exception):
    """Raised when a member already holds the most books allowed."""


def checkout_book(member: dict, isbn: str, shelf: CopyTracker, ledger: list[dict], today: date) -> dict:
    """Lend one copy, unless the member holds too many books or owes too much."""
    if len(member["active_loans"]) >= MAX_ACTIVE_LOANS:
        raise LoanLimitExceeded(member["id"])
    if outstanding_balance(ledger, member["id"]) > BLOCKING_BALANCE_CENTS:
        raise PermissionError("Pay what you owe before borrowing again")
    shelf.reserve_copy(isbn)
    loan = {"isbn": isbn, "due": today + timedelta(days=LOAN_DAYS), "renewals": 0}
    member["active_loans"].append(loan)
    return loan


def return_book(member: dict, loan: dict, shelf: CopyTracker, ledger: list[dict], today: date) -> int:
    """Put the copy back on the shelf and record a charge if it came back late."""
    member["active_loans"].remove(loan)
    shelf.release_copy(loan["isbn"])
    fee = calculate_late_fee(loan["due"], today)
    if fee:
        ledger.append({"id": len(ledger) + 1, "member_id": member["id"], "cents": fee, "paid": False})
    return fee


def renew_loan(loan: dict, today: date) -> dict:
    """Push the due date out again, at most twice."""
    if loan["renewals"] >= MAX_RENEWALS:
        raise PermissionError("This loan cannot be extended again")
    loan["due"] = today + timedelta(days=LOAN_DAYS)
    loan["renewals"] += 1
    return loan
