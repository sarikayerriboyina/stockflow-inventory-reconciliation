import unittest
from datetime import timedelta
from sqlalchemy import select
from app import create_app
from accounts import VIEWS, DEMO_USERS
from inventory import Store, Product, Stock, User, Audit, DEMO_DAY
from auth_helpers import sign_in

class AccessTests(unittest.TestCase):
    def setUp(self):
        self.app=create_app("sqlite:///:memory:")
        self.client=self.app.test_client()
        self.factory=self.app.extensions["inventory_sessions"]
        with self.factory.begin() as s:
            self.harbour=s.scalar(select(Store.id).where(Store.name=="Harbour"))
            self.market=s.scalar(select(Store.id).where(Store.name=="Market"))
            self.market_row=s.scalar(select(Stock.id).where(Stock.store_id==self.market))
            self.harbour_row=s.scalar(select(Stock.id).where(Stock.store_id==self.harbour,Stock.verified==True,Stock.delivered!=Stock.ordered))
            self.new_product=s.scalar(select(Product.id).where(Product.sku=="VEG-11"))
    def login(self, name):
        self.csrf=sign_in(self.client,name)
    def post(self,url,**data):
        return self.client.post(url,data={"csrf":self.csrf,**data})
    def test_anonymous_and_wrong_password(self):
        self.assertEqual(self.client.get("/?view=audit").status_code,302)
        self.client.get("/login")
        with self.client.session_transaction() as s: csrf=s["csrf"]
        response=self.client.post("/login",data={"csrf":csrf,"username":"admin","password":"wrong"})
        self.assertIn(b"Invalid username or password",response.data)
        self.assertEqual(self.client.get("/export").status_code,302)
        self.assertEqual(self.client.post("/order",data={"csrf":csrf}).status_code,401)
    def test_role_view_matrix(self):
        for name in ("harbour","kitchen","admin"):
            self.login(name)
            allowed=VIEWS[DEMO_USERS[name][0]]
            for view in set.union(*VIEWS.values()):
                response=self.client.get("/?view="+view)
                self.assertEqual(response.status_code,200 if view in allowed else 403,(name,view))
    def test_store_scope_read_and_history(self):
        self.login("harbour")
        for view in ("orders","delivery","store_report"):
            page=self.client.get("/?view="+view).data
            self.assertIn(b"Harbour",page)
            self.assertNotIn(b"Market",page)
            self.assertNotIn(b"Riverside",page)
        self.assertEqual(self.client.get("/?view=orders&location=Market").status_code,403)
        self.assertEqual(self.client.get("/export").status_code,403)
        self.assertEqual(self.client.get("/?view=report").status_code,403)
        # Past report queries scope by store and date.
        past=DEMO_DAY-timedelta(days=1)
        with self.factory.begin() as s:
            s.add(Stock(business_date=past,store_id=self.market,product_id=self.new_product,ordered=1000,delivered=1000,verified=True,notes="PRIVATE MARKET HISTORY"))
        response=self.client.get("/?view=store_report&date="+past.isoformat())
        self.assertIn(b"No stock records for your store",response.data)
        self.assertNotIn(b"PRIVATE MARKET HISTORY",response.data)
    def test_store_cannot_modify_other_store_with_forged_ids(self):
        self.login("harbour")
        self.post("/clock",time="06:45",view="orders")
        self.assertEqual(self.post("/order",store=self.market,product=self.new_product,ordered="2").status_code,403)
        self.assertEqual(self.post("/order-store",store=self.market,**{f"qty_{self.new_product}":"3"}).status_code,403)
        self.post("/clock",time="07:30",view="delivery")
        self.assertEqual(self.post(f"/verify/{self.market_row}",delivered="0",notes="tamper").status_code,403)
        self.assertEqual(self.post("/verify-store",store=self.harbour,confirmed="yes",**{f"actual_{self.market_row}":"0"}).status_code,403)
        self.assertEqual(self.post(f"/resolve/{self.harbour_row}",resolution="tamper").status_code,403)
        with self.factory.begin() as s:
            self.assertIsNone(s.scalar(select(Stock).where(Stock.store_id==self.market,Stock.product_id==self.new_product)))
            self.assertNotEqual(s.get(Stock,self.market_row).notes,"tamper")
    def test_kitchen_read_only_stock_and_admin_read_only(self):
        for name in ("kitchen","admin"):
            self.login(name)
            self.assertEqual(self.post("/order",store=self.harbour,product=self.new_product,ordered="2").status_code,403)
            self.assertEqual(self.post("/order-store",store=self.harbour).status_code,403)
            self.assertEqual(self.post(f"/verify/{self.harbour_row}",delivered="1",notes="unauthorised").status_code,403)
            self.assertEqual(self.post("/verify-store",store=self.harbour,confirmed="yes").status_code,403)
        self.assertEqual(self.post(f"/resolve/{self.harbour_row}",resolution="admin").status_code,403)
    def test_kitchen_can_resolve_after_report_and_actor_audit(self):
        self.login("kitchen")
        self.post("/clock",time="08:00",view="report")
        self.client.get("/?view=report")
        response=self.post(f"/resolve/{self.harbour_row}",resolution="Replacement dispatched")
        self.assertEqual(response.status_code,302)
        with self.factory.begin() as s:
            self.assertTrue(s.get(Stock,self.harbour_row).resolved)
            self.assertTrue(any("kitchen (kitchen)" in a.details for a in s.scalars(select(Audit).where(Audit.action=="USER_ACTION"))))
        self.assertEqual(self.client.get("/export").status_code,200)
    def test_admin_accounts_and_session_revocation(self):
        self.login("admin")
        r=self.post("/users/create",username="new.manager",password="LocalDemoPass!1",role="store",store=self.harbour)
        self.assertEqual(r.status_code,302)
        with self.factory.begin() as s:
            u=s.scalar(select(User).where(User.username=="new.manager"))
            self.assertIsNotNone(u); uid=u.id
            self.assertNotIn("LocalDemoPass!1",u.password_hash)
        other=self.app.test_client()
        sign_in(other,"new.manager","LocalDemoPass!1")
        self.assertEqual(other.get("/?view=delivery").status_code,200)
        self.post(f"/users/{uid}/status")
        self.assertEqual(other.get("/?view=delivery").status_code,302)
        self.post(f"/users/{uid}/status")
        sign_in(other,"new.manager","LocalDemoPass!1")
        self.post(f"/users/{uid}/password",password="NewLocalPass!23")
        self.assertEqual(other.get("/?view=delivery").status_code,302)
        sign_in(other,"new.manager","NewLocalPass!23")
        self.assertEqual(other.get("/?view=delivery").status_code,200)
    def test_user_management_forbidden_to_other_roles(self):
        for name in ("harbour","kitchen"):
            self.login(name)
            self.assertEqual(self.post("/users/create",username="bad",password="VeryLongPassword!",role="admin").status_code,403)
    def test_logout_and_csrf(self):
        self.login("harbour")
        self.assertEqual(self.client.post("/logout").status_code,400)
        self.post("/logout")
        self.assertEqual(self.client.get("/?view=delivery").status_code,302)

class NonDemoBoundaryTests(unittest.TestCase):
    def test_non_demo_refuses_demo_database(self):
        import os
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            url="sqlite:///"+str(Path(tmp)/"demo.db")
            demo_app=create_app(url)
            demo_app.extensions["inventory_sessions"].kw["bind"].dispose()
            with patch.dict(os.environ,{"APP_SECRET":"s"*40}):
                with self.assertRaisesRegex(RuntimeError,"Demo accounts detected"):
                    create_app(url,demo=False)
    def test_non_demo_no_public_demo_credentials(self):
        import os
        from unittest.mock import patch
        with patch.dict(os.environ,{"APP_SECRET":"s"*40}):
            app=create_app("sqlite:///:memory:",demo=False)
        with app.extensions["inventory_sessions"].begin() as s:
            self.assertEqual(s.scalars(select(User)).all(),[])
        page=app.test_client().get("/login")
        self.assertNotIn(b"AdminDemo!",page.data)
        self.assertNotIn(b"Fictional demo accounts",page.data)
