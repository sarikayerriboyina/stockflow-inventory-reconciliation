from accounts import DEMO_USERS

def sign_in(client, username, password=None):
    with client.session_transaction() as session:
        existing=session.get("user_id")
        csrf=session.get("csrf")
    if existing:
        client.post("/logout",data={"csrf":csrf})
    client.get("/login")
    with client.session_transaction() as session: csrf=session["csrf"]
    response=client.post("/login",data={"username":username,"password":password or DEMO_USERS[username][2],"csrf":csrf})
    if response.status_code!=302: raise AssertionError(f"Login failed: {response.status_code}")
    client.get("/")
    with client.session_transaction() as session: return session["csrf"]
