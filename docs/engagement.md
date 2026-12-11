# Simulated intake engagement

A small distribution team receives scanned and digital purchase documents from several suppliers. The pilot starts with a controlled batch of one-page invoices, receipts and purchase orders. Its owners define the supplier alias list, purchase-order expected subtotals and who can approve corrections.

1. Gather the accepted file types, expected date and number formats and examples of unreadable scans. Freeze the field labels and decide how partial invoices should be handled outside the pilot profile.
2. Send copies of known documents through intake. Verify that the page is legible, coordinates match the values and low-quality inputs stay in a review state.
3. Enter deliberately inconsistent totals or wrong orders and verify that an independent reviewer cannot approve unresolved checks. Correct the record with a note and verify its old and new revisions.
4. Test re-upload of identical and independently rendered copies, restore the database, and confirm that approved JSON gives downstream tooling the current exact version and integer money fields.
5. Decide later whether approved records may integrate with finance. The pilot exports evidence and decisions and performs no accounting writes.

## Interview walkthrough

Open the bad-total invoice, highlight its OCR line, correct its amount and switch to a separate reviewer. Explain why the original upload is retained, how the lease allows process recovery, how bytes and business identifiers serve different duplicate checks, and why a document parser cannot interpret OCR text as commands.

- Built a local document intake system with visual source evidence, exact monetary checks and audit-preserving corrections.
- Verified real scanned/digital PDFs and a rotated receipt, then reproduced the independent browser approval and export sequence.
