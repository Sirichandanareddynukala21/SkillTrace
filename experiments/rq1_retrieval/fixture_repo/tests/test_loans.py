from datetime import date

from library.inventory import CopyTracker
from library.loans import checkout_book, return_book


def make_member():
    member = {"id": 1, "active_loans": [], "roles": []}
    return member


def test_checkout_takes_a_copy():
    shelf = CopyTracker()
    shelf.add_title("111", 1)
    checkout_book(make_member(), "111", shelf, [], date(2026, 1, 1))
    assert shelf.available_copies("111") == 0


def test_late_return_adds_a_charge():
    shelf = CopyTracker()
    shelf.add_title("111", 1)
    member, ledger = make_member(), []
    loan = checkout_book(member, "111", shelf, ledger, date(2026, 1, 1))
    fee = return_book(member, loan, shelf, ledger, date(2026, 3, 1))
    assert fee == 1000 and len(ledger) == 1
