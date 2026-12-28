"""Add 30 PRIOR days of deterministic fictional history to the local V4 demo.

Run once from the project folder after stopping app.py:
    python seed_history.py

This is an additive demo-only tool. It skips entire dates that already have
stock or a report, never edits current stock or users, and never sends email.
"""
from datetime import datetime, timedelta, time
from decimal import Decimal
from pathlib import Path
import os
import random
from sqlalchemy import select
from inventory import (create_db, Store, Product, Stock, Report, User, DEMO_DAY,
                       LONDON, order, verify, generate_report, resolve, audit,
                       status, units, RuleError)

STORES = {
    "Harbour":   [12,8,14,6,5,9,6,7,8,3],
    "Market":    [10,10,16,7,6,8,5,9,7,4],
    "Riverside": [14,12,18,8,7,10,7,8,9,4],
    "Garden":    [9,7,11,5,4,7,4,6,6,2],
    "Station":   [16,13,20,9,8,11,8,10,12,5],
}
SKUS = ("GRN-01","RCE-02","CKN-03","DRS-04","PCK-05","SLW-06",
        "VEG-07","PRO-08","GRN-09","TOP-10")
SHORT_NOTES = (
    "Short on delivery; please prepare replacement before service.",
    "Quantity checked against the store order; replacement required.",
    "Missing stock confirmed during the morning check.",
)
EXCESS_NOTES = (
    "Extra stock received; please confirm handling.",
    "Physical count is above the submitted order; kitchen to review.",
)

def at(day,hour,minute=0):
    return datetime.combine(day,time(hour,minute),LONDON)

def seed_history(factory):
    added, skipped, stock_count = [], [], 0
    # One transaction: any failure rolls back the import, not existing data.
    with factory.begin() as s:
        if not s.scalar(select(User.id).where(User.demo_account==True).limit(1)):
            raise RuleError("No fictional demo accounts found; refusing to seed history.")
        stores = {st.name:st for st in s.scalars(select(Store))}
        products = {p.sku:p for p in s.scalars(select(Product))}
        if not set(STORES).issubset(stores) or not set(SKUS).issubset(products):
            raise RuleError("Expected V4 demo catalogue is missing. Run the current demo first.")
        if not s.scalar(select(Stock.id).where(Stock.business_date==DEMO_DAY).limit(1)):
            raise RuleError("Current demo day is missing; refusing to seed history.")
        for offset in range(30,0,-1):
            day=DEMO_DAY-timedelta(days=offset)
            if (s.scalar(select(Stock.id).where(Stock.business_date==day).limit(1))
                or s.scalar(select(Report.id).where(Report.business_date==day).limit(1))):
                skipped.append(day)
                continue
            rng=random.Random(day.toordinal()+20261228)
            # Fictional process improvement over time, with random daily variation.
            progress=(30-offset)/29
            shortage_rate=0.16-0.07*progress+rng.uniform(-0.025,0.025)
            unchecked_rate=0.065-0.035*progress
            overdelivery_rate=0.045
            verified_exceptions=[]
            for name, baselines in STORES.items():
                for sku, baseline in zip(SKUS,baselines):
                    p=products[sku]
                    # Weekdays are busier than weekends in this fictional dataset.
                    factor=Decimal("0.82") if day.weekday()>=5 else Decimal("1.0")
                    variation=Decimal(rng.choice(["-2","-1","0","0","1","2"]))
                    qty=max(1,int(Decimal(baseline)*factor+variation))
                    record=order(s,day,stores[name].id,p.id,str(qty),at(day,6,20))
                    stock_count+=1
                    case=rng.random()
                    if case<unchecked_rate:
                        continue # Copied but explicitly unverified.
                    actual=Decimal(qty)
                    note=""
                    if case<unchecked_rate+shortage_rate:
                        delta=Decimal(rng.choice(["0.5","1","1.5","2","3"]) if p.unit=="kg" else rng.choice(["1","2"]))
                        actual=max(Decimal(0),actual-delta)
                        note=rng.choice(SHORT_NOTES)
                    elif case<unchecked_rate+shortage_rate+overdelivery_rate:
                        delta=Decimal(rng.choice(["0.5","1","1.5"]) if p.unit=="kg" else rng.choice(["1","2"]))
                        actual+=delta
                        note=rng.choice(EXCESS_NOTES)
                    verify(s,record.id,str(actual),note,at(day,7,rng.randint(5,55)))
                    if status(record) in ("SHORTAGE","OVERDELIVERY"):
                        verified_exceptions.append(record)
            report,created=generate_report(s,day,at(day,8))
            if not created:
                raise RuleError("Unexpected existing report; history import rolled back.")
            # Resolution occurs after the frozen 08:00 snapshot, never rewriting it.
            for r in verified_exceptions:
                if rng.random()<0.74:
                    note=("Replacement dispatched in fictional demo."
                          if r.delivered<r.ordered else "Excess stock handling agreed in fictional demo.")
                    resolve(s,r.id,note,at(day,8,rng.randint(10,50)))
            audit(s,day,at(day,9),"DEMO_HISTORY_SEEDED",
                  "Fictional historical data and simulated email report, not employer records.")
            added.append(day)
    return {"added":added,"skipped":skipped,"stock_count":stock_count}

def main():
    if os.environ.get("DEMO_MODE","1")!="1":
        raise SystemExit("History seeding is restricted to fictional demo mode.")
    if os.environ.get("DATABASE_URL") not in (None,"","sqlite:///stockflow_v4.db"):
        raise SystemExit("Refusing custom DATABASE_URL. Use only the local V4 demo database.")
    if not Path("stockflow_v4.db").is_file():
        raise SystemExit("stockflow_v4.db is missing. Run StockFlow V4 first, then stop it.")
    factory=create_db("sqlite:///stockflow_v4.db")
    try:
        result=seed_history(factory)
    finally:
        factory.kw["bind"].dispose()
    print(f"Historical days added: {len(result['added'])}")
    print(f"Existing dates skipped: {len(result['skipped'])}")
    print(f"New stock records: {result['stock_count']}")
    print(f"New daily simulated reports: {len(result['added'])}")
    print(f"History window: {(DEMO_DAY-timedelta(days=30)).isoformat()} to {(DEMO_DAY-timedelta(days=1)).isoformat()}")
    print("Current demo day, accounts and existing reports preserved. No email sent.")

if __name__=="__main__":
    main()
