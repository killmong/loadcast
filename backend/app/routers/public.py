"""Pages anyone can open without signing in: unsubscribe links, terms, privacy, and Stripe's webhook."""
import html
import json
import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..models import User
from ..services import billing
from ..services.carriers import EXAMPLE_CSV
from ..services import unsubscribe as unsub

router = APIRouter()
log = logging.getLogger("sgrmailer.public")

_PAGE = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title>
<style>body{{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;max-width:720px;margin:48px auto;
padding:0 20px;color:#1f1e1b;line-height:1.6}}h1{{font-size:26px}}h2{{font-size:18px;margin-top:28px}}
button{{font-size:16px;padding:10px 18px;border-radius:8px;border:0;background:#b4532f;color:#fff;cursor:pointer}}
.muted{{color:#6b665c;font-size:14px}}</style>
<body>{body}</body></html>"""


def page(title, body, status=200):
    return HTMLResponse(_PAGE.format(title=html.escape(title), body=body), status_code=status)


# ------------------------------------------------------------------ unsubscribe
def _sender(db, token):
    found = unsub.read_token(token)
    user = db.get(User, found[0]) if found else None
    return found, user


@router.get("/u/{token}", response_class=HTMLResponse)
def unsubscribe_page(token: str, db: Session = Depends(get_db)):
    """A button, not an automatic unsubscribe: mail scanners open links in emails by themselves."""
    found, user = _sender(db, token)
    if not found:
        return page("Link not valid", "<h1>This link is not valid</h1><p>It may have been cut off. "
                    "Reply to the email and ask to be removed instead.</p>", 404)
    who = html.escape((user.org.name if user and user.org else "") or (user.email if user else "this sender"))
    return page("Unsubscribe", f"<h1>Unsubscribe</h1><p>Stop emails from <b>{who}</b> to "
                f"<b>{html.escape(found[1])}</b>?</p><form method=\"post\"><button>Unsubscribe</button></form>")


@router.post("/u/{token}", response_class=HTMLResponse)
def unsubscribe_now(token: str, db: Session = Depends(get_db)):
    """Also what Gmail's own "Unsubscribe" button posts to (List-Unsubscribe-Post, one click)."""
    found = unsub.read_token(token)
    if not found:
        return page("Link not valid", "<h1>This link is not valid</h1>", 404)
    unsub.unsubscribe(db, *found)
    return page("Unsubscribed", f"<h1>You're unsubscribed</h1><p><b>{html.escape(found[1])}</b> will not get "
                "these emails any more.</p>")


@router.get("/example-carrier-list.csv")
def example_list():
    """The example carrier list, for the landing page (signed-in users get it on the Carrier list page)."""
    return Response(EXAMPLE_CSV, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="carrier_list_example.csv"'})


# ------------------------------------------------------------------ terms and privacy
def _legal_values():
    s = get_settings()
    return {k: html.escape(v) for k, v in {
        "product": s.product_name, "operator": s.operator_name, "address": s.operator_address or "[address]",
        "email": s.support_email or "[support email]", "site": s.app_url}.items()}


@router.get("/terms", response_class=HTMLResponse)
def terms():
    v = _legal_values()
    return page(f"Terms of Service – {v['product']}", f"""
<h1>Terms of Service</h1><p class="muted">{v['product']} is run by {v['operator']}, {v['address']}.</p>
<h2>1. The service</h2><p>{v['product']} lets you keep a list of freight carriers and email them from your own
Gmail account. Emails are sent by Gmail, from your mailbox, under your name.</p>
<h2>2. Your responsibilities</h2><p>You send only business emails about real freight to companies that you have a
lawful reason to contact. You follow the anti-spam laws that apply to you, including the US CAN-SPAM Act: honest
subject lines and sender details, a valid postal address, and honouring unsubscribe requests (the service adds an
unsubscribe link and your address to each email for this). You do not upload lists you have no right to use, and
you do not use the service for spam, phishing, malware, or anything illegal. You follow Google's Gmail program
policies and sending limits.</p>
<h2>3. Suspension</h2><p>We may pause sending or close accounts that break these terms, that cause many bounces
or complaints, or that put the service's standing with Google at risk.</p>
<h2>4. Plans and payment</h2><p>Paid plans are billed in advance, monthly, per person, through Stripe, and renew
until cancelled. You can cancel at any time under Team &amp; billing; access to the paid plan continues until the
end of the period already paid. Except where the law requires otherwise, payments are not refunded.</p>
<h2>5. Your data</h2><p>Your carrier lists, templates and history are yours. You can download them or delete
your account at any time in Settings. See the <a href="/privacy">Privacy Policy</a>.</p>
<h2>6. No warranty; limitation of liability</h2><p>The service is provided "as is". We do not promise that every
email will be delivered. To the extent the law allows, our total liability is limited to the amount you paid us in
the 12 months before the claim.</p>
<h2>7. Changes</h2><p>We may change these terms; we will tell account holders by email before important changes
take effect.</p>
<h2>Contact</h2><p><a href="mailto:{v['email']}">{v['email']}</a></p>""")


@router.get("/privacy", response_class=HTMLResponse)
def privacy():
    v = _legal_values()
    if get_settings().allow_bounce_checking:
        gmail_scope = ('(<code>gmail.send</code>), and, only if you switch on bounce checking, read access to find '
                       'delivery-failure notices (<code>gmail.readonly</code>)')
        reads = ("We read no email except delivery-failure notices, and only when you have switched on bounce "
                 "checking.")
    else:
        gmail_scope = "(<code>gmail.send</code>). It cannot read your email"
        reads = "We cannot and do not read your email: the only Gmail permission we ask for is to send."
    return page(f"Privacy Policy – {v['product']}", f"""
<h1>Privacy Policy</h1><p class="muted">{v['product']} ({v['site']}) is run by {v['operator']}, {v['address']}.</p>
<h2>What we collect</h2><ul>
<li><b>Your Google profile:</b> name, email address and picture, when you sign in with Google.</li>
<li><b>Gmail access:</b> with your permission, a token that lets the service send email from your Gmail
{gmail_scope}. The token is stored encrypted.</li>
<li><b>What you put in:</b> carrier lists, templates, signature, attachments, do-not-email lists, and a log of the
emails you sent (address, time, result).</li>
<li><b>Billing:</b> handled by Stripe. We keep your Stripe customer number and plan, never your card.</li>
<li><b>People who unsubscribe:</b> their email address, on the do-not-email list of the sender they unsubscribed
from.</li></ul>
<h2>How we use it</h2><p>Only to run the service for you: to send the emails you ask it to send, show your
history, keep bad and unsubscribed addresses off your lists, bill you, and keep the service secure. We do not sell
data, show ads, or use your data to train AI models.</p>
<h2>Google user data</h2><p>{v['product']}'s use and transfer of information received from Google APIs adheres to
the <a href="https://developers.google.com/terms/api-services-user-data-policy">Google API Services User Data
Policy</a>, including the Limited Use requirements. {reads} No person at {v['operator']} reads your email, except with your permission to
help with a problem, for security, or when the law requires it.</p>
<h2>Who else sees it</h2><p>Our hosting provider (which stores the database), Google (which sends your email)
and Stripe (payments). Each of your teammates sees only their own lists and history.</p>
<h2>Keeping and deleting</h2><p>We keep your data while you have an account. Settings &gt; Delete my account
removes your data and Gmail access straight away; backups are overwritten within 30 days. You can also remove the
service's access at any time at <a href="https://myaccount.google.com/permissions">myaccount.google.com/permissions</a>.
Settings &gt; Download my data gives you a copy of everything.</p>
<h2>Security</h2><p>HTTPS everywhere, Google sign-in (we never see your password), encrypted Gmail tokens, and
per-user separation of data.</p>
<h2>Contact</h2><p><a href="mailto:{v['email']}">{v['email']}</a></p>""")


# ------------------------------------------------------------------ Stripe
@router.post("/stripe/webhook")
async def stripe_webhook(request: Request, db: Session = Depends(get_db)):
    s = get_settings()
    if not s.stripe_webhook_secret:
        raise HTTPException(404)
    payload = await request.body()
    if not billing.verify(payload, request.headers.get("stripe-signature", ""), s.stripe_webhook_secret):
        raise HTTPException(400, "bad signature")
    try:
        event = json.loads(payload)
    except ValueError:
        raise HTTPException(400, "bad payload") from None
    billing.handle_event(db, event)
    return {"ok": True}
