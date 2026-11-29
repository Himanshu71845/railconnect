"""Development "email" simulation: messages are printed to the server console.

Nothing is really sent. OUTBOX keeps the last messages so tests can read them.
"""
OUTBOX: list[dict] = []


def send_email(to: str, subject: str, body: str) -> None:
    OUTBOX.append({"to": to, "subject": subject, "body": body})
    del OUTBOX[:-100]
    print(f"\n===== DEV EMAIL =====\nTo: {to}\nSubject: {subject}\n\n{body}\n=====================\n", flush=True)
