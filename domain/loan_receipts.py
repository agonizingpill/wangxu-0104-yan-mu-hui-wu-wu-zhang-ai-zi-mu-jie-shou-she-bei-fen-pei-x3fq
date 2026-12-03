"""Collect actual-loan receipts that become ranking samples after equipment is signed out."""
from runtime.errors import BusinessError

from domain import equipment_desk, loan_desk
from domain.input import boolean, code, integer, require_row, transition

FILED = "filed"
WITHDRAWN = "withdrawn"


def receipt(conn, key):
    return require_row(conn.execute(
        "SELECT * FROM loan_receipts WHERE receipt=?", (key,),
    ).fetchone(), "Actual-loan receipt not found")


def effective(conn, reservation):
    """Highest filed version for one borrowing; a cancelled borrowing or withdrawn version drops out."""
    loan = conn.execute("SELECT state FROM loan_reservations WHERE code=?", (reservation,)).fetchone()
    if not loan or loan["state"] == "cancelled":
        return None
    row = conn.execute(
        """
        SELECT * FROM loan_receipts WHERE reservation=? AND state='filed'
        ORDER BY version DESC,receipt LIMIT 1
        """, (reservation,),
    ).fetchone()
    return dict(row) if row else None


def sampled(conn, loan):
    return loan["state"] in {"collected", "returned"}


def outlook(conn, reservation_key):
    loan = loan_desk.reservation(conn, reservation_key)
    current = effective(conn, reservation_key)
    return {
        "reservation": reservation_key, "loan_state": loan["state"],
        "device": loan["device"], "sampled": bool(current) and sampled(conn, loan),
        "effective": current, "waiting_for_signout": not sampled(conn, loan),
    }


def affected_offers(conn, reservation_key):
    """Issued recommendations whose evidence stamp no longer matches the waiting request."""
    from domain import device_ranking, group_book  # avoid an import cycle at module load

    session = conn.execute(
        "SELECT q.session FROM loan_reservations l JOIN caption_requests q ON q.code=l.request WHERE l.code=?",
        (reservation_key,),
    ).fetchone()
    rows = conn.execute(
        """
        SELECT o.offer,o.request,o.snapshot FROM ranking_offers o
        JOIN caption_requests q ON q.code=o.request
        WHERE q.session=? AND q.state='waiting' ORDER BY o.offer
        """, (session["session"],),
    ).fetchall()
    stale = []
    for row in rows:
        try:
            stamp, _, _, _, _ = device_ranking.snapshot(conn, group_book.item(conn, row["request"]))
        except BusinessError:
            continue
        if stamp != row["snapshot"]:
            stale.append(dict(row))
    return stale


