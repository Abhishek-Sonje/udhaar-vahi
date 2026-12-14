"""Add the fictional customers and opening purchase for the pilot."""
import json
from datetime import timedelta

import ledger


def main():
    ledger.initialize()
    prior_month = ledger.today().replace(day=1) - timedelta(days=1)
    prior_day = prior_month.replace(day=15).isoformat()
    with ledger.transaction() as db:
        for name, alias in [
            ("सुनील पाटील", "गणेश गल्ली"), ("सुनील पाटील", "जुना चौक"),
            ("वंदना शिंदे", "मुख्य रस्ता"), ("अनिल कदम", "शाळेजवळ"),
        ]:
            db.execute("INSERT OR IGNORE INTO customers(name,alias,name_key,alias_key) VALUES (?,?,?,?)",
                       (name, alias, ledger.name_key(name), ledger.name_key(alias)))
        buyer = db.execute("SELECT id FROM customers WHERE name_key=? AND alias_key=?",
                           (ledger.name_key("सुनील पाटील"), ledger.name_key("गणेश गल्ली"))).fetchone()
        lines = [{"name":"तांदूळ","quantity":"2","unit":"किलो","price":6000,"basis":"unit","total":12000}]
        db.execute("INSERT OR IGNORE INTO revisions VALUES (?,1,?,'purchase',?,12000,?,?)",
                   ("sample-opening-rice", buyer["id"], prior_day, json.dumps(lines), prior_day + "T10:00:00+05:30"))
    print(f"Sample data ready in {ledger.DB}.")


if __name__ == "__main__":
    main()
