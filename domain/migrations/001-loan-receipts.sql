-- Actual-loan receipts: field reports that turn a real borrowing into a ranking sample.
CREATE TABLE IF NOT EXISTS loan_receipts(
  receipt TEXT PRIMARY KEY,
  reservation TEXT NOT NULL REFERENCES loan_reservations(code),
  version INTEGER NOT NULL CHECK(version>=1),
  usable INTEGER NOT NULL CHECK(usable IN (0,1)),
  state TEXT NOT NULL DEFAULT 'filed' CHECK(state IN ('filed','withdrawn'))
);
CREATE UNIQUE INDEX IF NOT EXISTS loan_receipt_current ON loan_receipts(reservation,version)
  WHERE state='filed';
ALTER TABLE loan_reservations ADD COLUMN evidence_snapshot TEXT;
