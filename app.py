"""Flask portfolio demo. Run locally with python app.py."""
from datetime import date, datetime, time, timedelta
from pathlib import Path
import os
import secrets
import csv
import io
import json
from flask import Flask, render_template, request, redirect, url_for, session, flash, abort, Response, g
from kitchen_report import kitchen_summary
from accounts import VIEWS, HOME, seed_users, authenticate, create_user, password_hash, DEMO_USERS
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from inventory import (create_db, seed, Store, Product, Audit, Stock, Report, User, DEMO_DAY, LONDON, clock,
                       rows_for, status, units, variance_pct, order, verify, resolve,
                       generate_report, get_report, RuleError, is_locked, order_store, verify_store, audit)

def create_app(database_url=None, demo=True):
    app=Flask(__name__)
    if not demo and len(os.environ.get("APP_SECRET",""))<32:
        raise RuntimeError("Set APP_SECRET to a random secret of at least 32 characters for non-demo mode.")
    if not demo and not (database_url or os.environ.get("DATABASE_URL")):
        raise RuntimeError("Set DATABASE_URL to a separate non-demo database.")
    app.config.update(SECRET_KEY=os.environ.get("APP_SECRET") or secrets.token_hex(32),
                      DEMO_MODE=demo, MAX_CONTENT_LENGTH=64*1024,
                      SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                      SESSION_COOKIE_SECURE=not demo, PERMANENT_SESSION_LIFETIME=timedelta(hours=8))
    factory=create_db(database_url)
    app.extensions["inventory_sessions"]=factory
    try:
        with factory.begin() as s:
            if demo:
                seed(s)
                seed_users(s)
            elif s.scalar(select(User.id).where(User.demo_account==True).limit(1)):
                raise RuntimeError("Demo accounts detected. Use a separate non-demo database.")
    except Exception:
        factory.kw["bind"].dispose()
        raise

    def now():
        if not demo: return clock()
        value=session.get("demo_time","07:30")
        return datetime.combine(DEMO_DAY,time.fromisoformat(value),LONDON)

    def token():
        if "csrf" not in session: session["csrf"]=secrets.token_urlsafe(24)
        return session["csrf"]

    @app.before_request
    def protect():
        if request.endpoint=="static":
            return
        if request.method=="POST" and not secrets.compare_digest(request.form.get("csrf",""),token()):
            abort(400,"Invalid form token")
        with factory.begin() as s:
            user=s.get(User,session.get("user_id")) if session.get("user_id") is not None else None
            if user and user.active and session.get("version")==user.version and user.role in VIEWS:
                if user.role=="store" and not s.get(Store,user.store_id):
                    user=None
            else:
                user=None
            g.user=user
            g.store_name=s.get(Store,user.store_id).name if user and user.role=="store" else None
        if request.endpoint=="login":
            return
        if not g.user:
            if request.method=="GET": return redirect(url_for("login"))
            abort(401,"Login required.")

    @app.after_request
    def security_headers(response):
        if request.endpoint!="static":
            response.headers["Cache-Control"]="no-store"
        response.headers["X-Content-Type-Options"]="nosniff"
        response.headers["X-Frame-Options"]="DENY"
        return response

    def require_role(*roles):
        if g.user.role not in roles: abort(403,"This action is not allowed for your role.")

    def require_store(store_id):
        require_role("store")
        if store_id!=g.user.store_id: abort(403,"You cannot access another store.")

    def own_row(s, row_id):
        row=s.get(Stock,row_id)
        if not row: abort(404)
        require_store(row.store_id)
        return row

    @app.route("/login",methods=["GET","POST"])
    def login():
        if g.user: return redirect(url_for("dashboard"))
        if request.method=="POST":
            with factory.begin() as s:
                user=authenticate(s,request.form.get("username",""),request.form.get("password",""))
                if user:
                    audit(s,now().date(),now(),"LOGIN",f"User: {user.username} ({user.role})")
                    demo_time=session.get("demo_time","07:30")
                    session.clear()
                    if demo: session["demo_time"]=demo_time
                    session["user_id"]=user.id
                    session["version"]=user.version
                    session.permanent=True
                    return redirect(url_for("dashboard"))
            flash("Invalid username or password.","error")
        return render_template("login.html",csrf=token(),demo=demo,demo_users=DEMO_USERS if demo else {})

    @app.post("/logout")
    def logout():
        with factory.begin() as s:
            audit(s,now().date(),now(),"LOGOUT",f"User: {g.user.username} ({g.user.role})")
        demo_time=session.get("demo_time","07:30")
        session.clear()
        if demo: session["demo_time"]=demo_time
        return redirect(url_for("login"))

    def report_date(current):
        raw=request.args.get("date","")
        if not raw: return current.date()
        try:
            selected=date.fromisoformat(raw)
        except ValueError:
            abort(400,"Select a valid report date.")
        if selected > current.date():
            abort(400,"A report date cannot be in the future.")
        return selected

    @app.get("/")
    def dashboard():
        view=request.args.get("view",HOME[g.user.role])
        if view not in VIEWS[g.user.role]: abort(403,"This view is not available for your role.")
        current=now(); day=current.date()
        with factory.begin() as s:
            rows=rows_for(s,day)
            # Simulate the scheduled job on demo requests at/after 08:00.
            if demo and current.time()>=time(8) and rows:
                generate_report(s,day,current)
            report=get_report(s,day)
            if g.user.role=="store": rows=[(r,st,p) for r,st,p in rows if r.store_id==g.user.store_id]
            data=[{"id":r.id,"store_id":store.id,"product_id":p.id,"store":store.name,"product":p.name,"sku":p.sku,"unit":p.unit,
                   "ordered":units(r.ordered),"delivered":units(r.delivered),"verified":r.verified,
                   "variance":units(r.delivered-r.ordered) if r.verified else None,
                   "pct":variance_pct(r) if r.verified else None,"status":status(r),"notes":r.notes,
                   "resolution":r.resolution,"reviewed_at":r.reviewed_at} for r,store,p in rows]
            stores=s.scalars(select(Store).order_by(Store.name)).all()
            if g.user.role=="store": stores=[st for st in stores if st.id==g.user.store_id]
            products=s.scalars(select(Product).order_by(Product.name)).all()
            audits=s.scalars(select(Audit).where(Audit.business_date==day).order_by(Audit.id.desc()).limit(100)).all() if g.user.role=="admin" else []
            phase="Ordering" if current.time()<time(7) else "Verification open" if current.time()<time(8) and not report else "Reporting locked"
            allow_order=g.user.role=="store" and current.time()<time(7) and not report
            allow_verify=g.user.role=="store" and time(7)<=current.time()<time(8) and not report
            stats={"total":len(data),"verified":sum(x["verified"] for x in data),
                   "exceptions":sum(x["status"] in ("SHORTAGE","OVERDELIVERY","RESOLVED") for x in data),
                   "open":sum(x["status"] in ("SHORTAGE","OVERDELIVERY") for x in data),
                   "unverified":sum(not x["verified"] for x in data)}
            stats["matched"]=sum(x["status"]=="MATCH" for x in data)
            stats["shortage"]=sum(x["status"]=="SHORTAGE" for x in data)
            stats["overdelivery"]=sum(x["status"]=="OVERDELIVERY" for x in data)
            stats["resolved"]=sum(x["status"]=="RESOLVED" for x in data)
            stats["verification_rate"]=round(100*stats["verified"]/stats["total"]) if stats["total"] else 0
            stats["match_rate"]=round(100*stats["matched"]/stats["verified"]) if stats["verified"] else 0
            stats["exception_rate"]=round(100*stats["exceptions"]/stats["verified"]) if stats["verified"] else 0
            store_stats=[]
            for store in stores:
                items=[x for x in data if x["store"]==store.name]
                count=len(items)
                summary={ "name":store.name,"total":count,"verified":sum(x["verified"] for x in items),
                          "matched":sum(x["status"]=="MATCH" for x in items),
                          "shortage":sum(x["status"]=="SHORTAGE" for x in items),
                          "overdelivery":sum(x["status"]=="OVERDELIVERY" for x in items),
                          "resolved":sum(x["status"]=="RESOLVED" for x in items),
                          "unverified":sum(not x["verified"] for x in items) }
                summary["open"]=summary["shortage"]+summary["overdelivery"]
                summary["verification_rate"]=round(100*summary["verified"]/count) if count else 0
                store_stats.append(summary)
            location=request.args.get("location","")
            if g.user.role=="store":
                if location and location!=g.store_name: abort(403,"You cannot access another store.")
                location=g.store_name
            filter_status="" if view=="orders" and g.user.role=="kitchen" else request.args.get("status","")
            search=request.args.get("q","").strip()[:100]
            visible=[x for x in data if (not location or x["store"]==location)
                     and (not filter_status or x["status"]==filter_status)
                     and (not search or search.casefold() in (x["product"]+" "+x["sku"]+" "+x["store"]).casefold())]
            if view=="exceptions":
                visible=[x for x in visible if x["status"] in ("SHORTAGE","OVERDELIVERY","RESOLVED")]
            # Prioritize unverified records and material shortages (>= 20% is a
            # demo severity convention; not a claim about the original business).
            if view in ("dashboard","exceptions"):
                rank=lambda x: (0 if x["status"]=="UNVERIFIED" else 1 if x["status"]=="SHORTAGE" and x["pct"] is not None and x["pct"]<=-20 else 2 if x["status"]=="SHORTAGE" else 3 if x["status"]=="OVERDELIVERY" else 4)
                visible.sort(key=lambda x:(rank(x),x["store"],x["product"]))
            # Pivot normalized rows into one display row per location.
            columns=[p for p in products if any(x["product_id"]==p.id for x in visible)]
            matrix=[{"name":st.name,"id":st.id,"cells":{x["product_id"]:x for x in visible if x["store_id"]==st.id}}
                    for st in stores if any(x["store_id"]==st.id for x in visible)]
            selected=next((st for st in stores if st.name==location),None)
            form_rows=[x for x in data if selected and x["store_id"]==selected.id]
            order_cells={x["product_id"]:x for x in form_rows}
            pending=[{"name":st.name,"count":sum(x["store_id"]==st.id and not x["verified"] for x in data)}
                     for st in stores]
            groups=[{"name":st.name,"rows":[x for x in visible if x["store_id"]==st.id and x["status"] in ("SHORTAGE","OVERDELIVERY","RESOLVED")]}
                    for st in stores]
            groups=[g for g in groups if g["rows"]]
            selected_report_day=report_date(current) if view in ("report","store_report","admin_report") else day
            store_history=[]
            if view=="store_report":
                history=s.execute(select(Stock,Product).join(Product,Stock.product_id==Product.id)
                    .where(Stock.store_id==g.user.store_id,Stock.business_date==selected_report_day)
                    .order_by(Product.name)).all()
                store_history=[{"product":p.name,"sku":p.sku,"unit":p.unit,"ordered":units(r.ordered),
                                "delivered":units(r.delivered) if r.verified else None,"status":status(r),
                                "variance":units(r.delivered-r.ordered) if r.verified else None,
                                "notes":r.notes,"resolution":r.resolution} for r,p in history]
            admin_history=[]
            if view=="admin_report":
                history=rows_for(s,selected_report_day)
                for st in stores:
                    items=[r for r,location_,p in history if location_.id==st.id]
                    if not items: continue
                    verified=sum(r.verified for r in items)
                    matched=sum(r.verified and r.delivered==r.ordered for r in items)
                    admin_history.append({"store":st.name,"total":len(items),"verified":verified,"matched":matched,
                        "shortage":sum(status(r)=="SHORTAGE" for r in items),
                        "overdelivery":sum(status(r)=="OVERDELIVERY" for r in items),
                        "resolved":sum(status(r)=="RESOLVED" for r in items),
                        "unchecked":len(items)-verified,
                        "accuracy":round(100*matched/verified,1) if verified else None})
            accounts=s.scalars(select(User).order_by(User.username)).all() if view=="users" else []
            # Consolidated orders use the full filtered store scope and exact stored units.
            order_totals=[{"product":p.name,"unit":p.unit,
                           "total":units(sum(r.ordered for r,st,pr in rows if pr.id==p.id))}
                          for p in products if any(pr.id==p.id for r,st,pr in rows)] if view=="orders" and g.user.role=="kitchen" else []
            available_dates=[]
            if view=="report":
                report=get_report(s,selected_report_day)
                available_dates=s.scalars(select(Report.business_date).where(Report.business_date<=day).order_by(Report.business_date.desc())).all()
            return render_template("index.html",view=view,current=current,phase=phase,rows=visible,
                 stores=stores,products=products,audits=audits,report=report,stats=stats,
                 store_stats=store_stats,location=location,filter_status=filter_status,search=search,
                 allow_order=allow_order,allow_verify=allow_verify,demo=demo,csrf=token(),
                 matrix=matrix,columns=columns,selected=selected,form_rows=form_rows,order_cells=order_cells,pending=pending,groups=groups,
                 kitchen=kitchen_summary(report.snapshot) if view=="report" and report else None,
                 report_day=selected_report_day,available_dates=available_dates,
                 store_history=store_history,admin_history=admin_history,accounts=accounts,order_totals=order_totals,allowed_views=VIEWS[g.user.role])

    @app.get("/export")
    def export_report():
        require_role("kitchen","admin")
        current=now()
        with factory.begin() as s:
            report=get_report(s,report_date(current))
            if report is None:
                abort(404,"The daily report is not yet available.")
            snapshot=json.loads(report.snapshot)
            out=io.StringIO(newline="")
            fields=["store","sku","product","unit","ordered","delivered","variance","type","notes"]
            writer=csv.DictWriter(out,fieldnames=fields,extrasaction="ignore")
            writer.writeheader()
            def safe(value):
                # Protect spreadsheet users against formula injection in free text.
                if isinstance(value,str) and value.lstrip().startswith(("=","+","-","@")):
                    return "'"+value
                return value
            for row in snapshot:
                if row["type"]=="UNVERIFIED": continue
                writer.writerow({k:safe(v) if k in ("store","sku","product","notes","type","unit") else v for k,v in row.items()})
            filename=f"stockflow-discrepancies-{report.business_date.isoformat()}.csv"
            return Response(out.getvalue(),mimetype="text/csv",headers={"Content-Disposition":f'attachment; filename="{filename}"'})

    def action(view, handler):
        try:
            with factory.begin() as s:
                handler(s)
                audit(s,now().date(),now(),"USER_ACTION",f"{g.user.username} ({g.user.role}) — {request.endpoint}")
            flash("Saved successfully.","success")
        except (RuleError, IntegrityError, ValueError, KeyError) as exc:
            flash(str(exc) if isinstance(exc,RuleError) else "Invalid or duplicate record; please check your entries.","error")
        return redirect(url_for("dashboard",view=view,location=request.form.get("location",""),status=request.form.get("status",""),q=request.form.get("q","")))

    @app.post("/clock")
    def set_clock():
        if not demo: abort(404)
        value=request.form.get("time")
        if value not in ("06:45","07:00","07:30","07:59","08:00","08:30"): abort(400)
        session["demo_time"]=value
        view=request.form.get("view",HOME[g.user.role])
        if view not in VIEWS[g.user.role]: view=HOME[g.user.role]
        return redirect(url_for("dashboard",view=view))

    @app.post("/order")
    def add_order():
        require_role("store")
        def handler(s):
            sid=int(request.form["store"]); require_store(sid)
            order(s,now().date(),sid,int(request.form["product"]),request.form["ordered"],now())
        return action("orders",handler)

    @app.post("/order-store")
    def submit_store_order():
        require_role("store")
        def handler(s):
            sid=int(request.form["store"]); require_store(sid)
            values={int(k[4:]):v for k,v in request.form.items() if k.startswith("qty_") and v.strip()}
            order_store(s,now().date(),sid,values,now())
        return action("orders",handler)

    @app.post("/verify-store")
    def submit_store_delivery():
        require_role("store")
        def handler(s):
            sid=int(request.form["store"]); require_store(sid)
            if request.form.get("confirmed")!="yes":
                raise RuleError("Confirm all listed products were physically checked.")
            entries={int(k[7:]):(v,request.form.get("notes_"+k[7:],"")) for k,v in request.form.items() if k.startswith("actual_")}
            # Check every posted row ID, not just the store ID in the form.
            for rid in entries: own_row(s,rid)
            verify_store(s,now().date(),sid,entries,now())
        return action("delivery",handler)

    @app.post("/verify/<int:row_id>")
    def check_delivery(row_id):
        require_role("store")
        def handler(s):
            own_row(s,row_id)
            verify(s,row_id,request.form["delivered"],request.form.get("notes"),now())
        return action("delivery",handler)

    @app.post("/resolve/<int:row_id>")
    def resolve_row(row_id):
        require_role("kitchen")
        return action("exceptions",lambda s: resolve(s,row_id,request.form.get("resolution"),now()))

    @app.post("/users/create")
    def new_account():
        require_role("admin")
        def handler(s):
            u=create_user(s,request.form.get("username",""),request.form.get("password",""),
                          request.form.get("role",""),int(request.form.get("store") or 0))
            audit(s,now().date(),now(),"ACCOUNT_CREATED",f"{g.user.username} created {u.username} ({u.role})")
        return action("users",handler)

    @app.post("/users/<int:uid>/status")
    def account_status(uid):
        require_role("admin")
        def handler(s):
            u=s.get(User,uid)
            if not u: abort(404)
            if u.id==g.user.id: raise RuleError("You cannot disable your own active account.")
            u.active=not u.active
            u.version+=1
            audit(s,now().date(),now(),"ACCOUNT_STATUS",f"{g.user.username} changed {u.username}: active={u.active}")
        return action("users",handler)

    @app.post("/users/<int:uid>/password")
    def reset_password(uid):
        require_role("admin")
        def handler(s):
            u=s.get(User,uid)
            if not u: abort(404)
            u.password_hash=password_hash(request.form.get("password",""))
            u.version+=1
            audit(s,now().date(),now(),"PASSWORD_RESET",f"{g.user.username} reset {u.username}")
        return action("users",handler)

    return app

if __name__=="__main__":
    app=create_app(demo=os.environ.get("DEMO_MODE","1")=="1")
    app.run(host="127.0.0.1",port=int(os.environ.get("PORT","5000")),debug=False)
