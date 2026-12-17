import os, re, json, base64, hashlib, asyncio, hmac, secrets, time
import datetime as dt
from urllib.parse import urlparse
from pathlib import Path
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Depends, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field
from psycopg.rows import dict_row
from psycopg.errors import UniqueViolation
from psycopg_pool import AsyncConnectionPool

DB = os.environ.get("DATABASE_URL", "postgresql://taim:taim@localhost:5432/taim")
SECURE = os.environ.get("COOKIE_SECURE", "0") == "1"   # set to 1 once the site is served over HTTPS
COOKIE, SESSION_DAYS = "taim_session", 14
MINTERS = {c: Path(__file__).with_name(f) for c, f in (("hedera", "mint.js"), ("algorand", "mint-algorand.js"), ("xrpl", "mint-xrpl.js"),
                                                        ("stellar", "mint-stellar.js"), ("tron", "mint-tron.js"))}
SENDERS = {c: Path(__file__).with_name(f) for c, f in (("hedera", "send-hedera.js"), ("algorand", "send-algorand.js"), ("xrpl", "send-xrpl.js"),
                                                        ("stellar", "send-stellar.js"), ("tron", "send-tron.js"))}
ADDR = {"hedera": r"^0\.0\.\d{1,12}$", "algorand": r"^[A-Z2-7]{58}$", "xrpl": r"^r[1-9A-HJ-NP-Za-km-z]{24,34}$",
        "stellar": r"^G[A-Z2-7]{55}$", "tron": r"^T[1-9A-HJ-NP-Za-km-z]{33}$"}
NEEDS = {"hedera": ["HEDERA_ACCOUNT_ID", "HEDERA_PRIVATE_KEY", "TAIM_TOKEN_ID"], "algorand": ["ALGORAND_MNEMONIC"], "xrpl": ["XRPL_SEED"],
         "stellar": ["STELLAR_ISSUER_SECRET", "STELLAR_DISTRIBUTOR_SECRET"], "tron": ["TRON_PRIVATE_KEY", "TRON_CONTRACT"]}
ALLOW_SIGNUP = os.environ.get("ALLOW_SIGNUP", "1") == "1"   # set to 0 once your own account exists, so strangers cannot create companies
_env = os.environ.get("CHAINS")   # optional: force a list. Otherwise a network switches on when all its keys are set.
CHAINS = [c for c in (_env.split(",") if _env else NEEDS) if c in MINTERS and (_env or all(os.environ.get(k) for k in NEEDS[c]))]
GENESIS, TS = "0" * 64, "%Y-%m-%dT%H:%M:%SZ"
ISO = """to_char(ts AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS"Z"')"""
pool = AsyncConnectionPool(DB, open=False, kwargs={"row_factory": dict_row})

@asynccontextmanager
async def lifespan(app):
    await pool.open()
    async with pool.connection() as c:   # first start on an empty database: create the tables
        if (await one(c, "SELECT to_regclass('public.companies') AS t"))["t"] is None:
            await c.execute(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))
        for ch in CHAINS:   # give older batches a passport slot on any newly switched-on network
            await c.execute("""INSERT INTO passport_tokens (company_id, batch_code, chain, status)
                               SELECT company_id, batch_code, %s, CASE WHEN thc_test_pct <= 0.200 THEN 'pending' ELSE 'blocked' END
                               FROM hemp_batches ON CONFLICT DO NOTHING""", (ch,))
    yield
    await pool.close()

app = FastAPI(title="TAIM Agri-Chain OS API", lifespan=lifespan)

CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       "connect-src 'self' https://api.open-meteo.com https://geocoding-api.open-meteo.com "
       "https://api.coingecko.com https://mainnet.mirrornode.hedera.com https://testnet.mirrornode.hedera.com https://mainnet-api.algonode.cloud https://testnet-api.algonode.cloud "
       "https://blockstream.info https://api.mainnet-beta.solana.com https://api.devnet.solana.com; frame-ancestors 'none'")

@app.middleware("http")
async def guard(request: Request, call_next):
    # Cross-site write requests are refused (cookies are also SameSite=Lax).
    if request.method in ("POST", "PUT", "DELETE"):
        origin = request.headers.get("origin")
        if origin and urlparse(origin).netloc != request.headers.get("host"):
            return JSONResponse({"detail": "Bad origin"}, status_code=403)
    resp = await call_next(request)
    resp.headers["Content-Security-Policy"] = CSP
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "same-origin"
    resp.headers["Permissions-Policy"] = "microphone=(self), camera=(self), geolocation=(self)"
    resp.headers.setdefault("Cache-Control", "no-store")
    return resp

