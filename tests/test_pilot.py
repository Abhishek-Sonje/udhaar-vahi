import asyncio
from contextlib import closing
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import jwt
from fastapi.testclient import TestClient

import ledger
from app import app, load_session_key
from agent import SAVED_TEXT, Item, ShopAgent, saved_audio
from voice_approval import PurchaseApproval, readback


def item(name, quantity, price, unit="नग", basis="unit"):
    return dict(name=name, quantity=quantity, price=price, unit=unit, basis=basis)


class PilotTest(unittest.TestCase):
    def test_startup_prunes_only_old_unposted_drafts(self):
        customer_id = self.user()
        expired = self.draft(kind="repayment", customer_id=customer_id, amount="1")
        recent = self.draft(kind="repayment", customer_id=customer_id, amount="2")
        saved = self.save(self.draft(kind="repayment", customer_id=customer_id, amount="3"))
        with ledger.transaction() as db:
            db.execute("UPDATE drafts SET state='pending', expires=0 WHERE id=?", (expired["id"],))
            db.execute("UPDATE drafts SET expires=0 WHERE id=?", (saved["id"],))
            db.execute("INSERT INTO drafts VALUES ('old-cancelled','other','{}',0,'cancelled',NULL)")
        ledger.initialize()
        with closing(ledger.connect()) as db:
            self.assertEqual(db.execute("PRAGMA journal_mode").fetchone()[0], "wal")
            self.assertEqual(db.execute("PRAGMA busy_timeout").fetchone()[0], 5000)
            ids = {row[0] for row in db.execute("SELECT id FROM drafts")}
        self.assertNotIn(expired["id"], ids)
        self.assertNotIn("old-cancelled", ids)
        self.assertIn(recent["id"], ids)
        self.assertIn(saved["id"], ids)

    def test_session_key_is_stable_when_configured(self):
        with patch.dict(os.environ, {"SESSION_KEY": "test-shared-secret"}):
            self.assertEqual(load_session_key(), b"test-shared-secret")
        with patch.dict(os.environ, {"SESSION_KEY": ""}), self.assertLogs("app", level="WARNING"):
            self.assertNotEqual(load_session_key(), load_session_key())

    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(ledger, "DB", Path(folder) / "pilot.sqlite3"))
        self.enterContext(patch.dict(os.environ, {"PILOT_PASSWORD": ""}))
        self.client = self.enterContext(TestClient(app, base_url="http://localhost", client=("127.0.0.1", 9000)))
        self.assertEqual(self.client.get("/").status_code, 200)

    def draft(self, **payload):
        result = self.client.post("/api/draft", json=payload)
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()

    def save(self, draft):
        result = self.client.post(f"/api/draft/{draft['id']}/confirm", json={})
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()

    def user(self, alias="चौक"):
        draft = self.draft(kind="customer", name="सुनील पाटील", alias=alias)
        return self.save(draft)["customer"]["id"]

    def test_full_lifecycle_and_revisions(self):
        customer_id = self.user()
        self.user("गणेश गल्ली")
        self.assertEqual(len(self.client.get("/api/customers", params={"q": "सुनील"}).json()), 2)
        self.save(self.draft(kind="purchase", customer_id=customer_id, day="2025-10-10",
                             items=[item("तांदूळ", "२", "६०", "किलो")]))
        sale_items = [item("साखर", "०.५", "४८", "किलो"), item("वही", "2", "35")]
        sale = self.draft(kind="purchase", customer_id=customer_id, day="2025-11-15", items=sale_items)
        self.assertEqual(sale["total"], 9400)
        account = f"/api/customers/{customer_id}"
        self.assertEqual(self.client.get(account).json()["balance"], 12000)
        with ThreadPoolExecutor(max_workers=2) as pool:
            receipts = list(pool.map(self.save, (sale, sale)))
        self.assertEqual(receipts[0], receipts[1])
        self.assertEqual(self.client.get(f"/api/draft/{sale['id']}/receipt").json(), receipts[0])
        self.save(self.draft(kind="repayment", customer_id=customer_id, day="2025-11-25", amount="१००"))
        nov = self.client.get(account, params={"month":"2025-11"}).json()
        self.assertEqual((nov["opening"],nov["purchases"],nov["repayments"],nov["closing"]), (12000,9400,10000,11400))
        sale_items[1]["price"] = "30"
        entry_id = receipts[0]["entry_id"]
        change = self.draft(kind="correction", customer_id=customer_id, entry_id=entry_id, version=1, items=sale_items)
        self.save(change)
        self.assertEqual(self.client.get(account, params={"month":"2025-11"}).json()["closing"],10400)
        self.assertEqual(self.client.get(account, params={"month":"2025-12"}).json()["opening"],10400)
        history = self.client.get(f"{account}/entries/{entry_id}/history").json()
        self.assertEqual([(r["total"],r["day"]) for r in history],[(8400,"2025-11-15"),(9400,"2025-11-15")])
        with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 9001)) as restarted:
            restarted.get("/")
            self.assertEqual(restarted.get(account).json()["balance"],10400)

    def test_invalid_cancelled_expired_and_cross_session_drafts(self):
        customer_id = self.user()
        incomplete = self.client.post("/api/draft", json=dict(kind="purchase", customer_id=customer_id,
                                      items=[item("वही", "2", "")]))
        self.assertEqual(incomplete.status_code,409)
        first = self.draft(kind="repayment", customer_id=customer_id, amount="1")
        second = self.draft(kind="repayment", customer_id=customer_id, amount="2")
        self.assertEqual(self.client.post(f"/api/draft/{first['id']}/confirm", json={}).status_code,409)
        with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 9001)) as other:
            other.get("/")
            self.assertEqual(other.post(f"/api/draft/{second['id']}/confirm",json={}).status_code,409)
            self.assertIsNone(other.get(f"/api/draft/{second['id']}/receipt").json())
        self.client.post(f"/api/draft/{second['id']}/cancel",json={})
        self.assertEqual(self.client.post(f"/api/draft/{second['id']}/confirm",json={}).status_code,409)
        expired = self.draft(kind="repayment", customer_id=customer_id, amount="3")
        with ledger.transaction() as db:
            db.execute("UPDATE drafts SET expires=0 WHERE id=?", (expired["id"],))
        self.assertEqual(self.client.post(f"/api/draft/{expired['id']}/confirm",json={}).status_code,409)
        self.assertEqual(self.client.get(f"/api/customers/{customer_id}").json()["balance"],0)

    def test_stale_correction(self):
        customer_id = self.user()
        sale = self.save(self.draft(kind="repayment", customer_id=customer_id, amount="10"))
        fields = dict(kind="correction", customer_id=customer_id, entry_id=sale["entry_id"], version=1, amount="8")
        stale = self.draft(**fields)
        current = ledger.prepare("other-room", {**fields, "amount":"9"})
        ledger.confirm("other-room", current["id"])
        self.assertEqual(self.client.post(f"/api/draft/{stale['id']}/confirm",json={}).status_code,409)
        self.assertEqual(ledger.account(customer_id)["balance"], -900)

    def test_voice_lookup_keeps_both_same_name_customers(self):
        first = self.user("Sunil Patil")
        second = self.user("गणेश गल्ली")
        agent = ShopAgent("lookup-test")
        matches = asyncio.run(agent.find_customer("Sunil Patil", "सुनील पाटील"))
        self.assertEqual({match["id"] for match in matches}, {first, second})
        self.assertEqual(len(matches), 2)
        variants = asyncio.run(agent.find_customer("सुनिल पाटील"))
        self.assertEqual({match["id"] for match in variants}, {first, second})
        self.assertTrue(all(match["spelling_suggestion"] for match in variants))

    def test_both_saved_receipts_have_playable_audio(self):
        async def duration(language):
            return sum([frame.duration async for frame in saved_audio(language)])

        for language in SAVED_TEXT:
            with self.subTest(language=language):
                self.assertGreater(asyncio.run(duration(language)), 0.2)

    def test_voice_approval_requires_a_fresh_explicit_reply(self):
        for language, phrase in (("en", "Yes, save it!"), ("mr", "हो, नोंदवा.")):
            with self.subTest(language=language):
                now = [0]
                gate = PurchaseApproval(language, clock=lambda: now[0])
                gate.speech_started()
                gate.arm("new")
                self.assertIsNone(gate.transcript(phrase, "old"))
                gate.speech_started()
                self.assertIsNone(gate.transcript(phrase, "echo"))
                now[0] = 1
                gate.speech_started()
                self.assertIsNone(gate.transcript(phrase, "old"))
                self.assertEqual(gate.transcript(phrase, "current"), "new")
                gate.speech_started()
                self.assertIsNone(gate.transcript(phrase, "repeated"))

    def test_voice_approval_rejects_negation_overlap_and_expiry(self):
        now = [0]
        gate = PurchaseApproval("en", clock=lambda: now[0])
        for transcript in ("yes", "don't save it", "yes, save it tomorrow"):
            gate.arm("item")
            now[0] += 1
            gate.speech_started()
            self.assertIsNone(gate.transcript(transcript, None))
        gate.arm("item")
        now[0] += 1
        gate.speech_started()
        gate.speech_started()
        self.assertIsNone(gate.transcript("Yes, save it", None))
        gate.arm("item")
        now[0] += 1
        gate.speech_started()
        now[0] += 46
        self.assertIsNone(gate.transcript("Yes, save it", None))

    def test_scripted_readback_uses_stored_quantity_price_and_total(self):
        customer_id = self.user()
        draft = self.draft(kind="purchase", customer_id=customer_id,
                           items=[item("Notebook", "2", "35"), item("Sugar", "0.5", "48", "kg")])
        phrase = readback(draft, "en")
        self.assertIn("Notebook, 2 नग, 35 rupees per नग, line total 70 rupees", phrase)
        self.assertIn("Sugar, 0.5 kg, 48 rupees per kg, line total 24 rupees", phrase)
        self.assertIn("Total 94 rupees. If the details are correct, say yes, save it.", phrase)

    def test_purchase_tool_arms_only_after_completed_playback(self):
        customer_id = self.user()
        agent = ShopAgent("voice-test", "en")
        context = Mock()
        context.update = AsyncMock()
        with patch("agent.synthesize_readback", new_callable=AsyncMock, return_value=[b"audio"]):
            draft = asyncio.run(agent.purchase_draft(context, customer_id, [
                Item(name="Notebook", quantity="2", unit="pieces", price="35", basis="unit"),
            ]))
        context.update.assert_awaited_once()
        self.assertIsNone(agent.approval.draft_id)
        turn_complete = context.speech_handle.add_done_callback.call_args.args[0]
        turn_complete(Mock(interrupted=False, exception=Mock(return_value=None)))
        self.assertIsNone(agent.approval.draft_id)
        self.assertFalse(context.session.say.call_args.kwargs["add_to_chat_ctx"])
        readback_complete = context.session.say.return_value.add_done_callback.call_args.args[0]
        readback_complete(Mock(interrupted=True))
        self.assertIsNone(agent.approval.draft_id)
        readback_complete(Mock(interrupted=False, exception=Mock(return_value=None)))
        self.assertEqual(agent.approval.draft_id, draft["id"])
        agent.approval.disarm()
        readback_complete(Mock(interrupted=False, exception=Mock(return_value=None)))
        self.assertIsNone(agent.approval.draft_id)
        self.assertEqual(ledger.account(customer_id)["balance"],0)

    def test_gate_and_token_scope(self):
        with TestClient(app, base_url="https://example.test") as remote:
            self.assertEqual(remote.get("/").status_code,403)
            credentials = {"PILOT_PASSWORD":"test-pass", "LIVEKIT_URL":"wss://example.test",
                           "LIVEKIT_API_KEY":"test-key", "LIVEKIT_API_SECRET":"test-secret-32-characters-ABCDEFG"}
            with patch.dict(os.environ, credentials):
                self.assertEqual(remote.get("/").status_code,401)
                auth = ("pilot","test-pass")
                self.assertEqual(remote.get("/",auth=auth).status_code,200)
                self.assertEqual(remote.post("/api/voice",auth=auth).status_code,415)
                with patch("app.monotonic", return_value=100) as clock:
                    with ThreadPoolExecutor(max_workers=2) as pool:
                        attempts = list(pool.map(lambda _: remote.post("/api/voice",auth=auth,json={}), range(2)))
                    self.assertEqual(sorted(response.status_code for response in attempts), [200,429])
                    first = next(response for response in attempts if response.is_success)
                    self.assertIn("काही सेकंद", next(response for response in attempts if not response.is_success).json()["detail"])
                    clock.return_value = 104
                    busy = remote.post("/api/voice",auth=auth,json={"language":"en"})
                    self.assertEqual(busy.status_code,409)
                    self.assertIn("already active",busy.json()["detail"])
                    clock.return_value = 120
                    with patch("app.voice_room_exists", new_callable=AsyncMock, return_value=True):
                        self.assertEqual(remote.post("/api/voice",auth=auth,json={}).status_code,409)
                    clock.return_value = 124
                    with patch("app.voice_room_exists", new_callable=AsyncMock, side_effect=TimeoutError):
                        self.assertEqual(remote.post("/api/voice",auth=auth,json={}).status_code,503)
                    clock.return_value = 128
                    with patch("app.voice_room_exists", new_callable=AsyncMock, return_value=False):
                        second = remote.post("/api/voice",auth=auth,json={"language":"en"})
                self.assertEqual(first.status_code,200,first.text)
                def claims(response):
                    return jwt.decode(response.json()["token"],credentials["LIVEKIT_API_SECRET"],algorithms=["HS256"])
                one,two = claims(first),claims(second)
                self.assertEqual(one["video"]["room"],two["video"]["room"])
                self.assertEqual(one["video"]["canPublishSources"],["microphone"])
                self.assertEqual(one["roomConfig"]["agents"][0]["agentName"],"udhaar-vahi")
                self.assertEqual(one["roomConfig"]["agents"][0]["metadata"],"mr")
                self.assertEqual(two["roomConfig"]["agents"][0]["metadata"],"en")


if __name__ == "__main__":
    unittest.main()
