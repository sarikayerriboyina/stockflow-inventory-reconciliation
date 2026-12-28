"""Create a real admin using an interactive password prompt (no demo credentials)."""
import getpass
from inventory import create_db
from accounts import create_user

if __name__=="__main__":
    username=input("New admin username: ").strip()
    password=getpass.getpass("Password (12+ characters): ")
    if password!=getpass.getpass("Confirm password: "):
        raise SystemExit("Passwords did not match.")
    with create_db().begin() as s:
        create_user(s,username,password,"admin")
    print("Admin account created.")
