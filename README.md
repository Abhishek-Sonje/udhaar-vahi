# उधार वही · Marathi udhaar voice agent

A laptop-hosted internship pilot. The shopkeeper speaks Marathi to add customers, record itemized udhaar purchases and repayments, check balances and history, correct an entry, and ask for a monthly statement. The phone shows each proposed write. A purchase dictated to the agent can be approved by voice after the read-back.

See the [voice implementation phases](VOICE_PLAN.md) for completed milestones and the remaining live pilot checks.

## Run on Windows

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and [Node.js](https://nodejs.org/en/download). From this folder, run the following in PowerShell.

```powershell
uv sync --python 3.12 --locked
npm.cmd ci
npm.cmd run build
uv run python seed.py
uv run uvicorn app:app --host 127.0.0.1 --port 8765
```

Open [http://localhost:8765](http://localhost:8765). The manual Marathi forms and dashboard work locally with no account or API key. The seed command is safe to repeat. It creates fictional customers and a ₹120 purchase in the preceding calendar month. The ledger file is `data/udhaar.sqlite3`.

Use the language picker in the header to switch to **English**. It changes the dashboard and the reply language for your next voice session. Both languages use the same ledger, with names and items displayed as entered.

## Enable voice

1. Create a LiveKit Cloud Build project and check its remaining inference allowance. Copy `.env.example` to `.env` and set `LIVEKIT_URL`, `LIVEKIT_API_KEY`, and `LIVEKIT_API_SECRET`. Keep that file local.
2. Restart the dashboard. In a second terminal, run `uv run python agent.py start`.
3. Open or refresh the dashboard, tap **बोलायला सुरू करा**, and allow the microphone. Wait for the worker to connect before speaking.

The default uses `google/gemini-4-live` through LiveKit Inference. Build has a monthly usage allowance. To try the direct Gemini free tier with the same LiveKit room setup, set `VOICE_PROVIDER=google` and `GOOGLE_API_KEY` in `.env`, then restart the worker. Use invented records for both paths. Disable project observability for the pilot. The worker also starts sessions with recording off. [LiveKit Gemini setup](https://docs.livekit.io/agents/models/realtime/gemini/) · [Build limits](https://docs.livekit.io/deploy/admin/quotas-and-limits/) · [Google unpaid-service terms](https://aistudio.google.com/docs/terms#unpaid-services)

After the purchase read-back finishes, say **“हो, नोंदवा”** in Marathi or **“Yes, save it”** in English. The agent reads the customer, quantities, prices, and server-calculated total from the pending draft. It plays a spoken receipt after saving. If the reply arrives too early or the 45-second approval window expires, review the draft and use **Save**. Customer additions, repayments, and corrections still use the on-screen approval. The scripted purchase read-back uses LiveKit Inference text-to-speech, including when Gemini runs through the direct API.

Use **Mute mic** during side conversations. Muting pauses microphone capture while the voice session stays connected. Voice disconnects after two minutes without a ledger action, even if the room is noisy or the agent hears unrelated speech.

Tabs sharing a dashboard room can start one voice session at a time. Token requests have a three-second cooldown. After ending a session, wait for its short-lived join token and LiveKit room to clear before starting again. This limit applies per dashboard room.

Set `SESSION_KEY` in `.env` to a long random secret and use the same value on every web worker so dashboard cookies survive restarts. Generate one locally with `uv run python -c "import secrets; print(secrets.token_urlsafe(32))"`. SQLite uses WAL and a five-second busy timeout. Startup prunes drafts more than a day past expiration or cancellation and keeps saved receipts.

## Try on a phone

Set a strong temporary `PILOT_PASSWORD` in `.env` and restart the dashboard. With a current `cloudflared` installed, run this in a third terminal. Replace the example email with the address the tester can access.

```powershell
cloudflared tunnel --url http://127.0.0.1:8765 --allowed-mail tester@example.com
```

Open the generated HTTPS URL on the phone. After the email check, use username `pilot` and your temporary password. Allow the microphone, and stop the tunnel after the session. The browser requires HTTPS for microphone access from a phone. [Cloudflare Quick Tunnels](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/) · [Browser microphone requirements](https://developer.mozilla.org/en-US/docs/Web/API/MediaDevices/getUserMedia)

## Demo script

1. Say “नवीन ग्राहक मीना जाधव जोडा.” Review the draft and tap **जतन करा**.
2. Say “सुनील पाटलांच्या खात्यावर अर्धा किलो साखर ४८ रुपये किलो आणि दोन वह्या ३५ रुपये नग लिहा.” Say “गणेश गल्ली” if asked which Sunil Patil. Listen for the ₹94 total, then say “हो, नोंदवा.”
3. Say “गणेश गल्लीच्या सुनील पाटलांनी शंभर रुपये दिले.” Save the ₹100 repayment. Ask “आता किती बाकी आहे?” The seeded ₹120 and these entries produce ₹114.
4. Say “आजच्या खरेदीत वहीची किंमत नगाला तीस रुपये करा.” The corrected purchase is ₹84 and the balance is ₹104. The old ₹94 version remains in **दुरुस्तीचा इतिहास**. Corrections keep the original effective date and customer.
5. Ask for the current month’s statement and verify the opening and closing balances in the customer’s **महिन्याचा हिशेब** view. Try a missing price or cancel a draft and check that the balance stays the same.

## Verification

```powershell
uv run python -m unittest discover -s tests -v
```

FastAPI and the LiveKit worker share the SQLite ledger. The model can read accounts and prepare drafts. The browser approves a specific draft, and SQLite commits the approval and entry together. Repeated approvals return the same receipt. The month view calculates balances from the latest revision of each entry.

## Scaling beyond the pilot

I built this for one shop and a scheduled laptop demo. I left out push updates, a managed database, shop-level accounts and permissions, and usage limits across shops.

- **More open tabs.** The dashboard polls for drafts every second, even when nothing changes. This is the first avoidable source of HTTP load. I’d send draft and receipt updates over server-sent events, then fetch the current state when a tab reconnects.
- **More concurrent writes.** The app and worker share one SQLite file. WAL helps reads run alongside writes, but writes still queue behind each other. If write contention becomes noticeable or the app runs on multiple hosts, I’d move the ledger to PostgreSQL and keep the atomic, idempotent save flow.
- **A second shop.** All accounts and entries share one ledger, and there’s no shop ID. Before onboarding another shop, I’d add shop IDs and authenticated shop membership, then scope every read, write, and voice session to the operator’s shop.
- **More voice use.** Longer sessions and more audio consume more LiveKit and inference allowance. I’d track usage per shop, keep the idle disconnect, and enforce shared concurrency and usage limits before expanding the pilot.
