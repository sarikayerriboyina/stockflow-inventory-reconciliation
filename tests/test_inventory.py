import unittest
from datetime import datetime, time
import csv
import io
from sqlalchemy import select
from inventory import (create_db, Store, Product, Stock, Audit, Report, DEMO_DAY, LONDON,
                       order, verify, resolve, generate_report, status, quantity, units,
                       RuleError)
from dispatcher import dispatch
from app import create_app
from auth_helpers import sign_in

def at(h,m=0): return datetime.combine(DEMO_DAY,time(h,m),LONDON)

class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.factory=create_db("sqlite:///:memory:")
        with self.factory.begin() as s:
            s.add_all([Store(id=1,name="Demo Store"),Product(id=1,sku="A",name="Demo leaves",unit="kg"),
                       Product(id=2,sku="B",name="Demo rice",unit="kg")])
    def make_order(self,s,qty="10",prod=1):
        return order(s,DEMO_DAY,1,prod,qty,at(6,45))
    def test_copy_is_not_verified(self):
        with self.factory.begin() as s:
            r=self.make_order(s); self.assertEqual(r.ordered,r.delivered); self.assertFalse(r.verified)
            self.assertEqual(status(r),"UNVERIFIED")
    def test_duplicate_order_rejected(self):
        with self.factory.begin() as s:
            self.make_order(s)
            with self.assertRaises(RuleError): self.make_order(s)
    def test_order_entry_deadline(self):
        with self.factory.begin() as s:
            with self.assertRaises(RuleError): order(s,DEMO_DAY,1,1,"10",at(7))
    def test_early_check_rejected(self):
        with self.factory.begin() as s:
            r=self.make_order(s)
            with self.assertRaises(RuleError): verify(s,r.id,"10","",at(6,59))
    def test_shortage_note_mandatory(self):
        with self.factory.begin() as s:
            r=self.make_order(s)
            with self.assertRaises(RuleError): verify(s,r.id,"9","",at(7))
            verify(s,r.id,"9","One missing",at(7))
            self.assertEqual(status(r),"SHORTAGE")
    def test_overdelivery_and_corrected_match(self):
        with self.factory.begin() as s:
            r=self.make_order(s)
            verify(s,r.id,"10.5","Extra",at(7,15))
            self.assertEqual(status(r),"OVERDELIVERY")
            verify(s,r.id,"10","Corrected count",at(7,59))
            self.assertEqual(status(r),"MATCH")
    def test_cutoff_exactly_eight(self):
        with self.factory.begin() as s:
            r=self.make_order(s)
            with self.assertRaises(RuleError): verify(s,r.id,"8","Short",at(8))
    def test_early_digest_rejected(self):
        with self.factory.begin() as s:
            self.make_order(s)
            with self.assertRaises(RuleError): generate_report(s,DEMO_DAY,at(7,59))
    def test_report_includes_shortage_and_unverified(self):
        with self.factory.begin() as s:
            r=self.make_order(s); self.make_order(s,prod=2)
            verify(s,r.id,"8","Two missing",at(7,15))
            report,created=generate_report(s,DEMO_DAY,at(8))
            self.assertTrue(created); self.assertIn("SHORTAGE",report.body)
            self.assertIn("NOT VERIFIED",report.body); self.assertIn("Two missing",report.body)
    def test_report_idempotent(self):
        with self.factory.begin() as s:
            self.make_order(s)
            r,new=generate_report(s,DEMO_DAY,at(8)); r2,new2=generate_report(s,DEMO_DAY,at(8,10))
            self.assertTrue(new); self.assertFalse(new2); self.assertEqual(r.id,r2.id)
    def test_no_variance_digest(self):
        with self.factory.begin() as s:
            r=self.make_order(s);verify(s,r.id,"10","",at(7))
            report,_=generate_report(s,DEMO_DAY,at(8)); self.assertIn("No exceptions",report.body)
    def test_resolution_after_report_and_frozen_snapshot(self):
        with self.factory.begin() as s:
            r=self.make_order(s);verify(s,r.id,"8","Missing",at(7))
            with self.assertRaises(RuleError): resolve(s,r.id,"Prepared",at(7,59))
            report,_=generate_report(s,DEMO_DAY,at(8)); original=report.body
            resolve(s,r.id,"Replacement sent",at(8,5))
            self.assertEqual(status(r),"RESOLVED");self.assertEqual(report.body,original)
            with self.assertRaises(RuleError): verify(s,r.id,"10","",at(7,59))
    def test_invalid_quantity(self):
        for v in ["-1","nan","inf","1.1234","100001","oops"]:
            with self.assertRaises(RuleError):quantity(v)
        self.assertEqual(quantity("0.125"),125);self.assertEqual(units(-125),"-0.125")
    def test_audit_events(self):
        with self.factory.begin() as s:
            r=self.make_order(s); verify(s,r.id,"9","Missing",at(7))
            generate_report(s,DEMO_DAY,at(8));resolve(s,r.id,"Replacement sent",at(8))
            self.assertEqual([a.action for a in s.scalars(select(Audit).order_by(Audit.id))],
                             ["ORDER_CREATED","DELIVERY_VERIFIED","REPORT_GENERATED","DISCREPANCY_RESOLVED"])
    def test_mail_disabled_and_once(self):
        sent=[]
        with self.factory.begin() as s:
            self.make_order(s);r,_=generate_report(s,DEMO_DAY,at(8));rid=r.id
        def fake(subject,body): sent.append(subject)
        self.assertEqual(dispatch(self.factory,rid,fake,False),"simulated_outbox")
        self.assertEqual(sent,[])
        self.assertEqual(dispatch(self.factory,rid,fake,True),"sent")
        self.assertEqual(dispatch(self.factory,rid,fake,True),"already_claimed")
        self.assertEqual(len(sent),1)
    def test_ambiguous_smtp_not_retried(self):
        with self.factory.begin() as s:
            self.make_order(s);r,_=generate_report(s,DEMO_DAY,at(8));rid=r.id
        def fail(*args): raise TimeoutError("Mock timeout")
        self.assertEqual(dispatch(self.factory,rid,fail,True),"delivery_unknown")
        self.assertEqual(dispatch(self.factory,rid,fail,True),"already_claimed")