# ---------- passwords, sessions ----------
def hash_pw(pw: str) -> str:
    salt = os.urandom(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${h.hex()}"

def check_pw(pw: str, stored: str) -> bool:
    try:
        _, s, h = stored.split("$")
        got = hashlib.scrypt(pw.encode(), salt=bytes.fromhex(s), n=2**14, r=8, p=1, dklen=32).hex()
        return hmac.compare_digest(got, h)
    except Exception:
        return False

DUMMY = hash_pw("not-a-real-password")   # keeps login timing the same for unknown emails
sha = lambda s: hashlib.sha256(s.encode()).hexdigest()

FAILS: dict = {}   # (ip, email) -> [count, first_time]; per process, so use one worker or move to Redis
def throttled(k):
    r = FAILS.get(k)
    if r and time.time() - r[1] > 900:
        FAILS.pop(k, None); return False
    return bool(r and r[0] >= 5)
def note_fail(k):
    r = FAILS.get(k)
    if not r or time.time() - r[1] > 900: FAILS[k] = [1, time.time()]
    else: r[0] += 1

async def rows(c, sql, args=()):
    return await (await c.execute(sql, args)).fetchall()
async def one(c, sql, args=()):
    return await (await c.execute(sql, args)).fetchone()

async def start_session(c, user_id, resp: Response):
    tok = secrets.token_urlsafe(32)
    await c.execute("INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (%s,%s, now() + %s * interval '1 day')",
                    (sha(tok), user_id, SESSION_DAYS))
    resp.set_cookie(COOKIE, tok, max_age=SESSION_DAYS * 86400, httponly=True, samesite="lax", secure=SECURE, path="/")

async def current_user(request: Request):
    tok = request.cookies.get(COOKIE)
    if not tok:
        raise HTTPException(401, "Not signed in")
    async with pool.connection() as c:
        u = await one(c, """SELECT u.user_id, u.company_id, u.name, u.title, u.email, u.role
                            FROM sessions s JOIN users u ON u.user_id = s.user_id
                            WHERE s.token_hash=%s AND s.expires_at > now() AND u.active""", (sha(tok),))
    if not u:
        raise HTTPException(401, "Session expired")
    return u

async def owner(u=Depends(current_user)):
    if u["role"] != "owner":
        raise HTTPException(403, "Only the account owner can do this")
    return u

def me_json(u):
    return {"id": u["user_id"], "name": u["name"], "title": u.get("title", ""), "email": u["email"], "role": u["role"]}

UPDATERS = {"algorand": Path(__file__).with_name("update-art-algorand.js"), "tron": Path(__file__).with_name("update-art-tron.js")}

def public_base(request: Request) -> str:
    """The public web address wallets will use to fetch artwork. Set PUBLIC_BASE_URL on the server for a stable value."""
    return (os.environ.get("PUBLIC_BASE_URL") or str(request.base_url)).rstrip("/")

def art_urls(base: str, h: str):
    h32 = h[:32]
    return h32, f"{base}/n/{h32}", f"{base}/n/{h32}.png"

def build_meta(batch: str, h: str, image_url: str, base: str) -> str:
    """Wallet-readable metadata (works for HIP-412, ARC-3/69, XLS-24 and ERC-721 style readers). Private details are left out on purpose."""
    return json.dumps({
        "name": f"TAIM Batch Passport {batch}",
        "description": "Certificate for one hemp batch recorded in the TAIM Agri-Chain OS ledger. The picture is generated from the batch's ledger fingerprint. Private details are not published.",
        "image": image_url, "image_mimetype": "image/png", "type": "image/png", "external_url": base,
        "attributes": [{"trait_type": "Batch", "value": batch}, {"trait_type": "Ledger fingerprint", "value": h}],
        "properties": {"batch": batch, "ledger_hash": h}}, separators=(",", ":"), sort_keys=True)

# ---------- models ----------
EMAIL = r"^[^@\s]{1,64}@[^@\s]{1,255}\.[^@\s]{2,}$"
class Signup(BaseModel):
    company: str = Field(min_length=1, max_length=80)
    type: str = Field(pattern="^(Crops|Livestock|Crops and livestock)$")
    name: str = Field(min_length=1, max_length=80)
    title: str = Field(default="", max_length=60)
    email: str = Field(pattern=EMAIL, max_length=320)
    password: str = Field(min_length=10, max_length=200)
    sample: bool = False
class Login(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(max_length=200)
class NewUser(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    title: str = Field(default="", max_length=60)
    email: str = Field(pattern=EMAIL, max_length=320)
    password: str = Field(min_length=10, max_length=200)
class PwChange(BaseModel):
    current: str = Field(max_length=200)
    new: str = Field(min_length=10, max_length=200)
class NewPlot(BaseModel):
    code: str = Field(pattern=r"^[A-Za-z0-9 _.\-/]{1,40}$")
    ha: float = Field(gt=0, le=100000)
    cult: str = Field(min_length=1, max_length=60)
    stage: str = Field(pattern="^(Active|Seedling|Vegetative|Flowering|Harvest ready|Resting)$")
    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)
class NewBatch(BaseModel):
    plot: str
    cult: str = Field(max_length=60)
    kg: float = Field(gt=0, le=1_000_000)
    thc: float = Field(ge=0, le=5)
    by: str = Field(min_length=1, max_length=80)
    tby: str = Field(min_length=1, max_length=80)
class Company(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    type: str = Field(pattern="^(Crops|Livestock|Crops and livestock)$")
class Work(BaseModel):
    section: str = Field(min_length=1, max_length=60)
    act: str = Field(min_length=1, max_length=40)
    notes: str = Field(default="", max_length=200)
    who: str = ""   # ignored: the name always comes from the logged-in user

SAMPLE_PLOTS = [("LIMP-MOLE-01", 12, "Fedora 17", "Harvest ready", 0.140, 62, 78, 6.4, 3.1, -23.3700, 29.3400),   # coordinates are approximate samples
                ("LIMP-MOLE-02", 8.5, "Futura 75", "Vegetative", 0.170, 55, 70, 6.8, 2.7, -23.3700, 29.3450),
                ("LIMP-MOLE-03", 15, "Santhica 27", "Flowering", 0.190, 48, 64, 6.1, 2.4, -23.3745, 29.3425),
                ("GAUT-PTA-01", 3, "Felina 32", "Seedling", 0.110, 70, 82, 6.6, 3.4, -25.7479, 28.2293)]
SAMPLE_STUDENTS = [("Thabo M.", "Agronomy", [100, 90, 80, 70]), ("Lerato K.", "Lab analysis", [100, 100, 90, 85]),
                   ("Nomsa D.", "Decortication", [90, 80, 100, 75]), ("Kagiso P.", "Agri-tech software", [100, 100, 100, 100]),
                   ("Palesa R.", "Agronomy", [85, 70, 60, 50]), ("Sipho N.", "Lab analysis", [100, 100, 100, 95])]

# ---------- accounts ----------
@app.post("/api/signup", status_code=201)
async def signup(s: Signup, response: Response):
    if not ALLOW_SIGNUP:
        raise HTTPException(403, "Sign-up is closed. Ask your company owner to add you.")
    email = s.email.strip().lower()
    pw = await asyncio.to_thread(hash_pw, s.password)
    try:
        async with pool.connection() as c:
            async with c.transaction():
                co = await one(c, "INSERT INTO companies (name, operation_type) VALUES (%s,%s) RETURNING company_id", (s.company.strip(), s.type))
                u = await one(c, "INSERT INTO users (company_id, name, title, email, pw_hash, role) VALUES (%s,%s,%s,%s,%s,'owner') RETURNING user_id, company_id, name, title, email, role",
                              (co["company_id"], s.name.strip(), s.title.strip(), email, pw))
                if s.sample:
                    for p in SAMPLE_PLOTS:
                        await c.execute("INSERT INTO plots VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)", (co["company_id"], *p))
                    for n, sp, m in SAMPLE_STUDENTS:
                        await c.execute("INSERT INTO academy_students (company_id, full_name, specialization, scholarship_status, modules) VALUES (%s,%s,%s,'Funded',%s)",
                                        (co["company_id"], n, sp, m))
                await start_session(c, u["user_id"], response)
    except UniqueViolation:
        raise HTTPException(409, "That email is already registered. Try logging in.")
    return me_json(u)

@app.post("/api/login")
async def login(b: Login, request: Request, response: Response):
    email = b.email.strip().lower()
    key = (request.client.host if request.client else "?", email)
    if throttled(key):
        raise HTTPException(429, "Too many attempts")
    async with pool.connection() as c:
        u = await one(c, "SELECT user_id, company_id, name, title, email, role, pw_hash, active FROM users WHERE lower(email)=%s", (email,))
    good = await asyncio.to_thread(check_pw, b.password, u["pw_hash"] if u else DUMMY)
    if not (u and good and u["active"]):
        note_fail(key)
        raise HTTPException(401, "Wrong email or password.")
    FAILS.pop(key, None)
    async with pool.connection() as c:
        await start_session(c, u["user_id"], response)
    return me_json(u)

@app.post("/api/logout")
async def logout(request: Request, response: Response):
    tok = request.cookies.get(COOKIE)
    if tok:
        async with pool.connection() as c:
            await c.execute("DELETE FROM sessions WHERE token_hash=%s", (sha(tok),))
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}

@app.get("/api/me")
async def me(u=Depends(current_user)):
    return me_json(u)

@app.post("/api/password")
async def change_password(b: PwChange, request: Request, u=Depends(current_user)):
    async with pool.connection() as c:
        row = await one(c, "SELECT pw_hash FROM users WHERE user_id=%s", (u["user_id"],))
        if not await asyncio.to_thread(check_pw, b.current, row["pw_hash"]):
            raise HTTPException(400, "Your current password is wrong.")
        new = await asyncio.to_thread(hash_pw, b.new)
        await c.execute("UPDATE users SET pw_hash=%s WHERE user_id=%s", (new, u["user_id"]))
        # sign out every other device
        await c.execute("DELETE FROM sessions WHERE user_id=%s AND token_hash<>%s", (u["user_id"], sha(request.cookies.get(COOKIE, ""))))
    return {"ok": True}

@app.get("/api/team")
async def team(u=Depends(owner)):
    async with pool.connection() as c:
        return await rows(c, "SELECT user_id id, name, title, email, role, active FROM users WHERE company_id=%s ORDER BY created_at", (u["company_id"],))

@app.post("/api/team", status_code=201)
async def add_member(b: NewUser, u=Depends(owner)):
    pw = await asyncio.to_thread(hash_pw, b.password)
    try:
        async with pool.connection() as c:
            await c.execute("INSERT INTO users (company_id, name, title, email, pw_hash, role) VALUES (%s,%s,%s,%s,%s,'member')",
                            (u["company_id"], b.name.strip(), b.title.strip(), b.email.strip().lower(), pw))
    except UniqueViolation:
        raise HTTPException(409, "That email is already registered.")
    return {"ok": True}

@app.post("/api/team/{user_id}/deactivate")
async def deactivate(user_id: int, u=Depends(owner)):
    async with pool.connection() as c:
        row = await one(c, "UPDATE users SET active=false WHERE user_id=%s AND company_id=%s AND user_id<>%s RETURNING user_id",
                        (user_id, u["company_id"], u["user_id"]))
        if not row:
            raise HTTPException(404, "No such team member")
        await c.execute("DELETE FROM sessions WHERE user_id=%s", (user_id,))
    return {"ok": True}

# ---------- company data (always filtered by the logged-in user's company) ----------
@app.get("/api/state")
async def state(u=Depends(current_user)):
    a = (u["company_id"],)
    async with pool.connection() as c:
        co = await one(c, 'SELECT name, operation_type AS "type" FROM companies WHERE company_id=%s', a)
        return dict(
            company=co, chains=CHAINS,
            plots=await rows(c, "SELECT code, ha::float ha, cult, stage, thc::float thc, moist, n, ph::float ph, om::float om, lat, lon FROM plots WHERE company_id=%s ORDER BY code", a),
            batches=await rows(c, "SELECT batch_code id, plot_code plot, cultivar_name cult, planting_date::text plant, harvest_date::text harv, thc_test_pct::float thc, raw_biomass_kg::float kg, harvested_by \"by\", tested_by tby FROM hemp_batches WHERE company_id=%s ORDER BY batch_code", a),
            ledger=await rows(c, "SELECT " + ISO + " ts, event_type \"type\", batch_code batch, payload, prev_hash prev, hash FROM ledger_blocks WHERE company_id=%s ORDER BY height", a),
            work=await rows(c, "SELECT " + ISO + " ts, worker_name who, section, activity act, notes FROM work_log WHERE company_id=%s ORDER BY ts DESC LIMIT 500", a),
            tokens=await rows(c, "SELECT batch_code id, chain, status, token_id token, serial, tx_id tx, network net, error, sent_to, sent_tx, meta_url, image_url, " + ISO.replace("ts AT", "minted_at AT") + " minted_at FROM passport_tokens WHERE company_id=%s", a),
            students=await rows(c, "SELECT full_name n, specialization s, modules m FROM academy_students WHERE company_id=%s ORDER BY full_name", a))

@app.put("/api/company")
async def set_company(co: Company, u=Depends(owner)):
    async with pool.connection() as c:
        await c.execute("UPDATE companies SET name=%s, operation_type=%s WHERE company_id=%s", (co.name.strip(), co.type, u["company_id"]))
    return {"ok": True}

@app.post("/api/plots", status_code=201)
async def add_plot(p: NewPlot, u=Depends(current_user)):
    try:
        async with pool.connection() as c:
            await c.execute("INSERT INTO plots (company_id, code, ha, cult, stage, lat, lon) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                            (u["company_id"], p.code.strip(), p.ha, p.cult.strip(), p.stage, p.lat, p.lon))
    except UniqueViolation:
        raise HTTPException(409, "You already have a section with that name.")
    return {"ok": True}

@app.post("/api/work", status_code=201)
async def add_work(w: Work, u=Depends(current_user)):
    async with pool.connection() as c:
        await c.execute("INSERT INTO work_log (company_id, user_id, worker_name, section, activity, notes) VALUES (%s,%s,%s,%s,%s,%s)",
                        (u["company_id"], u["user_id"], u["name"], w.section.strip(), w.act, w.notes.strip()))
    return {"ok": True}

@app.post("/api/batches", status_code=201)
async def add_batch(b: NewBatch, u=Depends(current_user)):
    cid, by, tby = u["company_id"], b.by.strip(), b.tby.strip()
    if not by or not tby:
        raise HTTPException(422, "Names of harvester and tester are required")
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    async with pool.connection() as c:
        async with c.transaction():
            await c.execute("SELECT pg_advisory_xact_lock(%s)", (cid,))  # one writer per company keeps its chain linear
            co = await one(c, "SELECT name FROM companies WHERE company_id=%s", (cid,))
            if not await one(c, "SELECT 1 FROM plots WHERE company_id=%s AND code=%s", (cid, b.plot)):
                raise HTTPException(404, "Unknown section")
            n = (await one(c, "SELECT count(*)+1 AS n FROM hemp_batches WHERE company_id=%s", (cid,)))["n"]
            code = f"TAIM-B-{n:04d}"
            # TODO: take the real planting date from the plot record; 106 days is a placeholder
            await c.execute("""INSERT INTO hemp_batches (company_id, batch_code, plot_code, cultivar_name, planting_date, harvest_date,
                                                         thc_test_pct, raw_biomass_kg, harvested_by, tested_by, recorded_by)
                               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                            (cid, code, b.plot, b.cult, now.date() - dt.timedelta(days=106), now.date(), b.thc, b.kg, by, tby, u["user_id"]))
            last = await one(c, "SELECT hash FROM ledger_blocks WHERE company_id=%s ORDER BY height DESC LIMIT 1", (cid,))
            prev = last["hash"] if last else GENESIS
            payload = json.dumps(dict(type="HARVEST", batch=code, plot=b.plot, cult=b.cult, kg=b.kg, thc=b.thc,
                                      harvested_by=by, tested_by=tby, company=co["name"], ts=now.strftime(TS), prev=prev),
                                 separators=(",", ":"))
            h = hashlib.sha256(payload.encode()).hexdigest()
            await c.execute("INSERT INTO ledger_blocks (company_id, ts, event_type, batch_code, payload, prev_hash, hash) VALUES (%s,%s,'HARVEST',%s,%s,%s,%s)",
                            (cid, now, code, payload, prev, h))
            for ch in CHAINS:
                await c.execute("INSERT INTO passport_tokens (company_id, batch_code, chain, status) VALUES (%s,%s,%s,%s)",
                                (cid, code, ch, "pending" if b.thc <= 0.2 else "blocked"))
            for who, act, note in ((by, "Harvest", f"{code} · {b.kg:,.0f} kg"), (tby, "THC / lab test", f"{code} · {b.thc:.3f}%")):
                await c.execute("INSERT INTO work_log (company_id, user_id, ts, worker_name, section, activity, notes, batch_code) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                                (cid, u["user_id"], now, who, b.plot, act, note, code))
    return {"batch": code, "hash": h, "thc_compliant": b.thc <= 0.2}

@app.post("/api/batches/{code}/mint/{chain}")
async def mint(code: str, chain: str, request: Request, u=Depends(owner)):
    if chain not in CHAINS:
        raise HTTPException(400, "That network is not switched on for this server")
    cid = u["company_id"]
    async with pool.connection() as c:
        b0 = await one(c, "SELECT hash FROM ledger_blocks WHERE company_id=%s AND batch_code=%s AND event_type='HARVEST'", (cid, code))
        if not b0:
            raise HTTPException(404, "Unknown batch")
        h32, meta_url, image_url = art_urls(public_base(request), b0["hash"])
        if not await one(c, "SELECT 1 FROM nft_art WHERE h32=%s AND company_id=%s", (h32, cid)):
            raise HTTPException(409, "Publish the artwork first (the app does this automatically)")
    async with pool.connection() as c:
        row = await one(c, """UPDATE passport_tokens SET status='minting', error=NULL
                              WHERE company_id=%s AND batch_code=%s AND chain=%s AND status IN ('pending','failed')
                              RETURNING batch_code""", (cid, code, chain))
        if not row:
            cur = await one(c, "SELECT status FROM passport_tokens WHERE company_id=%s AND batch_code=%s AND chain=%s", (cid, code, chain))
            raise HTTPException(404 if not cur else 409, "Unknown batch" if not cur else f"Batch is {cur['status']}")
        blk = await one(c, "SELECT hash FROM ledger_blocks WHERE company_id=%s AND batch_code=%s AND event_type='HARVEST'", (cid, code))
    proc = None
    try:
        proc = await asyncio.create_subprocess_exec("node", str(MINTERS[chain]), code, blk["hash"], meta_url, image_url,
                                                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, err = await asyncio.wait_for(proc.communicate(), 90)
        if proc.returncode != 0:
            raise RuntimeError(err.decode()[-300:])
        r = json.loads(out)
    except Exception as e:
        if proc and proc.returncode is None:
            proc.kill()
        async with pool.connection() as c:
            await c.execute("UPDATE passport_tokens SET status='failed', error=%s WHERE company_id=%s AND batch_code=%s AND chain=%s",
                            (str(e)[:300] or "Mint failed", cid, code, chain))
        # After a timeout, check the network's explorer before retrying so the batch is not minted twice.
        raise HTTPException(502, "Mint failed")
    async with pool.connection() as c:
        async with c.transaction():
            await c.execute("""UPDATE passport_tokens SET status='minted', token_id=%s, serial=%s, tx_id=%s, network=%s, meta_url=%s, image_url=%s, minted_at=now()
                               WHERE company_id=%s AND batch_code=%s AND chain=%s""",
                            (str(r["token"]), r.get("serial"), r["tx"], r["net"], meta_url, image_url, cid, code, chain))
            await c.execute("UPDATE ledger_blocks SET anchor_tx=COALESCE(anchor_tx, %s) WHERE company_id=%s AND batch_code=%s AND event_type='HARVEST'",
                            (chain + ":" + r["tx"], cid, code))
    return r

class SendBody(BaseModel):
    to: str = Field(min_length=3, max_length=100)

@app.post("/api/batches/{code}/send/{chain}")
async def send_nft(code: str, chain: str, b: SendBody, u=Depends(owner)):
    if chain not in CHAINS:
        raise HTTPException(400, "That network is not switched on for this server")
    to = b.to.strip()
    if not re.match(ADDR[chain], to):
        raise HTTPException(422, "That is not a valid address for this network")
    cid = u["company_id"]
    async with pool.connection() as c:
        row = await one(c, """UPDATE passport_tokens SET status='sending', error=NULL
                              WHERE company_id=%s AND batch_code=%s AND chain=%s AND status='minted'
                              RETURNING token_id, serial""", (cid, code, chain))
        if not row:
            cur = await one(c, "SELECT status FROM passport_tokens WHERE company_id=%s AND batch_code=%s AND chain=%s", (cid, code, chain))
            raise HTTPException(404 if not cur else 409, "Unknown passport" if not cur else f"Passport is {cur['status']}, so it cannot be sent")
    proc = None
    try:
        proc = await asyncio.create_subprocess_exec("node", str(SENDERS[chain]), str(row["token_id"]), str(row["serial"] or 0), to,
                                                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, err = await asyncio.wait_for(proc.communicate(), 90)
        if proc.returncode != 0:
            raise RuntimeError(err.decode()[-300:])
        r = json.loads(out)
    except Exception as e:
        if proc and proc.returncode is None:
            proc.kill()
        async with pool.connection() as c:   # back to 'minted': an NFT can only be sent once, so retrying cannot double-send
            await c.execute("UPDATE passport_tokens SET status='minted', error=%s WHERE company_id=%s AND batch_code=%s AND chain=%s",
                            (str(e)[:300] or "Send failed", cid, code, chain))
        raise HTTPException(502, "Send failed")
    async with pool.connection() as c:
        async with c.transaction():
            await c.execute("""UPDATE passport_tokens SET status=%s, sent_to=%s, sent_tx=%s, sent_at=now()
                               WHERE company_id=%s AND batch_code=%s AND chain=%s""", (r["state"], to, r["tx"], cid, code, chain))
            plot = await one(c, "SELECT plot_code FROM hemp_batches WHERE company_id=%s AND batch_code=%s", (cid, code))
            await c.execute("INSERT INTO work_log (company_id, user_id, worker_name, section, activity, notes, batch_code) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                            (cid, u["user_id"], u["name"], plot["plot_code"] if plot else "-", "Sent passport NFT",
                             f"{code} on {chain} to {to[:8]}…{to[-6:]}", code))
    return r

@app.get("/api/ledger/verify")
async def verify(u=Depends(current_user)):
    async with pool.connection() as c:
        blocks = await rows(c, "SELECT height, payload, prev_hash, hash FROM ledger_blocks WHERE company_id=%s ORDER BY height", (u["company_id"],))
    prev = GENESIS
    for r in blocks:
        if (hashlib.sha256(r["payload"].encode()).hexdigest() != r["hash"]
                or r["prev_hash"] != prev or json.loads(r["payload"])["prev"] != prev):
            return {"valid": False, "failed_block": r["height"], "blocks": len(blocks)}
        prev = r["hash"]
    return {"valid": True, "blocks": len(blocks), "head": prev}

# ---------- team chat (messages go through this server, so only people in the same company can read them) ----------
class Msg(BaseModel):
    to: int | None = None
    body: str = Field(min_length=1, max_length=1000)

@app.get("/api/directory")
async def directory(u=Depends(current_user)):
    async with pool.connection() as c:
        return await rows(c, "SELECT user_id id, name, title, role FROM users WHERE company_id=%s AND active ORDER BY name", (u["company_id"],))

@app.get("/api/inbox")
async def inbox(after: int = 0, u=Depends(current_user)):
    async with pool.connection() as c:
        return await rows(c, "SELECT m.id, m.from_user \"from\", m.to_user \"to\", s.name sender, m.body, " + ISO.replace("ts AT", "m.ts AT") + """ ts
                             FROM messages m JOIN users s ON s.user_id = m.from_user
                             WHERE m.company_id=%s AND m.id > %s AND (m.to_user IS NULL OR m.to_user=%s OR m.from_user=%s)
                             ORDER BY m.id LIMIT 200""", (u["company_id"], after, u["user_id"], u["user_id"]))

@app.post("/api/messages", status_code=201)
async def send_message(m: Msg, u=Depends(current_user)):
    body = m.body.strip()
    if not body:
        raise HTTPException(422, "Empty message")
    async with pool.connection() as c:
        if m.to is not None and not await one(c, "SELECT 1 FROM users WHERE user_id=%s AND company_id=%s AND active", (m.to, u["company_id"])):
            raise HTTPException(404, "No such person in your company")
        recent = (await one(c, "SELECT count(*) n FROM messages WHERE from_user=%s AND ts > now() - interval '1 minute'", (u["user_id"],)))["n"]
        if recent >= 30:
            raise HTTPException(429, "Too many messages")
        row = await one(c, "INSERT INTO messages (company_id, from_user, to_user, body) VALUES (%s,%s,%s,%s) RETURNING id",
                        (u["company_id"], u["user_id"], m.to, body))
    return {"id": row["id"]}

# ---------- calls: the server passes connection details only; sound and picture go phone to phone ----------
class CallNew(BaseModel):
    to: int
    kind: str = Field(pattern="^(audio|video)$")
    offer: str = Field(min_length=20, max_length=20000)

class CallAns(BaseModel):
    sdp: str = Field(min_length=20, max_length=20000)

@app.get("/api/ice")
async def ice(u=Depends(current_user)):
    servers = [{"urls": os.environ.get("STUN_URL", "stun:stun.l.google.com:19302")}]
    if os.environ.get("TURN_URLS"):   # relay for networks that block direct connections
        servers.append({"urls": os.environ["TURN_URLS"].split(","), "username": os.environ.get("TURN_USER", ""), "credential": os.environ.get("TURN_PASS", "")})
    return {"iceServers": servers}

@app.post("/api/calls", status_code=201)
async def call_new(n: CallNew, u=Depends(current_user)):
    async with pool.connection() as c:
        if n.to == u["user_id"] or not await one(c, "SELECT 1 FROM users WHERE user_id=%s AND company_id=%s AND active", (n.to, u["company_id"])):
            raise HTTPException(404, "No such person in your company")
        if (await one(c, "SELECT count(*) n FROM calls WHERE from_user=%s AND ts > now() - interval '1 minute'", (u["user_id"],)))["n"] >= 10:
            raise HTTPException(429, "Too many calls")
        await c.execute("UPDATE calls SET status='cancelled', offer=NULL WHERE from_user=%s AND status='ringing'", (u["user_id"],))
        row = await one(c, "INSERT INTO calls (company_id, from_user, to_user, kind, offer) VALUES (%s,%s,%s,%s,%s) RETURNING id",
                        (u["company_id"], u["user_id"], n.to, n.kind, n.offer))
    return {"id": row["id"]}

@app.get("/api/calls/incoming")
async def call_incoming(u=Depends(current_user)):
    async with pool.connection() as c:
        return await rows(c, """SELECT c.id, s.name caller, c.kind, c.offer FROM calls c JOIN users s ON s.user_id = c.from_user
                                WHERE c.company_id=%s AND c.to_user=%s AND c.status='ringing' AND c.ts > now() - interval '60 seconds'
                                ORDER BY c.id DESC LIMIT 1""", (u["company_id"], u["user_id"]))

@app.get("/api/calls/{call_id}")
async def call_get(call_id: int, u=Depends(current_user)):
    async with pool.connection() as c:
        row = await one(c, """SELECT status, answer, from_user, (ts < now() - interval '60 seconds') AS stale FROM calls
                              WHERE id=%s AND company_id=%s AND (from_user=%s OR to_user=%s)""", (call_id, u["company_id"], u["user_id"], u["user_id"]))
        if not row:
            raise HTTPException(404, "No such call")
        status = row["status"]
        if status == "ringing" and row["stale"]:
            status = "missed"
            await c.execute("UPDATE calls SET status='missed', offer=NULL WHERE id=%s", (call_id,))
    return {"status": status, "answer": row["answer"] if status == "active" and row["from_user"] == u["user_id"] else None}

@app.post("/api/calls/{call_id}/answer")
async def call_answer(call_id: int, a: CallAns, u=Depends(current_user)):
    async with pool.connection() as c:
        row = await one(c, """UPDATE calls SET status='active', answer=%s
                              WHERE id=%s AND company_id=%s AND to_user=%s AND status='ringing' AND ts > now() - interval '60 seconds' RETURNING id""",
                        (a.sdp, call_id, u["company_id"], u["user_id"]))
    if not row:
        raise HTTPException(409, "This call is no longer ringing")
    return {"ok": True}

@app.post("/api/calls/{call_id}/end")
async def call_end(call_id: int, u=Depends(current_user)):
    async with pool.connection() as c:
        row = await one(c, "SELECT status, from_user FROM calls WHERE id=%s AND company_id=%s AND (from_user=%s OR to_user=%s)",
                        (call_id, u["company_id"], u["user_id"], u["user_id"]))
        if not row:
            raise HTTPException(404, "No such call")
        new = "ended" if row["status"] == "active" else ("cancelled" if row["from_user"] == u["user_id"] else "declined")
        await c.execute("UPDATE calls SET status=%s, offer=NULL, answer=NULL, ended_at=now() WHERE id=%s AND status IN ('ringing','active')", (new, call_id))
    return {"ok": True}

# ---------- hosted artwork so wallets and explorers can show each passport ----------
class ArtIn(BaseModel):
    batch: str = Field(pattern=r"^TAIM-B-\d{4,}$")
    png: str = Field(min_length=100, max_length=950000)

@app.post("/api/nft-art", status_code=201)
async def nft_art_upload(a: ArtIn, request: Request, u=Depends(owner)):
    try:
        raw = base64.b64decode(a.png, validate=True)
    except Exception:
        raise HTTPException(422, "The picture is not valid")
    if len(raw) > 700_000 or raw[:8] != b"\x89PNG\r\n\x1a\n":
        raise HTTPException(422, "The picture must be a PNG under 700 KB")
    cid = u["company_id"]
    async with pool.connection() as c:
        blk = await one(c, "SELECT hash FROM ledger_blocks WHERE company_id=%s AND batch_code=%s AND event_type='HARVEST'", (cid, a.batch))
        if not blk:
            raise HTTPException(404, "Unknown batch")
        base = public_base(request)
        h32, meta_url, image_url = art_urls(base, blk["hash"])
        # First upload wins: the picture and data at a public address never change once published.
        await c.execute("INSERT INTO nft_art (h32, company_id, png, json) VALUES (%s,%s,%s,%s) ON CONFLICT (h32) DO NOTHING",
                        (h32, cid, raw, build_meta(a.batch, blk["hash"], image_url, base)))
    return {"meta_url": meta_url, "image_url": image_url}

@app.get("/n/{name}")
async def nft_public(name: str):
    m = re.fullmatch(r"([0-9a-f]{32})(\.png)?", name)
    if not m:
        raise HTTPException(404, "Not found")
    async with pool.connection() as c:
        row = await one(c, "SELECT png, json FROM nft_art WHERE h32=%s", (m.group(1),))
    if not row:
        raise HTTPException(404, "Not found")
    hd = {"Access-Control-Allow-Origin": "*", "Cache-Control": "public, max-age=31536000, immutable"}
    if m.group(2):
        return Response(bytes(row["png"]), media_type="image/png", headers=hd)
    return Response(row["json"], media_type="application/json", headers=hd)

@app.get("/.well-known/stellar.toml")
async def stellar_toml():
    async with pool.connection() as c:
        rs = await rows(c, "SELECT batch_code, token_id, image_url FROM passport_tokens WHERE chain='stellar' AND image_url IS NOT NULL AND status IN ('minted','sent','offered') ORDER BY minted_at")
    out = 'VERSION="2.0.0"\n\n[DOCUMENTATION]\nORG_NAME="TAIM Agri-Chain OS"\n'
    for r in rs:
        code, _, issuer = (r["token_id"] or "").partition(":")
        if (re.fullmatch(r"[A-Z0-9]{1,12}", code) and re.fullmatch(r"G[A-Z2-7]{55}", issuer)
                and re.fullmatch(r"TAIM-B-\d{4,}", r["batch_code"]) and re.fullmatch(r"https?://[^\s\"]+", r["image_url"])):
            out += (f'\n[[CURRENCIES]]\ncode="{code}"\nissuer="{issuer}"\nis_nft=true\nname="TAIM Batch Passport {r["batch_code"]}"\n'
                    f'desc="One-of-one certificate for a hemp batch."\nimage="{r["image_url"]}"\n')
    return Response(out, media_type="text/plain", headers={"Access-Control-Allow-Origin": "*"})

@app.post("/api/batches/{code}/art/{chain}")
async def art_refresh(code: str, chain: str, request: Request, u=Depends(owner)):
    """Link artwork to a passport that was minted before artwork hosting existed (Algorand, Stellar and TRON only)."""
    if chain not in ("algorand", "stellar", "tron") or chain not in CHAINS:
        raise HTTPException(400, "The artwork link cannot be changed after minting on this network")
    cid = u["company_id"]
    async with pool.connection() as c:
        blk = await one(c, "SELECT hash FROM ledger_blocks WHERE company_id=%s AND batch_code=%s AND event_type='HARVEST'", (cid, code))
        row = await one(c, "SELECT token_id, status FROM passport_tokens WHERE company_id=%s AND batch_code=%s AND chain=%s", (cid, code, chain))
        if not blk or not row:
            raise HTTPException(404, "Unknown passport")
        if row["status"] not in ("minted", "sent", "offered"):
            raise HTTPException(409, f"Passport is {row['status']}")
        h32, meta_url, image_url = art_urls(public_base(request), blk["hash"])
        if not await one(c, "SELECT 1 FROM nft_art WHERE h32=%s AND company_id=%s", (h32, cid)):
            raise HTTPException(409, "Publish the artwork first")
    if chain in UPDATERS:
        args = [row["token_id"], code, blk["hash"], meta_url, image_url] if chain == "algorand" else [row["token_id"], meta_url]
        proc = None
        try:
            proc = await asyncio.create_subprocess_exec("node", str(UPDATERS[chain]), *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            out, err = await asyncio.wait_for(proc.communicate(), 90)
            if proc.returncode != 0:
                raise RuntimeError(err.decode()[-300:])
        except Exception:
            if proc and proc.returncode is None:
                proc.kill()
            raise HTTPException(502, "Could not update the artwork link on the network")
    async with pool.connection() as c:
        await c.execute("UPDATE passport_tokens SET meta_url=%s, image_url=%s WHERE company_id=%s AND batch_code=%s AND chain=%s", (meta_url, image_url, cid, code, chain))
    return {"meta_url": meta_url, "image_url": image_url}

@app.get("/healthz")
async def healthz():
    return {"ok": True}

@app.get("/api/config")
async def config():
    return {"signup": ALLOW_SIGNUP}

@app.get("/", response_class=HTMLResponse)
async def index():
    html = Path(__file__).with_name("index.html").read_text(encoding="utf-8")
    return html.replace("<!--TAIM_API-->", "<script>window.TAIM_API=location.origin</script>")
