"""Inventory workflow, database and scheduled report creation."""
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo
import json
import os
from kitchen_report import kitchen_summary
from sqlalchemy import (create_engine, ForeignKey, String, Integer, Text, UniqueConstraint,
                        select, Date, DateTime, Boolean)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
from sqlalchemy.exc import IntegrityError

LONDON = ZoneInfo("Europe/London")
OPEN, CLOSE = time(7), time(8)
DEMO_DAY = date(2026, 12, 28)

class RuleError(ValueError):
    pass

class Base(DeclarativeBase):
    pass

class Store(Base):
    __tablename__ = "stores"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)

class Product(Base):
    __tablename__ = "products"
    id: Mapped[int] = mapped_column(primary_key=True)
    sku: Mapped[str] = mapped_column(String(24), unique=True)
    name: Mapped[str] = mapped_column(String(80))
    unit: Mapped[str] = mapped_column(String(10))

class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(80), unique=True)
    password_hash: Mapped[str] = mapped_column(String(256))
    role: Mapped[str] = mapped_column(String(16))
    store_id: Mapped[int | None] = mapped_column(ForeignKey("stores.id"), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    demo_account: Mapped[bool] = mapped_column(Boolean, default=False)

class Stock(Base):
    __tablename__ = "stock"
    __table_args__ = (UniqueConstraint("business_date", "store_id", "product_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    business_date: Mapped[date] = mapped_column(Date)
    store_id: Mapped[int] = mapped_column(ForeignKey("stores.id"))
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    ordered: Mapped[int] = mapped_column(Integer)
    delivered: Mapped[int] = mapped_column(Integer)
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    notes: Mapped[str] = mapped_column(Text, default="")
    reviewed_at: Mapped[str] = mapped_column(String(35), default="")
    resolved: Mapped[bool] = mapped_column(Boolean, default=False)
    resolution: Mapped[str] = mapped_column(Text, default="")

class Report(Base):
    __tablename__ = "reports"
    id: Mapped[int] = mapped_column(primary_key=True)
    business_date: Mapped[date] = mapped_column(Date, unique=True)
    generated_at: Mapped[str] = mapped_column(String(35))
    subject: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    snapshot: Mapped[str] = mapped_column(Text)
    delivery_state: Mapped[str] = mapped_column(String(25), default="simulated_outbox")

class Audit(Base):
    __tablename__ = "audit"
    id: Mapped[int] = mapped_column(primary_key=True)
    business_date: Mapped[date] = mapped_column(Date)
    at: Mapped[str] = mapped_column(String(35))
    action: Mapped[str] = mapped_column(String(40))
    details: Mapped[str] = mapped_column(Text)

def clock():
    return datetime.now(LONDON)

def db_url():
    raw = os.environ.get("DATABASE_URL", "sqlite:///stockflow_v4.db")
    if raw.startswith("postgres://"):
        raw = raw.replace("postgres://", "postgresql+psycopg://", 1)
    elif raw.startswith("postgresql://"):
        raw = raw.replace("postgresql://", "postgresql+psycopg://", 1)
    return raw

def create_db(url=None):
    engine = create_engine(url or db_url(), pool_pre_ping=True)
    Base.metadata.create_all(engine)
    return sessionmaker(engine, expire_on_commit=False)

def quantity(value):
    try:
        q = Decimal(str(value))
        if not q.is_finite() or q < 0 or q > 100000 or q != q.quantize(Decimal("0.001")):
            raise ValueError
        return int(q * 1000)
    except (InvalidOperation, ValueError, TypeError, OverflowError):
        raise RuleError("Enter a non-negative quantity up to 100,000, with at most 3 decimal places.")

def units(value):
    return f"{Decimal(value)/1000:f}".rstrip("0").rstrip(".") if value % 1000 else str(value//1000)

def variance_pct(row):
    if row.ordered == 0:
        return None
    return round((row.delivered - row.ordered)*100/row.ordered, 2)

def note_clean(value, required=False):
    note = str(value or "").strip()
    if required and not note:
        raise RuleError("Please add a note explaining the difference.")
    if len(note) > 500:
        raise RuleError("Notes must be 500 characters or fewer.")
    return note

def audit(s, day, now, action, details):
    s.add(Audit(business_date=day, at=now.isoformat(timespec="seconds"),
                action=action, details=details))

def get_report(s, day):
    return s.scalar(select(Report).where(Report.business_date == day))

def in_window(now):
    local = now.astimezone(LONDON)
    return OPEN <= local.time() < CLOSE

def is_locked(s, day, now):
    return now.astimezone(LONDON).date() != day or now.astimezone(LONDON).time() >= CLOSE or get_report(s, day) is not None

def order(s, day, store_id, product_id, ordered, now):
    if now.astimezone(LONDON).date() != day or now.astimezone(LONDON).time() >= OPEN or get_report(s, day):
        raise RuleError("Orders for this demo day must be submitted before 07:00 London time.")
    if not s.get(Store, store_id) or not s.get(Product, product_id):
        raise RuleError("Choose a valid store and product.")
    ordered = quantity(ordered)
    if s.scalar(select(Stock).where(Stock.business_date==day, Stock.store_id==store_id, Stock.product_id==product_id)):
        raise RuleError("This store and product already have an order for the selected date.")
    r = Stock(business_date=day, store_id=store_id, product_id=product_id,
              ordered=ordered, delivered=ordered, verified=False)
    s.add(r)
    s.flush()
    audit(s, day, now, "ORDER_CREATED", f"Stock #{r.id}: ordered {units(ordered)}; delivery copy created, unverified.")
    return r

def verify(s, row_id, delivered, notes, now):
    r = s.get(Stock, row_id)
    if r is None:
        raise RuleError("Stock record not found.")
    if not in_window(now) or is_locked(s, r.business_date, now):
        raise RuleError("Delivery verification is only available 07:00–07:59 London time, before the daily report.")
    actual = quantity(delivered)
    notes = note_clean(notes, required=actual != r.ordered)
    r.delivered, r.verified, r.notes = actual, True, notes
    r.reviewed_at = now.isoformat(timespec="seconds")
    audit(s, r.business_date, now, "DELIVERY_VERIFIED", f"Stock #{r.id}: actual {units(actual)}, variance {units(actual-r.ordered)}.")
    return r

def order_store(s, day, store_id, quantities, now):
    """Add all supplied new product quantities in one transaction."""
    if not quantities:
        raise RuleError("Enter at least one new product quantity.")
    for product_id, qty in quantities.items():
        order(s, day, store_id, product_id, qty, now)
    audit(s, day, now, "STORE_ORDER_SUBMITTED",
          f"Store #{store_id}: {len(quantities)} new product lines.")

def verify_store(s, day, store_id, entries, now):
    """All current order lines must be checked in a single store submission."""
    records = s.scalars(select(Stock).where(Stock.business_date==day,
                         Stock.store_id==store_id)).all()
    if not records or set(entries) != {r.id for r in records}:
        raise RuleError("Please reload the store form and check every ordered product.")
    for r in records:
        actual, notes = entries[r.id]
        verify(s, r.id, actual, notes, now)
    audit(s, day, now, "STORE_DELIVERY_SUBMITTED",
          f"Store #{store_id}: {len(records)} product lines physically checked.")

def rows_for(s, day):
    return s.execute(select(Stock, Store, Product).join(Store, Stock.store_id==Store.id)
                     .join(Product, Stock.product_id==Product.id).where(Stock.business_date==day)
                     .order_by(Store.name, Product.name)).all()

def status(row):
    if not row.verified:
        return "UNVERIFIED"
    if row.delivered == row.ordered:
        return "MATCH"
    if row.resolved:
        return "RESOLVED"
    return "SHORTAGE" if row.delivered < row.ordered else "OVERDELIVERY"

def snapshot_rows(s, day):
    out = []
    for r, store, product in rows_for(s, day):
        if not r.verified or r.delivered != r.ordered:
            out.append({"id":r.id, "store":store.name, "sku":product.sku, "product":product.name,
                        "unit": product.unit, "ordered":units(r.ordered),
                        "delivered":units(r.delivered) if r.verified else None,
                        "variance":units(r.delivered-r.ordered) if r.verified else None,
                        "type":status(r), "notes":r.notes if r.verified else "Physical delivery not confirmed."})
    return out

def kitchen_email_content(day, snapshot):
    """Render only actionable quantities from the immutable 08:00 snapshot."""
    summary=kitchen_summary(snapshot)
    def send_qty(qty, unit):
        label=unit+"s" if unit in ("bottle","pack") and Decimal(qty)!=1 else unit
        return f"{qty} {label}"
    subject=f"Morning Stock Discrepancies — {day.strftime('%d %B %Y')}"
    lines=["Please prepare and dispatch the following confirmed missing stock.", "",
           "TOTAL STOCK REQUIRED — CONFIRMED SHORTAGE ONLY", "Item | Quantity"]
    if summary["preparation"]:
        for item in summary["preparation"]:
            lines.append(f"{item['product']} | {send_qty(item['total'],item['unit'])}")
    else:
        lines.append("No replacement stock required.")
        if not summary["overdeliveries"] and not summary["unchecked"]:
            lines.append("No exceptions.")
    lines += ["", "STORE DISPATCH LIST", "Store | Missing stock"]
    for group in summary["dispatch"]:
        items=", ".join(f"{r['product']} {send_qty(r['missing'],r['unit'])}" for r in group["items"])
        lines.append(f"{group['store']} | {items}")
    if not summary["dispatch"]:
        lines.append("No dispatch required.")
    notes=[(g["store"],r["product"],r["notes"]) for g in summary["dispatch"]
           for r in g["items"] if r["notes"]]
    if notes:
        lines += ["", "STORE NOTES"]
        for store, product, note in notes:
            lines.append(f"{store} — {product}: {note}")
    for title, records in (
        ("NOT VERIFIED — contact store before action",summary["unchecked"]),
        ("OVERDELIVERY — review separately, no replacement needed",summary["overdeliveries"]),
    ):
        if records:
            lines += ["",title]
            for store in sorted({r["store"] for r in records}):
                items=", ".join(r["product"] for r in records if r["store"]==store)
                lines.append(f"{store} | {items}")
    lines += ["", "Review detailed discrepancies and record dispatch updates in StockFlow.",
              "Automatically generated for the 08:00 AM London reporting cutoff."]
    return subject,"\n".join(lines)

def generate_report(s, day, now):
    local = now.astimezone(LONDON)
    if local.date() != day or local.time() < CLOSE:
        raise RuleError("The daily report cannot be generated before 08:00 London time.")
    existing = get_report(s, day)
    if existing:
        return existing, False
    if not rows_for(s, day):
        raise RuleError("No stock orders exist for this business date.")
    snapshot = json.dumps(snapshot_rows(s, day))
    subject,body=kitchen_email_content(day,snapshot)
    report = Report(business_date=day, generated_at=local.isoformat(timespec="seconds"),
                    subject=subject, body=body, snapshot=snapshot,
                    delivery_state="simulated_outbox")
    # Database uniqueness protects against repeated scheduler runs. The savepoint
    # preserves outer transaction state if a concurrent task already inserted it.
    try:
        with s.begin_nested():
            s.add(report)
            s.flush()
    except IntegrityError:
        existing = get_report(s, day)
        if existing:
            return existing, False
        raise
    audit(s, day, now, "REPORT_GENERATED", f"Report #{report.id}: {len(json.loads(snapshot))} exception/unverified lines. Stored in simulated email outbox.")
    return report, True

def resolve(s, row_id, notes, now):
    r = s.get(Stock, row_id)
    if not r or not r.verified or r.delivered == r.ordered:
        raise RuleError("Only a verified discrepancy can be resolved.")
    if not get_report(s, r.business_date) or now.astimezone(LONDON).time() < CLOSE:
        raise RuleError("Kitchen actions start after the 08:00 report.")
    if r.resolved:
        raise RuleError("This discrepancy has already been resolved.")
    r.resolution = note_clean(notes, required=True)
    r.resolved = True
    audit(s, r.business_date, now, "DISCREPANCY_RESOLVED", f"Stock #{r.id}: {r.resolution}")
    return r

def seed(s):
    """Deterministic fictional 50-line dataset; preserve existing databases."""
    if s.scalar(select(Store.id).limit(1)):
        return
    stores = [Store(name=x) for x in ("Harbour", "Market", "Riverside", "Garden", "Station")]
    products = [Product(sku=sku,name=name,unit=unit) for sku,name,unit in (
        ("GRN-01","Mixed leaves","kg"),("RCE-02","Brown rice","kg"),
        ("CKN-03","Roast chicken","kg"),("DRS-04","Herb dressing","bottle"),
        ("PCK-05","Salad bowls","pack"),("SLW-06","Carrot slaw","kg"),
        ("VEG-07","Roasted peppers","kg"),("PRO-08","Chickpeas","kg"),
        ("GRN-09","Quinoa","kg"),("TOP-10","Crispy seeds","kg"),
        ("VEG-11","Cherry tomatoes","kg"),("DRS-12","Lemon vinaigrette","bottle"))]
    # Ten ordered products at each location; two additional catalogue items
    # remain available to demonstrate creating a new order before 07:00.
    s.add_all(stores+products); s.flush()
    before = datetime.combine(DEMO_DAY,time(6,45),LONDON)
    check = datetime.combine(DEMO_DAY,time(7,15),LONDON)
    ordered = [
       [12,8,14,6,5,9,6,7,8,3],
       [10,10,16,7,6,8,5,9,7,4],
       [14,12,18,8,7,10,7,8,9,4],
       [9,7,11,5,4,7,4,6,6,2],
       [16,13,20,9,8,11,8,10,12,5],
    ]
    overrides = {
      (0,0):("10","Two kilograms missing; needed before lunch rush."),
      (0,3):("5","One bottle missing from the delivery."),
      (0,4):(None,""), (0,8):("8.5","Extra half kilogram; confirm with kitchen."),
      (1,0):("10.5","Extra half kilogram; confirm with kitchen."),
      (1,2):("13","Three kilograms short; replacement required before service."),
      (1,5):("7","One kilogram short; please send additional stock."),
      (1,7):(None,""),
      (2,1):("11","One kilogram missing; check against pick list."),
      (2,4):(None,""),(2,5):("8","Two kilograms short; please prepare replacement."),
      (2,9):("4.25","Quarter kilogram extra; confirm handling."),
      (3,1):("6","One kilogram missing; check the kitchen pick list."),
      (3,2):("10","One kilogram short; replacement needed."),
      (3,4):("5","One extra packaging pack received."),
      (3,8):(None,""),
      (4,0):("14","Two kilograms missing; please prepare replacement."),
      (4,3):("7","Two dressing bottles missing from the delivery."),
      (4,5):("11.5","Half kilogram extra; confirm handling."),
      (4,9):(None,""),
    }
    for si, store in enumerate(stores):
        for pi, product in enumerate(products[:10]):
            qty=ordered[si][pi]
            actual,note=overrides.get((si,pi),(str(qty),""))
            r=order(s,DEMO_DAY,store.id,product.id,str(qty),before)
            if actual is not None: verify(s,r.id,actual,note,check)


def refresh_demo_email():
    """Explicit local demo-only reformat of the unsent preview; never sends email."""
    if os.environ.get("DEMO_MODE","1")!="1":
        raise RuleError("This refresh command is for a fictional demo database only.")
    factory=create_db()
    try:
        with factory.begin() as s:
            if not s.scalar(select(User.id).where(User.demo_account==True).limit(1)):
                raise RuleError("No fictional demo accounts found. Refusing to change the report.")
            report=get_report(s,DEMO_DAY)
            if not report:
                print("No report yet. The new email will be generated at 08:00.")
                return
            if report.delivery_state!="simulated_outbox":
                raise RuleError("Report has already been claimed or sent. Its original email is preserved.")
            report.subject,report.body=kitchen_email_content(report.business_date,report.snapshot)
            print("Demo email preview refreshed from the saved snapshot. No email sent.")
    finally:
        factory.kw["bind"].dispose()

if __name__=="__main__":
    import sys
    if sys.argv[1:]==["--refresh-demo-email"]:
        refresh_demo_email()
    else:
        print("Usage: python inventory.py --refresh-demo-email")
