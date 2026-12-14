"""Messages sent to members."""
import smtplib
from email.message import EmailMessage


class EmailDeliveryError(Exception):
    """Raised when the mail server refuses or cannot be reached."""


def build_email(member: dict, loan: dict) -> EmailMessage:
    """Compose the text telling a member which book is due and when."""
    message = EmailMessage()
    message["To"] = member["email"]
    message["Subject"] = "A book is due soon"
    message.set_content(f"Hello {member['name']}, please bring back {loan['isbn']} by {loan['due']}.")
    return message


def send_due_reminder(member: dict, loan: dict, host: str) -> None:
    """Send the reminder; wrap any mail failure in EmailDeliveryError."""
    try:
        with smtplib.SMTP(host, timeout=10) as server:
            server.send_message(build_email(member, loan))
    except (smtplib.SMTPException, OSError) as error:
        raise EmailDeliveryError("Could not deliver reminder") from error
