"""Read-only preparation and dispatch projection of the frozen daily digest."""
from collections import defaultdict
from decimal import Decimal
import hashlib
import json

def display_qty(value):
    return format(value, "f").rstrip("0").rstrip(".") if value % 1 else str(int(value))

def kitchen_summary(snapshot):
    records = json.loads(snapshot)
    shortages = [r for r in records if r["type"] == "SHORTAGE" and Decimal(r["variance"]) < 0]
    stores = sorted({r["store"] for r in shortages})
    products = {}
    dispatch = defaultdict(list)
    for r in shortages:
        key = (r["sku"], r["product"], r["unit"])
        item = products.setdefault(key, defaultdict(Decimal))
        missing = -Decimal(r["variance"])
        item[r["store"]] += missing
        dispatch[r["store"]].append({**r, "missing": display_qty(missing)})
    preparation = []
    for (sku, name, unit), quantities in sorted(products.items(), key=lambda x: (x[0][1],x[0][0])):
        preparation.append({"sku":sku,"product":name,"unit":unit,
                            "cells":{st:display_qty(q) for st,q in quantities.items()},
                            "total":display_qty(sum(quantities.values(),Decimal(0)))})
    return {"stores":stores, "preparation":preparation,
            "dispatch":[{"store":st,"items":sorted(dispatch[st],key=lambda r:r["product"])} for st in stores],
            "shortage_count":len(shortages),
            "overdeliveries":[r for r in records if r["type"] == "OVERDELIVERY"],
            "unchecked":[r for r in records if r["type"] == "UNVERIFIED"],
            "check_key":hashlib.sha256(snapshot.encode()).hexdigest()}