def file_receipt(conn, data):
    key = code(data, "receipt")
    reservation_key = code(data, "reservation")
    loan = loan_desk.reservation(conn, reservation_key)
    if loan["state"] == "cancelled":
        raise BusinessError("A cancelled borrowing is never sampled")
    version = integer(data, "version", minimum=1, maximum=99)
    usable = boolean(data, "usable")
    highest = conn.execute(
        "SELECT MAX(version) AS version FROM loan_receipts WHERE reservation=? AND state='filed'",
        (reservation_key,),
    ).fetchone()["version"]
    existing = conn.execute(
        "SELECT * FROM loan_receipts WHERE receipt=?", (key,),
    ).fetchone()
    if existing:
        if existing["reservation"] != reservation_key:
            raise BusinessError("This receipt reference already belongs to another borrowing")
        if existing["version"] < version:
            clash = conn.execute(
                "SELECT 1 FROM loan_receipts WHERE reservation=? AND version=? AND receipt<>?",
                (reservation_key, version, key),
            ).fetchone()
            if clash:
                raise BusinessError("Another receipt already claims this version of the borrowing")
            conn.execute(
                "UPDATE loan_receipts SET version=?,usable=?,state='filed' WHERE receipt=?",
                (version, int(usable), key),
            )
            transition(conn, key, "receipt-revised", f"{reservation_key}:v{version}")
            return _result(conn, key, loan, "revised" if existing["state"] == FILED else "reinstated")
        if existing["version"] == version:
            if bool(existing["usable"]) != usable:
                raise BusinessError("The same receipt version cannot be judged twice with different outcomes")
            if existing["state"] == FILED and version < (highest or 0):
                return _result(conn, key, loan, "superseded")
            if existing["state"] == WITHDRAWN:
                conn.execute("UPDATE loan_receipts SET state='filed' WHERE receipt=?", (key,))
                transition(conn, key, "receipt-reinstated", f"{reservation_key}:v{version}")
                return _result(conn, key, loan, "reinstated")
            return _result(conn, key, loan, "unchanged")
        # A re-delivered lower version is a retry of a superseded judgement, not a new vote.
        return _result(conn, key, loan, "superseded")
    if highest is not None and version < highest:
        # A re-delivered lower version is a retry, not a competing judgement.
        conn.execute(
            "INSERT INTO loan_receipts(receipt,reservation,version,usable,state) VALUES(?,?,?,?,?)",
            (key, reservation_key, version, int(usable), WITHDRAWN),
        )
        transition(conn, key, "receipt-superseded", f"{reservation_key}:v{version}")
        return _result(conn, key, loan, "superseded")
    clash = conn.execute(
        "SELECT receipt FROM loan_receipts WHERE reservation=? AND version=?",
        (reservation_key, version),
    ).fetchone()
    if clash:
        raise BusinessError("Another receipt already claims this version of the borrowing")
    conn.execute(
        "INSERT INTO loan_receipts(receipt,reservation,version,usable) VALUES(?,?,?,?)",
        (key, reservation_key, version, int(usable)),
    )
    transition(conn, key, "receipt-filed", f"{reservation_key}:v{version}")
    return _result(conn, key, loan, "revised" if highest is not None else "filed")


def _result(conn, key, loan, outcome):
    current = effective(conn, loan["code"])
    record = receipt(conn, key)
    return {
        "receipt": record, "outcome": outcome,
        "effective": current, "loan_state": loan["state"],
        "sampled": bool(current) and sampled(conn, loan),
        "waiting_for_signout": not sampled(conn, loan),
        "stale_offers": affected_offers(conn, loan["code"]),
    }


def withdraw_receipt(conn, data):
    key = code(data, "receipt")
    record = receipt(conn, key)
    if record["state"] == WITHDRAWN:
        return {"receipt": record, "outcome": "already_withdrawn",
                "stale_offers": affected_offers(conn, record["reservation"])}
    loan = loan_desk.reservation(conn, record["reservation"])
    if loan["state"] == "cancelled":
        raise BusinessError("A cancelled borrowing is never sampled")
    conn.execute("UPDATE loan_receipts SET state='withdrawn' WHERE receipt=?", (key,))
    transition(conn, key, "receipt-withdrawn", record["reservation"])
    current = effective(conn, record["reservation"])
    return {
        "receipt": receipt(conn, key), "outcome": "withdrawn",
        "effective": current, "loan_state": loan["state"],
        "sampled": bool(current) and sampled(conn, loan),
        "stale_offers": affected_offers(conn, record["reservation"]),
    }


def ledger(conn, data):
    event_key = code(data, "event")
    loans = conn.execute(
        """
        SELECT l.code,l.device,l.state FROM loan_reservations l
        JOIN caption_requests q ON q.code=l.request JOIN caption_sessions s ON s.code=q.session
        WHERE s.event=? ORDER BY l.code
        """, (event_key,),
    ).fetchall()
    return {
        "event": event_key,
        "models": equipment_desk.vote_summary(conn, event_key),
        "borrowings": [outlook(conn, row["code"]) for row in loans],
    }
