import unittest
from datetime import timedelta
from sqlalchemy import select,func
from app import create_app
from seed_history import seed_history
from inventory import Stock,Report,User,DEMO_DAY
from auth_helpers import sign_in

class HistoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=create_app("sqlite:///:memory:")
        cls.factory=cls.app.extensions["inventory_sessions"]
        cls.result=seed_history(cls.factory)

    def test_additive_history_and_idempotence(self):
        self.assertEqual(len(self.result["added"]),30)
        self.assertEqual(self.result["stock_count"],1500)
        repeat=seed_history(self.factory)
        self.assertEqual(len(repeat["skipped"]),30)
        self.assertEqual(repeat["stock_count"],0)
        with self.factory.begin() as s:
            self.assertEqual(s.scalar(select(func.count()).select_from(Stock)),1550)
            self.assertEqual(s.scalar(select(func.count()).select_from(Report)),30)
            self.assertEqual(s.scalar(select(func.count()).select_from(User)),7)
            self.assertEqual(s.scalar(select(func.count()).select_from(Stock).where(Stock.business_date==DEMO_DAY)),50)
            for day in self.result["added"]:
                self.assertEqual(s.scalar(select(func.count()).select_from(Stock).where(Stock.business_date==day)),50)
                r=s.scalar(select(Report).where(Report.business_date==day))
                self.assertEqual(r.delivery_state,"simulated_outbox")
                self.assertIn("STORE DISPATCH LIST",r.body)

    def test_historical_reports_follow_role_scope(self):
        day=(DEMO_DAY-timedelta(days=15)).isoformat()
        for name, view in (("admin","admin_report"),("harbour","store_report"),("kitchen","report")):
            c=self.app.test_client()
            sign_in(c,name)
            r=c.get("/?view="+view+"&date="+day)
            self.assertEqual(r.status_code,200)
            if name=="harbour":
                self.assertIn(b"Harbour",r.data)
                self.assertNotIn(b"Market",r.data)
                self.assertEqual(c.get("/export?date="+day).status_code,403)
            elif name=="kitchen":
                self.assertIn(b"Total food to prepare",r.data)
                self.assertEqual(c.get("/export?date="+day).status_code,200)
