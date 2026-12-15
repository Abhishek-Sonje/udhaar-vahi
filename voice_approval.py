import unicodedata
from time import monotonic


PROMPT = {
    "mr": "तपशील बरोबर असतील, तर हो, नोंदवा असे म्हणा.",
    "en": "If the details are correct, say yes, save it.",
}
APPROVALS = {
    "mr": {"हो नोंदवा", "हो जतन करा"},
    "en": {"yes save it", "yes save"},
}


def normalize_phrase(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    return " ".join("".join(
        " " if unicodedata.category(char).startswith("P") else char for char in text
    ).split())


def readback(draft, language):
    def money(paise):
        rupees, remainder = divmod(paise, 100)
        if language == "mr":
            return f"{rupees} रुपये" + (f" आणि {remainder} पैसे" if remainder else "")
        return f"{rupees} rupees" + (f" and {remainder} paise" if remainder else "")

    buyer = draft["customer"]
    customer = buyer["name"] + (f", {buyer['alias']}" if buyer["alias"] else "")
    lead = f"{customer} यांची उधारी, तारीख {draft['day']}." if language == "mr" else (
        f"Credit purchase for {customer}, dated {draft['day']}."
    )
    lines = []
    for line in draft["lines"]:
        label = f"{line['name']}, {line['quantity']} {line['unit']}"
        price, total = money(line["price"]), money(line["total"])
        if language == "mr":
            amount = f"प्रति {line['unit']} {price}, एकूण {total}" if line["basis"] == "unit" else total
        else:
            amount = f"{price} per {line['unit']}, line total {total}" if line["basis"] == "unit" else total
        lines.append(f"{label}, {amount}.")
    total = money(draft["total"])
    closing = f"एकूण {total}." if language == "mr" else f"Total {total}."
    return " ".join([lead, *lines, closing, PROMPT[language]])


class PurchaseApproval:
    """Bind one completed spoken reply to the read-back of a single purchase."""

    def __init__(self, language, clock=monotonic):
        self.language = language
        self.clock = clock
        self.generation = 0
        self.disarm()
        self.awaiting_transcript = False
        self.seen_items = set()

    def disarm(self):
        self.generation += 1
        self.draft_id = None
        self.ready_at = 0
        self.deadline = 0
        self.candidate = None

    def arm(self, draft_id):
        self.draft_id = draft_id
        finished = self.clock()
        # Leave a short margin for the final audio to reach the microphone.
        self.ready_at = finished + 0.35
        self.deadline = finished + 45
        self.candidate = None

    def speech_started(self):
        if self.awaiting_transcript and self.candidate:
            # There are two speech starts without an intervening transcript.
            self.disarm()
        in_window = self.ready_at <= self.clock() < self.deadline
        self.candidate = self.draft_id if not self.awaiting_transcript and in_window else None
        self.awaiting_transcript = True

    def transcript(self, text, item_id):
        if item_id and item_id in self.seen_items:
            return None
        if item_id:
            self.seen_items.add(item_id)
        if not self.awaiting_transcript:
            return None
        self.awaiting_transcript = False
        candidate, self.candidate = self.candidate, None
        if not candidate or candidate != self.draft_id or self.clock() >= self.deadline:
            return None
        self.disarm()
        return candidate if normalize_phrase(text) in APPROVALS[self.language] else None
