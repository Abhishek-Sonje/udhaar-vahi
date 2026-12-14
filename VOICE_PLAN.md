# Voice AI implementation phases

The goal is a scheduled phone pilot with the shopkeeper, sample records, and the laptop running. Marathi is the default. The shopkeeper can switch to English, and both languages share the same ledger. Keep the build within the original six-hour scope. Use the existing work below to avoid repeating completed steps.

| Phase | What changes | Gate before committing | Suggested commit |
| --- | --- | --- | --- |
| 1. Ledger | Build the SQLite ledger, sample accounts, draft approval, repayments, and correction history. | Verify integer-paise totals, one ledger entry per approval, and the original month changing when a purchase is corrected. | `feat: build the SQLite udhaar ledger` |
| 2. Dashboard | Build the mobile dashboard, customer accounts, month filters, draft review, and language picker. | At phone width, switch Marathi to English and back. Confirm that the same draft and customer records remain visible. | `feat: add the bilingual shop dashboard` |
| 3. Voice integration | Connect LiveKit Agents and Gemini Live. Give the model tools to read the ledger and prepare drafts. Read back in the selected language and announce the receipt after the tap saves the entry. | Verify that a room token carries the selected language and that both SDK tool formats accept the tool schemas. Keep approval behind the Save endpoint. | `feat: connect LiveKit and Gemini voice` |
| 4. Live voice check | Set local credentials, confirm the free allowance, and test a browser session. Try the direct Gemini route with sample data if LiveKit inference credit is unavailable. | A Marathi request with multiple items produces the correct draft. Missing prices and duplicate names prompt clarification. Check the same flow in English. Voice confirms only after the save succeeds. | `fix: resolve live voice pilot issues` if the test requires changes |
| 5. Shopkeeper pilot | Open the restricted HTTPS link on the father’s phone. Run the [demo script](README.md#demo-script) using his usual Marathi, then capture any issues and fix the ones that affect accuracy. | Verify ₹94 for the purchase, ₹114 after the seeded balance and repayment, and ₹104 after correction. Check the original month’s statement, the old revision, cancellation, and a retry after reconnecting. | `docs: record shopkeeper pilot results`, with separate focused commits for fixes |

Phases 1–3 are implemented. Local checks cover the dashboard, ledger, token language, and voice tool definitions. Phases 4–5 still need LiveKit credentials and the shopkeeper’s phone test. Reserve the first 30–45 minutes of the next session for the live voice check so any provider or microphone issue surfaces early.

Commit each working milestone after its gate passes. Keep credentials, recordings, and ledger files local. Include only fictional records in the pilot and record the outcome of any failed acceptance check.
