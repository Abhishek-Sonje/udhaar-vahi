# Voice AI implementation phases

The goal is a scheduled phone pilot with the shopkeeper, sample records, and the laptop running. Marathi is the default. The shopkeeper can switch to English, and both languages share the same ledger. Keep the build within the original six-hour scope. Use the existing work below to avoid repeating completed steps.

| Phase | What changes | Gate before committing | Suggested commit |
| --- | --- | --- | --- |
| 1. Ledger | Build the SQLite ledger, sample accounts, draft approval, repayments, and correction history. | Verify integer-paise totals, one ledger entry per approval, and the original month changing when a purchase is corrected. | `feat: build the SQLite udhaar ledger` |
| 2. Dashboard | Build the mobile dashboard, customer accounts, month filters, draft review, and language picker. | At phone width, switch Marathi to English and back. Confirm that the same draft and customer records remain visible. | `feat: add the bilingual shop dashboard` |
| 3. Voice integration | Connect LiveKit Agents and Gemini Live. Give the model tools to read the ledger and prepare drafts. Read back in the selected language and announce the saved receipt. | Verify that a room token carries the selected language, both SDK tool formats accept the tool schemas, and every write requires explicit approval. | `feat: connect LiveKit and Gemini voice` |
| 4. Live voice check | Set local credentials, confirm the free allowance, and test a browser session. Try the direct Gemini route with sample data if LiveKit inference credit is unavailable. | A Marathi request with multiple items produces the correct draft. Missing prices and duplicate names prompt clarification. Check the same flow in English. Voice confirms only after the save succeeds. | `fix: resolve live voice pilot issues` if the test requires changes |
| 5. Shopkeeper pilot | Open the restricted HTTPS link on the father’s phone. Run the [demo script](README.md#demo-script) using his usual Marathi, then capture any issues and fix the ones that affect accuracy. | Verify ₹94 for the purchase, ₹114 after the seeded balance and repayment, and ₹104 after correction. Check the original month’s statement, the old revision, cancellation, and a retry after reconnecting. | `docs: record shopkeeper pilot results`, with separate focused commits for fixes |

Phases 1–3 are implemented. Phase 4 passed the smoke checks below with the configured LiveKit project and Gemini 4 Live. Phase 5 is the shopkeeper’s phone test.

## Live voice results

The tests sent synthetic speech through LiveKit audio in separate Marathi and English sessions and used an isolated SQLite database.

| Check | Result |
| --- | --- |
| Marathi purchase | Two notebooks at ₹35 each and a ₹24 pen produced a ₹94 draft for the Ganesh Galli customer. The agent read it back in Marathi, and the save played “नोंद जतन झाली.” |
| English purchase | Two notebooks at ₹30 each produced a ₹60 draft. The agent read it back in English, and the save played “Entry saved.” |
| Clarification | In Marathi, an unclear second item prompted a question about the item. A duplicate customer name prompted a question that named both aliases. In English, a purchase with no price prompted a price question. The agent waited for the answer before preparing each draft. |
| Approval and retry | The read-backs asked the user to tap Save. A second approval returned the same receipt without a second posting. |

Some attempts needed a fresh connection after LiveKit ping timeouts. The live checks exposed name spelling differences and an inconsistent spoken save message. Voice search now checks both scripts and flags similar Marathi spellings for confirmation. A saved receipt triggers a short fixed audio clip in the selected language. The physical microphone, shop noise, and the shopkeeper’s usual speech are part of Phase 5.

The pilot now also supports spoken approval for dictated purchases. The worker reads the exact draft aloud and accepts a fresh, explicit reply for that same draft. The ledger uses the same atomic save as a tap on the screen. Phase 5 should verify this flow on the shopkeeper’s phone.

Commit each working milestone after its gate passes. Keep credentials, pilot conversation recordings, and ledger files local. Include only fictional records in the pilot and record the outcome of any failed acceptance check.
