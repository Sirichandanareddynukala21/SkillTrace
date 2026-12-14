"""Invitation emails, sent through Resend. The only module that talks to the email provider."""
import html
import logging
import uuid

import httpx

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.logging import log_event, redact

RESEND_URL = "https://api.resend.com/emails"
TIMEOUT_S = 10


class EmailError(AppError):
    code = "email_failed"


def _client() -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT_S)


def interview_link(assignment_id: uuid.UUID) -> str:
    """The candidate's existing interview page. Carries no token: the candidate signs in as usual."""
    return f"{get_settings().app_base_url.rstrip('/')}/interviews/{assignment_id}"


def invitation(assessment_title: str, evaluator_name: str, link: str) -> tuple[str, str, str]:
    """(subject, html, plain text) of the invitation."""
    subject = f"SkillTrace interview invitation: {assessment_title}"
    text = (
        "SkillTrace\n\nInterview Invitation\n\n"
        f"You have been invited to complete:\n{assessment_title}\n\n"
        f"Sent by:\n{evaluator_name}\n\n"
        f"Open Interview: {link}\n\n"
        "Your interview timer starts only when you press Start.\n\n"
        "If you were not expecting this invitation, you can ignore this email.\n"
    )
    title, sender, href = html.escape(assessment_title), html.escape(evaluator_name), html.escape(link, quote=True)
    body = f"""<div style="font-family:system-ui,sans-serif;max-width:520px;margin:0 auto;padding:24px;color:#1e2933">
  <p style="font-size:18px;font-weight:bold;margin:0">SkillTrace</p>
  <h1 style="font-size:24px;margin:24px 0 16px">Interview Invitation</h1>
  <p style="margin:0;color:#66737f">You have been invited to complete:</p>
  <p style="font-size:18px;font-weight:bold;margin:4px 0 16px">{title}</p>
  <p style="margin:0;color:#66737f">Sent by:</p>
  <p style="margin:4px 0 24px">{sender}</p>
  <p><a href="{href}" style="display:inline-block;background:#1e2933;color:#ffffff;text-decoration:none;font-weight:bold;padding:12px 24px;border-radius:999px">Open Interview</a></p>
  <p style="margin:24px 0 8px">Your interview timer starts only when you press Start.</p>
  <p style="margin:0;color:#66737f">If you were not expecting this invitation, you can ignore this email.</p>
</div>"""
    return subject, body, text


def send(to: str, subject: str, html_body: str, text_body: str) -> None:
    """Send one email. Raises EmailError with a reason the evaluator can read; never includes the key."""
    settings = get_settings()
    if not settings.resend_api_key or not settings.email_from:
        raise EmailError("email is not set up on this server (RESEND_API_KEY and EMAIL_FROM are needed)")
    try:
        with _client() as client:
            response = client.post(RESEND_URL, headers={"Authorization": f"Bearer {settings.resend_api_key}"},
                                   json={"from": settings.email_from, "to": [to], "subject": subject,
                                         "html": html_body, "text": text_body})
    except httpx.HTTPError as failure:
        raise EmailError("the email service could not be reached",
                         diagnostics={"error": type(failure).__name__}) from None
    if response.status_code >= 300:
        try:
            reason = redact(str(response.json().get("message", "")))[:200]  # shown to the evaluator
        except ValueError:
            reason = ""
        raise EmailError(f"the email service refused it ({reason or f'status {response.status_code}'})",
                         diagnostics={"status": response.status_code})


def send_invitation(to: str, assessment_title: str, evaluator_name: str, assignment_id: uuid.UUID) -> str | None:
    """Email the invitation. Returns None when sent, else why not. Never raises: the assignment stands either way."""
    try:
        send(to, *invitation(assessment_title, evaluator_name, interview_link(assignment_id)))
    except EmailError as failure:
        log_event("invitation_email_failed", logging.WARNING, assignment_id=assignment_id, **failure.diagnostics)
        return failure.detail
    log_event("invitation_email_sent", assignment_id=assignment_id)
    return None
