"""Account provisioning and role policy. Demo credentials are fictional and local-only."""
import re
from functools import lru_cache
from sqlalchemy import select
from werkzeug.security import generate_password_hash, check_password_hash
from inventory import User, Store, RuleError

ROLES = {"store", "kitchen", "admin"}
VIEWS = {
    "store": {"orders", "delivery", "store_report"},
    "kitchen": {"orders", "exceptions", "report"},
    "admin": {"dashboard", "orders", "delivery", "exceptions", "report", "admin_report", "audit", "users"},
}
HOME = {"store":"orders", "kitchen":"orders", "admin":"dashboard"}

# Explicitly published demonstration credentials; never seeded in non-demo mode.
DEMO_USERS = {
    "harbour": ("store", "Harbour", "HarbourDemo!2026"),
    "market": ("store", "Market", "MarketDemo!2026"),
    "riverside": ("store", "Riverside", "RiversideDemo!2026"),
    "garden": ("store", "Garden", "GardenDemo!2026"),
    "station": ("store", "Station", "StationDemo!2026"),
    "kitchen": ("kitchen", None, "KitchenDemo!2026"),
    "admin": ("admin", None, "AdminDemo!2026"),
}

@lru_cache(maxsize=8)
def demo_hash(username):
    return generate_password_hash(DEMO_USERS[username][2])

@lru_cache(maxsize=1)
def dummy_hash():
    return generate_password_hash("not-a-real-user-password")

def seed_users(s):
    for username, (role, store_name, _) in DEMO_USERS.items():
        if s.scalar(select(User).where(User.username==username)):
            continue
        store = s.scalar(select(Store).where(Store.name==store_name)) if store_name else None
        if role=="store" and not store:
            continue
        s.add(User(username=username, password_hash=demo_hash(username),role=role,
                   store_id=store.id if store else None, active=True, version=1, demo_account=True))

def authenticate(s, username, password):
    if len(username)>80 or len(password)>256:
        return None
    u=s.scalar(select(User).where(User.username==username.strip().lower()))
    valid=check_password_hash(u.password_hash if u else dummy_hash(),password)
    if u and valid and u.active and u.role in ROLES and (u.role!="store" or s.get(Store,u.store_id)):
        return u
    return None

def password_hash(password):
    if not 12<=len(password)<=128:
        raise RuleError("Use a password of 12–128 characters.")
    return generate_password_hash(password)

def create_user(s, username, password, role, store_id=None):
    username=username.strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{2,79}",username):
        raise RuleError("Username must contain 3–80 lowercase letters, digits, dots, underscores or hyphens.")
    if role not in ROLES:
        raise RuleError("Choose a valid role.")
    if role=="store":
        if not store_id or not s.get(Store,store_id):
            raise RuleError("Choose the store assigned to this account.")
    else:
        store_id=None
    if s.scalar(select(User).where(User.username==username)):
        raise RuleError("Username already exists.")
    u=User(username=username,password_hash=password_hash(password),role=role,
           store_id=store_id,active=True,version=1)
    s.add(u)
    s.flush()
    return u
