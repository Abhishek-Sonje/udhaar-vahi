PROMPT = {
    "mr": "तपशील बरोबर असतील, तर स्क्रीनवरील जतन करा बटण दाबा.",
    "en": "If the details are correct, tap Save on the screen.",
}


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