class WebTests(unittest.TestCase):
    def setUp(self):
        self.app=create_app("sqlite:///:memory:")
        self.client=self.app.test_client()
        self.csrf=sign_in(self.client,"admin")
    def login_as(self,username):
        self.csrf=sign_in(self.client,username)
    def test_all_views(self):
        for view in ["dashboard","orders","delivery","exceptions","report","audit"]:
            self.assertEqual(self.client.get("/?view="+view).status_code,200)
    def test_clock_and_report(self):
        r=self.client.post("/clock",data={"csrf":self.csrf,"time":"08:00","view":"report"},follow_redirects=True)
        self.assertIn(b"Simulated Outbox",r.data)
        self.assertIn(b"NOT VERIFIED",r.data)
    def test_csrf(self):
        self.assertEqual(self.client.post("/clock",data={"time":"08:00"}).status_code,400)
    def test_seed_50_rows_ten_per_location(self):
        factory=self.app.extensions["inventory_sessions"]
        with factory.begin() as s:
            for store in s.scalars(select(Store)):
                records=s.scalars(select(Stock).where(Stock.store_id==store.id)).all()
                self.assertEqual(len(records),10)
            self.assertEqual(len(s.scalars(select(Store)).all()),5)
            self.assertEqual(len(s.scalars(select(Product)).all()),12)
            self.assertEqual(len(s.scalars(select(Stock)).all()),50)
    def test_location_filter(self):
        self.login_as("harbour")
        response=self.client.get("/?view=delivery&location=Harbour")
        self.assertIn(b"1 store row",response.data)
        self.assertIn(b"10 stock lines",response.data)
        self.assertIn(b"Actual quantity for Harbour",response.data)
        self.assertNotIn(b"Actual quantity for Market",response.data)
        self.assertNotIn(b"Actual quantity for Riverside",response.data)
    def test_query_and_status_filter(self):
        response=self.client.get("/?view=delivery&q=GRN-01&status=SHORTAGE")
        self.assertIn(b"2 stock lines",response.data)
        self.assertIn(b'data-store-row="Harbour"',response.data)
        self.assertNotIn(b'data-store-row="Market"',response.data)
    def test_analytics_update_after_verification(self):
        factory=self.app.extensions["inventory_sessions"]
        with factory.begin() as s:
            rid=s.scalar(select(Stock.id).where(Stock.verified==False))
            record=s.get(Stock,rid)
            qty=units(record.ordered)
        self.assertIsNotNone(rid)
        self.login_as("harbour")
        result=self.client.post(f"/verify/{rid}",data={"csrf":self.csrf,"delivered":qty,"notes":""},follow_redirects=True)
        self.assertIn(b"Saved successfully",result.data)
        self.login_as("admin")
        self.assertIn(b"46 of 50 lines physically checked",self.client.get("/").data)
    def test_export_frozen_report(self):
        self.assertEqual(self.client.get("/export").status_code,404)
        self.client.post("/clock",data={"csrf":self.csrf,"time":"08:00","view":"report"},follow_redirects=True)
        result=self.client.get("/export")
        self.assertEqual(result.status_code,200)
        self.assertIn("attachment",result.headers["Content-Disposition"])
        records=list(csv.DictReader(io.StringIO(result.data.decode())))
        self.assertEqual(len(records),15)
        self.assertTrue(all(r["type"]!="UNVERIFIED" for r in records))
    def test_new_item_order(self):
        self.login_as("harbour")
        self.client.post("/clock",data={"csrf":self.csrf,"time":"06:45","view":"orders"})
        factory=self.app.extensions["inventory_sessions"]
        with factory.begin() as s:
            store_id=s.scalar(select(Store.id))
            product_id=s.scalar(select(Product.id).where(Product.sku=="VEG-11"))
        result=self.client.post("/order",data={"csrf":self.csrf,"store":store_id,"product":product_id,"ordered":"3.5"},follow_redirects=True)
        self.assertIn(b"Saved successfully",result.data)
        self.assertIn(b"11 stock lines",result.data)

    def store_data(self, name="Harbour"):
        self.login_as(name.lower())
        factory=self.app.extensions["inventory_sessions"]
        with factory.begin() as s:
            st=s.scalar(select(Store).where(Store.name==name))
            rows=s.scalars(select(Stock).where(Stock.store_id==st.id)).all()
            data={"csrf":self.csrf,"store":st.id,"location":st.name,"confirmed":"yes"}
            for r in rows:
                data[f"actual_{r.id}"]=units(r.ordered)
                data[f"notes_{r.id}"]=""
            return st.id, rows, data

    def test_matrix_five_store_rows(self):
        for view in ("orders","delivery"):
            response=self.client.get("/?view="+view)
            self.assertEqual(response.data.count(b"data-store-row="),5)
            self.assertIn(b"50 stock lines",response.data)

    def test_complete_store_verification(self):
        sid, rows, data=self.store_data()
        result=self.client.post("/verify-store",data=data,follow_redirects=True)
        self.assertIn(b"Saved successfully", result.data)
        with self.app.extensions["inventory_sessions"].begin() as s:
            saved=s.scalars(select(Stock).where(Stock.store_id==sid)).all()
            self.assertTrue(all(r.verified and r.delivered==r.ordered for r in saved))

    def test_batch_rollback_when_note_missing(self):
        sid, rows, data=self.store_data()
        last=rows[-1]
        data[f"actual_{last.id}"]="0"
        before=[(r.id,r.delivered,r.verified,r.notes) for r in rows]
        result=self.client.post("/verify-store",data=data,follow_redirects=True)
        self.assertIn(b"Please add a note",result.data)
        with self.app.extensions["inventory_sessions"].begin() as s:
            saved=s.scalars(select(Stock).where(Stock.store_id==sid)).all()
            self.assertEqual([(r.id,r.delivered,r.verified,r.notes) for r in saved],before)

    def test_batch_requires_all_records_and_confirmation(self):
        sid, rows, data=self.store_data()
        data.pop(f"actual_{rows[0].id}")
        result=self.client.post("/verify-store",data=data,follow_redirects=True)
        self.assertIn(b"check every ordered product",result.data)
        data["confirmed"]=""
        result=self.client.post("/verify-store",data=data,follow_redirects=True)
        self.assertIn(b"Confirm all listed products",result.data)

    def test_batch_verify_deadline(self):
        sid, rows, data=self.store_data()
        self.client.post("/clock",data={"csrf":self.csrf,"time":"08:00"})
        result=self.client.post("/verify-store",data=data,follow_redirects=True)
        self.assertIn(b"only available",result.data)

    def test_batch_order_two_products(self):
        self.login_as("harbour")
        self.client.post("/clock",data={"csrf":self.csrf,"time":"06:45"})
        factory=self.app.extensions["inventory_sessions"]
        with factory.begin() as s:
            sid=s.scalar(select(Store.id))
            ids=s.scalars(select(Product.id).where(Product.sku.in_(["VEG-11","DRS-12"]))).all()
        data={"csrf":self.csrf,"store":sid}
        data.update({f"qty_{pid}":"2" for pid in ids})
        result=self.client.post("/order-store",data=data,follow_redirects=True)
        self.assertIn(b"12 stock lines",result.data)
        with factory.begin() as s:
            rows=s.scalars(select(Stock).where(Stock.store_id==sid,Stock.product_id.in_(ids))).all()
            self.assertEqual(len(rows),2)
            self.assertTrue(all(r.ordered==r.delivered==2000 and not r.verified for r in rows))

    def test_clean_store_excluded_from_discrepancies(self):
        sid, rows, data=self.store_data()
        self.client.post("/verify-store",data=data)
        self.login_as("kitchen")
        result=self.client.get("/?view=exceptions")
        self.assertIn(b"4 affected stores",result.data)
        self.assertNotIn(b"<strong>Harbour</strong>",result.data)

if __name__=="__main__": unittest.main()
