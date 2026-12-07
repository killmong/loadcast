"""Recognising "Undeliverable" notices and failed sends, and pulling a short reason out of them."""
import re

BOUNCE_SUBJECT_RE = re.compile(
    r"undeliver|not (?:be )?delivered|couldn't be delivered|delivery (?:status notification \(failure|failure|"
    r"has failed|failed|problem)|mail delivery failed|failure notice|returned mail|returned to sender|non-?delivery",
    re.I)
NOT_BOUNCE_SUBJECT_RE = re.compile(r"^\s*(?:delivered|read|relayed|delivery receipt|automatic reply|out of office)\b"
                                   r"|\bdelay(?:ed)?\b|\bwarning\b|still trying|will retry", re.I)
BOUNCE_SENDER_RE = re.compile(r"^(?:.*<)?(?:postmaster|mailer-daemon|mail-daemon|microsoftexchange[0-9a-f]*)@", re.I)
SOFT_BOUNCE_RE = re.compile(r"\b4\.\d{1,3}\.\d{1,3}\b|quota|mailbox (?:is )?full|insufficient (?:storage|space)|"
                            r"temporar|try again later", re.I)
# A send refused because of the address itself (not sign-in or limit problems).
BAD_ADDRESS_RE = re.compile(r"recipient[^.]{0,40}(?:isn't|is not|not) valid|invalid recipient|invalidrecipients|"
                            r"invalid (?:smtp |e-?mail )?address|malformed (?:e-?mail )?address|invalid to header",
                            re.I)
# Gmail search that finds bounce notices without opening anything else.
GMAIL_QUERY = ("{from:mailer-daemon from:postmaster subject:undeliverable subject:\"delivery status notification\" "
               "subject:\"mail delivery failed\" subject:\"returned mail\" subject:\"failure notice\"}")

_NDR_CUT_RE = re.compile(r"original message headers|-{3,}\s*original message|^received:\s", re.I | re.M)
_REMOTE_SAID_RE = re.compile(r"remote server returned '([^']+)'", re.I)
_SMTP_CODE_RE = re.compile(r"\b[45]\d\d\b[ -]+\(?[45]\.\d{1,3}\.\d{1,3}\b")
_REASON_HINT_RE = re.compile(r"wasn't found|does not exist|doesn't exist|no such|unknown|rejected|not found|"
                             r"unavailable|disabled|inactive|quota|full|blocked|refused|invalid|"
                             r"couldn't be delivered|could not be delivered|failed", re.I)


def is_bounce_notice(subject, sender):
    """True for an 'Undeliverable' style notice; false for replies, auto-replies, delays, receipts."""
    subject = subject or ""
    if NOT_BOUNCE_SUBJECT_RE.search(subject) and not re.search(r"undeliver|fail", subject, re.I):
        return False
    return bool(BOUNCE_SUBJECT_RE.search(subject) or BOUNCE_SENDER_RE.match(sender or ""))


def bounce_reason(text, subject=""):
    """A short, human-readable reason from a bounce notice."""
    head = _NDR_CUT_RE.split(text or "", 1)[0]
    lines = [" ".join(line.split()) for line in head.splitlines()]
    lines = [line for line in lines if line and len(line) < 400]
    for line in lines:
        if m := _REMOTE_SAID_RE.search(line):
            return m.group(1)[:180]
    for pattern in (_SMTP_CODE_RE, _REASON_HINT_RE):
        for line in lines:
            if pattern.search(line):
                return line[:180]
    return ("Bounce notice: " + subject)[:180]


def is_soft(reason):
    return bool(SOFT_BOUNCE_RE.search(reason or ""))
