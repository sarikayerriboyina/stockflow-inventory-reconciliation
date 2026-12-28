import unittest
import json
from datetime import timedelta
from app import create_app
from auth_helpers import sign_in
from inventory import Report, DEMO_DAY
from kitchen_report import kitchen_summary

def row(store, sku, product, unit, variance, kind):
    return {"store":store,"sku":sku,"product":product,"unit":unit,"variance":variance,"type":kind,
            "ordered":"5","delivered":"4","notes":"Review this note"}

class KitchenSummaryTests(unittest.TestCase):
    def test_exact_totals_and_separate_followups(self):
        records=[row("A","R","Rice","kg","-0.1","SHORTAGE"),
                 row("B","R","Rice","kg","-0.2","SHORTAGE"),
                 row("A","R","Rice","kg","2","OVERDELIVERY"),
                 row("C","C","Chicken","kg",None,"UNVERIFIED"),
                 row("B","B","Bowls","pack","-2","SHORTAGE")]
        result=kitchen_summary(json.dumps(records))
        rice=next(x for x in result["preparation"] if x["sku"]=="R")
        self.assertEqual(rice["total"],"0.3")
        self.assertEqual(rice["cells"],{"A":"0.1","B":"0.2"})
        self.assertEqual(result["stores"],["A","B"])
        self.assertEqual(result["shortage_count"],3)
        self.assertEqual(len(result["overdeliveries"]),1)
        self.assertEqual(len(result["unchecked"]),1)
        self.assertEqual(result["dispatch"][0]["items"][0]["missing"],"0.1")

    def test_no_shortages(self):
        result=kitchen_summary(json.dumps([row("A","R","Rice","kg","1","OVERDELIVERY")]))
        self.assertEqual(result["preparation"],[])
        self.assertEqual(result["dispatch"],[])

class KitchenViewTests(unittest.TestCase):
    def setUp(self):
        self.app=create_app("sqlite:///:memory:")
        self.client=self.app.test_client()
        self.csrf=sign_in(self.client,"kitchen")

    def open_report(self):
        return self.client.post("/clock",data={"csrf":self.csrf,"time":"08:00","view":"report"},follow_redirects=True)

    def test_report_has_preparation_dispatch_and_followup(self):
        response=self.open_report()
        for text in (b"Total food to prepare",b"Dispatch to stores",b"Separate follow-up",b"prep-check",b"Original scheduled email preview"):
            self.assertIn(text,response.data)
        self.assertIn(b"Overdeliveries \xc2\xb7 5 lines",response.data)
        self.assertIn(b"Unverified stock \xc2\xb7 5 lines",response.data)

    def test_past_reports_and_exports_are_date_specific(self):
        history=DEMO_DAY-timedelta(days=1)
        records=[row("Historical shop","R","Historical rice","kg","-2.5","SHORTAGE")]
        with self.app.extensions["inventory_sessions"].begin() as s:
            s.add(Report(business_date=history,generated_at=history.isoformat()+"T08:00:00+00:00",
                         subject="Historical report",body="Historical email",snapshot=json.dumps(records)))
        self.open_report()
        response=self.client.get("/?view=report&date="+history.isoformat())
        self.assertIn(b"Historical rice",response.data)
        self.assertIn(b"2.5 kg",response.data)
        self.assertNotIn(b"Roast chicken",response.data)
        self.assertIn(history.isoformat().encode(),response.data)
        csv=self.client.get("/export?date="+history.isoformat())
        self.assertEqual(csv.status_code,200)
        self.assertIn(history.isoformat(),csv.headers["Content-Disposition"])
        self.assertIn(b"Historical rice",csv.data)
        self.assertNotIn(b"Roast chicken",csv.data)

    def test_missing_past_date_does_not_generate_report(self):
        earlier=DEMO_DAY-timedelta(days=2)
        response=self.client.get("/?view=report&date="+earlier.isoformat())
        self.assertIn(b"No saved report exists",response.data)
        self.assertEqual(self.client.get("/export?date="+earlier.isoformat()).status_code,404)

    def test_invalid_and_future_dates(self):
        self.assertEqual(self.client.get("/?view=report&date=bad").status_code,400)
        self.assertEqual(self.client.get("/?view=report&date=2099-01-01").status_code,400)
