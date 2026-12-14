"""Money owed for late returns."""
from datetime import date

DAILY_RATE_CENTS = 25
MAX_FEE_CENTS = 1000
GRACE_DAYS = 2


def calculate_late_fee(due: date, returned: date) -> int:
    """Charge per day after the grace period, never more than the cap."""
    days_late = (returned - due).days - GRACE_DAYS
    if days_late <= 0:
        return 0
    return min(days_late * DAILY_RATE_CENTS, MAX_FEE_CENTS)


def outstanding_balance(ledger: list[dict], member_id: int) -> int:
    """Add up every unpaid charge for one member."""
    unpaid = [entry["cents"] for entry in ledger if entry["member_id"] == member_id and not entry["paid"]]
    return sum(unpaid)


def waive_fine(ledger: list[dict], entry_id: int, staff_member: dict) -> None:
    """A librarian can cancel a charge; the entry is kept and marked as forgiven."""
    if "librarian" not in staff_member.get("roles", []):
        raise PermissionError("Only a librarian can cancel a charge")
    for entry in ledger:
        if entry["id"] == entry_id:
            entry["paid"] = True
            entry["note"] = "forgiven"
