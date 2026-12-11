# Document processing architecture

The control database holds users, upload identities, catalog data, revisions, page evidence, decisions and normalized approved keys. SHA-256 deduplicates exact input bytes at intake. A later approval also checks normalized supplier, document type and document number across different byte representations.

A worker claims one document with a time-limited lease. PDFium renders PDF pages in a child process. Pillow normalizes supported images and stages upright/rotated previews. Tesseract's bundled English language data and WASM engine run in a separate bounded Node process. TSV word boxes are merged into line evidence. A rotated candidate is considered when the initial reading lacks enough recognizable lines and labels. Preview and extraction commit together. A stopped worker can recover after lease expiry without discarding the original.

Extraction recognizes common label variants and nearby same-row values. Each automatically selected field points back to its OCR line or lines. Ambiguous candidates and missing required values are blocked through review checks. OCR confidence is a screening signal, not a calibrated probability. An operator may record a manual correction once a missing or misread field has been verified. History retains the original recognized value and editor note. Reviewer approval is guarded by revision and the current catalog transaction.

Amounts are converted exactly to nonnegative integer cents. An invoice requires a known supplier, reference, order, date, currency and the three money fields, with coherent subtotal, tax and total. Purchase orders and receipts preserve their corresponding identifiers and common header values. Partial invoices, credits, rolled-up taxes, line-level matching, handwritten fields and non-English labels are outside this profile. The parser dates use ISO calendar format. Business documents outside the supported titles can be reviewed manually as other.

The first Apple Vision probe timed out in the native OCR stage despite CPU device selection. The shipped pipeline uses PDFium and Tesseract without Apple Vision or any hosted model dependency.
