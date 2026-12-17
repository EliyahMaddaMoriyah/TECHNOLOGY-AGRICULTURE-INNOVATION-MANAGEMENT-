"""One-time setup: creates the TAIM company and registers M. Masipa as its owner.
Run after the database exists:  python seed_founder.py
You choose your own password here; it is never stored in plain text and never written into any file."""
import os, getpass, hashlib
import psycopg
from psycopg.errors import UniqueViolation

DB = os.environ.get("DATABASE_URL", "postgresql://taim:taim@localhost:5432/taim")

def hash_pw(pw):   # same format the app uses to check logins
    salt = os.urandom(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${h.hex()}"

email = input("Your email address: ").strip().lower()
pw = getpass.getpass("Choose a password (10+ characters): ")
if len(pw) < 10 or pw != getpass.getpass("Repeat the password: "):
    raise SystemExit("The passwords must match and be at least 10 characters long.")
try:
    with psycopg.connect(DB) as c:
        row = c.execute("SELECT company_id FROM companies WHERE name = 'TAIM'").fetchone()
        cid = row[0] if row else c.execute(
            "INSERT INTO companies (name, operation_type) VALUES ('TAIM', 'Crops') RETURNING company_id").fetchone()[0]
        c.execute("INSERT INTO users (company_id, name, title, email, pw_hash, role) VALUES (%s, 'M. Masipa', '', %s, %s, 'owner')",
                  (cid, email, hash_pw(pw)))
except UniqueViolation:
    raise SystemExit("That email is already registered.")
print("Done. Log in with", email, "- you appear as M. Masipa, owner of TAIM.")
