"""Local demonstration account and revocable, server-side login sessions."""
import hashlib
import hmac
import secrets
import time

COOKIE_NAME = "bank_template_session"
SESSION_SECONDS = 8 * 60 * 60
PASSWORD_ROUNDS = 210000


def password_hash(password, salt, rounds=PASSWORD_ROUNDS):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf8"), bytes.fromhex(salt), rounds).hex()


def token_hash(token): return hashlib.sha256(token.encode("utf8")).hexdigest()


def safe_next(value):
    """Only application-owned routes, including their client-side fragment."""
    if not isinstance(value, str) or len(value) > 1500: return "/business"
    if any(c in value for c in ("\\", "\r", "\n", "\x00")): return "/business"
    path = value.split("#", 1)[0].split("?", 1)[0]
    return value if path in ("/business", "/evaluation") else "/business"


class Auth:
    def __init__(self, store, bootstrap_password):
        if (not isinstance(bootstrap_password, str) or len(bootstrap_password) < 24 or
                any(char.isspace() for char in bootstrap_password)):
            raise ValueError('A per-instance administrator password must be provisioned (minimum 24 non-space characters)')
        self.store = store
        provisioned = None
        with store.db() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS auth_users(username TEXT PRIMARY KEY,password_hash TEXT NOT NULL,salt TEXT NOT NULL,rounds INTEGER NOT NULL,display_name TEXT NOT NULL,created_at INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS auth_sessions(token_hash TEXT PRIMARY KEY,username TEXT NOT NULL,created_at INTEGER NOT NULL,expires_at INTEGER NOT NULL,revoked_at INTEGER,FOREIGN KEY(username) REFERENCES auth_users(username));
            """)
            user = db.execute("SELECT * FROM auth_users WHERE username='admin'").fetchone()
            stamp = int(time.time())
            if not user:
                salt = secrets.token_hex(16)
                db.execute("INSERT INTO auth_users VALUES(?,?,?,?,?,?)", (
                    "admin", password_hash(bootstrap_password, salt), salt, PASSWORD_ROUNDS,
                    "系统管理员", stamp))
                provisioned = 'created'
            elif not hmac.compare_digest(
                    user['password_hash'], password_hash(bootstrap_password, user['salt'], user['rounds'])):
                salt = secrets.token_hex(16)
                db.execute("UPDATE auth_users SET password_hash=?,salt=?,rounds=? WHERE username='admin'",
                           (password_hash(bootstrap_password, salt), salt, PASSWORD_ROUNDS))
                db.execute("UPDATE auth_sessions SET revoked_at=? WHERE username='admin' AND revoked_at IS NULL",
                           (stamp,))
                provisioned = 'rotated'
        if provisioned:
            store.audit('ADMIN_CREDENTIAL_RECONCILED', {'username': 'admin', 'action': provisioned})

    def login(self, username, password, previous_token=None):
        if not isinstance(username, str) or not isinstance(password, str) or len(username)>80 or len(password)>256: return None
        row = self.store.one("SELECT * FROM auth_users WHERE username=?", (username,))
        salt = row["salt"] if row else "00" * 16
        attempted = password_hash(password,salt,row["rounds"] if row else PASSWORD_ROUNDS)
        if not row or not hmac.compare_digest(attempted,row["password_hash"]): return None
        token = secrets.token_urlsafe(32); stamp = int(time.time())
        with self.store.db() as db:
            if previous_token:
                db.execute("UPDATE auth_sessions SET revoked_at=? WHERE token_hash=? AND revoked_at IS NULL",(stamp,token_hash(previous_token)))
            db.execute("INSERT INTO auth_sessions VALUES(?,?,?,?,NULL)",(token_hash(token),username,stamp,stamp+SESSION_SECONDS))
        self.store.audit("USER_LOGIN",{"username":username})
        return token

    def user(self, token):
        if not token or len(token)>128: return None
        row = self.store.one("SELECT u.username,u.display_name,s.expires_at FROM auth_sessions s JOIN auth_users u ON u.username=s.username WHERE s.token_hash=? AND s.revoked_at IS NULL AND s.expires_at>?",(token_hash(token),int(time.time())))
        return {"username":row["username"],"displayName":row["display_name"],"expiresAt":row["expires_at"],"role":"DEMO_ADMIN"} if row else None

    def logout(self, token):
        user = self.user(token)
        if token and len(token)<=128:
            with self.store.db() as db: db.execute("UPDATE auth_sessions SET revoked_at=? WHERE token_hash=? AND revoked_at IS NULL",(int(time.time()),token_hash(token)))
        if user: self.store.audit("USER_LOGOUT",{"username":user["username"]})
