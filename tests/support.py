"""Run real handlers in a fresh foreign-key-enforced SQLite database."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from domain import device_ranking, group_book, loan_desk
from domain.seed import MEETING, NORTH, SESSION, SOUTH, device_visit, request_payload, seed
from runtime.errors import BusinessError
from runtime.storage import connect


class DeskCase(TestCase):
    def setUp(self):
        self.directory=TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path=Path(self.directory.name)/"caption.sqlite"
        self.conn=connect(self.path)
        self.addCleanup(self.conn.close)
        seed(self.conn)
        self.conn.commit()

    def reject(self, detail, function, *params):
        with self.assertRaisesRegex(BusinessError,detail):
            function(self.conn,*params)

    def request(self, identifier="REQ-MAIN", group="TEAM-A", asked=3210, needed=2, priority=1):
        return group_book.record(self.conn,request_payload(identifier,group,asked,needed,priority))

    def offer(self, request="REQ-MAIN", name="OFF-MAIN", limit=3):
        return device_ranking.propose(self.conn,{"request":request,"offer":name,"limit":limit})

    def reserve(self, request="REQ-MAIN", offer="OFF-MAIN", signature="SIGN-MAIN", count=2):
        saved=device_ranking.get(self.conn,offer)
        from json import loads
        devices=[row["device"] for row in loads(saved["result"])["options"][:count]]
        return loan_desk.reserve(self.conn,{"request":request,"offer":offer,"signature":signature,"devices":devices})

    def visit(self, unit, step="collect", reference="VISIT-00", at=3500, **changes):
        proof={**device_visit(unit,step,reference,at),**changes}
        return loan_desk.visit(self.conn,proof)
