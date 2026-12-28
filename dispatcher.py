"""Optional email transport; disabled unless expressly enabled and configured."""
from email.message import EmailMessage
import os
import smtplib
import ssl
from sqlalchemy import update
from inventory import Report, audit, clock, RuleError

def smtp_transport(subject, body):
    required = ["SMTP_HOST","SMTP_FROM","SMTP_TO"]
    if any(not os.environ.get(k) for k in required):
        raise RuleError("Configure SMTP_HOST, SMTP_FROM and SMTP_TO before sending.")
    msg=EmailMessage()
    msg["From"]=os.environ["SMTP_FROM"]
    msg["To"]=os.environ["SMTP_TO"]
    msg["Subject"]=subject
    msg.set_content(body)
    with smtplib.SMTP(os.environ["SMTP_HOST"],int(os.environ.get("SMTP_PORT","587")),timeout=15) as server:
        server.starttls(context=ssl.create_default_context())
        if os.environ.get("SMTP_USER"):
            server.login(os.environ["SMTP_USER"],os.environ.get("SMTP_PASSWORD",""))
        server.send_message(msg)

def dispatch(factory, report_id, transport=smtp_transport, enabled=False):
    if not enabled:
        return "simulated_outbox"
    # Claim first in its own committed transaction; repeated jobs do not resend.
    with factory.begin() as s:
        r=s.get(Report,report_id)
        if r is None: raise RuleError("Report does not exist.")
        subject,body=r.subject,r.body
        claim=s.execute(update(Report).where(Report.id==report_id,
                Report.delivery_state=="simulated_outbox").values(delivery_state="sending"))
        if claim.rowcount!=1:
            return "already_claimed"
    try:
        transport(subject,body)
        result="sent"
    except Exception:
        # A timeout can happen after acceptance by the SMTP server.
        # No automatic repeat: operator must confirm before manual recovery.
        result="delivery_unknown"
    with factory.begin() as s:
        r=s.get(Report,report_id)
        r.delivery_state=result
        audit(s,r.business_date,clock(),"EMAIL_DELIVERY",f"Report #{report_id}: {result}.")
    return result
