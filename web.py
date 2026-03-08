"""
FastAPI web app — two sections:
  /           — Advertiser portal (register, login, submit campaigns, top-up balance)
  /admin/*    — Admin dashboard (deposits, campaigns, stats)

Run with: uvicorn web:app --host 0.0.0.0 --port 8000 --reload
"""

import hashlib
import secrets
from datetime import datetime
from typing import Optional

from fastapi import FastAPI, Request, Form, Cookie, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse

import database as db
from config import SECRET_KEY, TON_SEND_AMOUNT, TON_FEE_AMOUNT, ADMIN_TON_WALLET
from ton import get_wallet_balance

app = FastAPI(title="TON Ad Bot")

# ── Simple session store (in-memory; replace with Redis for production) ────────
sessions: dict[str, int] = {}          # token -> advertiser_id
admin_sessions: set[str] = set()       # tokens for admin

ADMIN_PASSWORD_HASH = hashlib.sha256(b"admin1234").hexdigest()  # change via env


def hash_pw(pw: str) -> str:
    return hashlib.sha256(pw.encode()).hexdigest()

def make_token() -> str:
    return secrets.token_hex(24)

def get_current_advertiser(session: Optional[str]) -> Optional[dict]:
    if session and session in sessions:
        return db.get_advertiser_by_id(sessions[session])
    return None

def is_admin(session: Optional[str]) -> bool:
    return session in admin_sessions if session else False


# ── HTML helpers ───────────────────────────────────────────────────────────────

def page(title: str, body: str, nav_extra: str = "") -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} — TON Ad Bot</title>
<style>
  *{{box-sizing:border-box;margin:0;padding:0}}
  body{{font-family:'Segoe UI',sans-serif;background:#0f1117;color:#e8eaf6;min-height:100vh}}
  nav{{background:#1a1d2e;padding:14px 32px;display:flex;align-items:center;gap:24px;border-bottom:1px solid #2a2d3e}}
  nav a{{color:#7c8cf8;text-decoration:none;font-weight:600;font-size:15px}}
  nav a:hover{{color:#a5b4fc}}
  .brand{{font-size:20px;font-weight:700;color:#fff;margin-right:auto}}
  .container{{max-width:900px;margin:40px auto;padding:0 24px}}
  h1{{font-size:28px;margin-bottom:24px;color:#fff}}
  h2{{font-size:20px;margin-bottom:16px;color:#c7d2fe}}
  .card{{background:#1a1d2e;border:1px solid #2a2d3e;border-radius:12px;padding:28px;margin-bottom:24px}}
  label{{display:block;margin-bottom:6px;color:#94a3b8;font-size:14px}}
  input,textarea{{width:100%;padding:10px 14px;border-radius:8px;border:1px solid #374151;
    background:#0f1117;color:#e8eaf6;font-size:15px;margin-bottom:16px}}
  input:focus,textarea:focus{{outline:none;border-color:#7c8cf8}}
  textarea{{resize:vertical;min-height:90px}}
  .btn{{display:inline-block;padding:10px 22px;border-radius:8px;border:none;cursor:pointer;
    font-size:15px;font-weight:600;transition:.2s}}
  .btn-primary{{background:#7c8cf8;color:#fff}}.btn-primary:hover{{background:#6366f1}}
  .btn-danger{{background:#ef4444;color:#fff}}.btn-danger:hover{{background:#dc2626}}
  .btn-success{{background:#22c55e;color:#fff}}.btn-success:hover{{background:#16a34a}}
  .btn-sm{{padding:6px 14px;font-size:13px}}
  table{{width:100%;border-collapse:collapse}}
  th,td{{padding:10px 14px;text-align:left;border-bottom:1px solid #2a2d3e;font-size:14px}}
  th{{color:#94a3b8;font-weight:600}}
  .badge{{display:inline-block;padding:2px 10px;border-radius:999px;font-size:12px;font-weight:600}}
  .badge-active{{background:#166534;color:#bbf7d0}}
  .badge-pending{{background:#713f12;color:#fde68a}}
  .badge-completed{{background:#1e3a5f;color:#93c5fd}}
  .badge-paused{{background:#374151;color:#9ca3af}}
  .stat-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:16px}}
  .stat{{background:#0f1117;border-radius:10px;padding:20px;text-align:center}}
  .stat .val{{font-size:32px;font-weight:700;color:#7c8cf8}}
  .stat .lbl{{font-size:13px;color:#64748b;margin-top:4px}}
  .alert{{padding:12px 18px;border-radius:8px;margin-bottom:20px;font-size:14px}}
  .alert-error{{background:#450a0a;border:1px solid #7f1d1d;color:#fca5a5}}
  .alert-success{{background:#052e16;border:1px solid #14532d;color:#86efac}}
  .hint{{color:#64748b;font-size:13px;margin-top:-12px;margin-bottom:16px}}
</style>
</head>
<body>
<nav>
  <span class="brand">💎 TON Ad Bot</span>
  <a href="/">Home</a>
  <a href="/campaigns">My Campaigns</a>
  <a href="/topup">Top Up</a>
  {nav_extra}
  <a href="/logout">Logout</a>
</nav>
<div class="container">
<h1>{title}</h1>
{body}
</div>
</body></html>"""


def admin_page(title: str, body: str) -> str:
    return page(title, body, nav_extra='<a href="/admin">Admin</a>')


def badge(status: str) -> str:
    return f'<span class="badge badge-{status}">{status}</span>'


# ── Auth routes ────────────────────────────────────────────────────────────────

@app.get("/register", response_class=HTMLResponse)
async def register_get(request: Request, error: str = ""):
    err_html = f'<div class="alert alert-error">{error}</div>' if error else ""
    body = f"""{err_html}
    <div class="card">
      <h2>Create Advertiser Account</h2>
      <form method="post" action="/register">
        <label>Email</label><input name="email" type="email" required>
        <label>Password</label><input name="password" type="password" required>
        <button class="btn btn-primary">Register</button>
      </form>
      <p style="margin-top:16px;color:#64748b">Already have an account? <a href="/login" style="color:#7c8cf8">Login</a></p>
    </div>"""
    return page("Register", body)


@app.post("/register", response_class=HTMLResponse)
async def register_post(email: str = Form(...), password: str = Form(...)):
    ok = db.create_advertiser(email, hash_pw(password))
    if not ok:
        return RedirectResponse(f"/register?error=Email+already+registered", status_code=303)
    return RedirectResponse("/login?msg=Account+created!+Please+log+in.", status_code=303)


@app.get("/login", response_class=HTMLResponse)
async def login_get(error: str = "", msg: str = ""):
    err_html = f'<div class="alert alert-error">{error}</div>' if error else ""
    msg_html = f'<div class="alert alert-success">{msg}</div>' if msg else ""
    body = f"""{err_html}{msg_html}
    <div class="card">
      <h2>Advertiser Login</h2>
      <form method="post" action="/login">
        <label>Email</label><input name="email" type="email" required>
        <label>Password</label><input name="password" type="password" required>
        <button class="btn btn-primary">Login</button>
      </form>
      <p style="margin-top:16px;color:#64748b">No account? <a href="/register" style="color:#7c8cf8">Register</a></p>
    </div>"""
    return page("Login", body)


@app.post("/login")
async def login_post(email: str = Form(...), password: str = Form(...)):
    adv = db.get_advertiser_by_email(email)
    if not adv or adv["password_hash"] != hash_pw(password):
        return RedirectResponse("/login?error=Invalid+credentials", status_code=303)
    token = make_token()
    sessions[token] = adv["id"]
    resp = RedirectResponse("/", status_code=303)
    resp.set_cookie("session", token, httponly=True, max_age=86400 * 7)
    return resp


@app.get("/logout")
async def logout(session: Optional[str] = Cookie(default=None)):
    sessions.pop(session, None)
    admin_sessions.discard(session)
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie("session")
    return resp


# ── Advertiser portal ──────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
async def home(session: Optional[str] = Cookie(default=None)):
    adv = get_current_advertiser(session)
    if not adv:
        return RedirectResponse("/login", status_code=303)

    campaigns = db.get_campaigns_for_advertiser(adv["id"])
    rows = "".join(f"""
      <tr>
        <td>{c['title']}</td>
        <td>{badge(c['status'])}</td>
        <td>{c['users_reached']}</td>
        <td>{c['budget_ton']:.4f} TON</td>
        <td>{c['cost_per_user']} TON</td>
        <td><a href="/campaigns/{c['id']}" class="btn btn-sm btn-primary">View</a></td>
      </tr>""" for c in campaigns)

    body = f"""
    <div class="stat-grid" style="margin-bottom:24px">
      <div class="stat"><div class="val">{adv['balance_ton']:.4f}</div><div class="lbl">TON Balance</div></div>
      <div class="stat"><div class="val">{len(campaigns)}</div><div class="lbl">Campaigns</div></div>
    </div>
    <div class="card">
      <h2>My Campaigns <a href="/campaigns/new" class="btn btn-primary btn-sm" style="float:right">+ New Campaign</a></h2>
      <table>
        <tr><th>Title</th><th>Status</th><th>Reached</th><th>Budget</th><th>Per User</th><th></th></tr>
        {rows or '<tr><td colspan="6" style="color:#64748b">No campaigns yet.</td></tr>'}
      </table>
    </div>"""
    return page("Dashboard", body)


@app.get("/campaigns/new", response_class=HTMLResponse)
async def new_campaign_get(
    session: Optional[str] = Cookie(default=None),
    error: str = ""
):
    adv = get_current_advertiser(session)
    if not adv:
        return RedirectResponse("/login", status_code=303)

    err_html = f'<div class="alert alert-error">{error}</div>' if error else ""
    body = f"""{err_html}
    <div class="card">
      <h2>Create New Campaign</h2>
      <p class="hint" style="margin-bottom:16px;color:#94a3b8">
        Your balance: <strong>{adv['balance_ton']:.4f} TON</strong> &nbsp;|&nbsp;
        Cost per user: <strong>{TON_SEND_AMOUNT} TON sent + {TON_FEE_AMOUNT} TON fee = {TON_SEND_AMOUNT+TON_FEE_AMOUNT} TON total</strong>
      </p>
      <form method="post" action="/campaigns/new">
        <label>Campaign Title</label>
        <input name="title" required placeholder="e.g. My NFT Drop">
        <label>Ad Memo Text (max 500 chars — this is sent in the TON transaction)</label>
        <textarea name="memo_text" maxlength="500" required placeholder="Check out our new NFT collection at ton.diamonds! Use code TON10 for 10% off."></textarea>
        <label>Total Budget (TON)</label>
        <input name="budget_ton" type="number" step="0.001" min="{TON_SEND_AMOUNT+TON_FEE_AMOUNT}" required
               placeholder="Min {TON_SEND_AMOUNT+TON_FEE_AMOUNT}">
        <p class="hint">Budget ÷ {TON_SEND_AMOUNT+TON_FEE_AMOUNT} TON = max users reached</p>
        <button class="btn btn-primary">Create Campaign</button>
      </form>
    </div>"""
    return page("New Campaign", body)


@app.post("/campaigns/new")
async def new_campaign_post(
    title: str = Form(...),
    memo_text: str = Form(...),
    budget_ton: float = Form(...),
    session: Optional[str] = Cookie(default=None),
):
    adv = get_current_advertiser(session)
    if not adv:
        return RedirectResponse("/login", status_code=303)

    total_per_user = TON_SEND_AMOUNT + TON_FEE_AMOUNT
    if budget_ton < total_per_user:
        return RedirectResponse(
            f"/campaigns/new?error=Budget+must+be+at+least+{total_per_user}+TON",
            status_code=303
        )

    if adv["balance_ton"] < budget_ton:
        return RedirectResponse(
            "/campaigns/new?error=Insufficient+balance.+Please+top+up+first.",
            status_code=303
        )

    # Deduct from advertiser balance
    db.update_advertiser_balance(adv["id"], -budget_ton)

    db.create_campaign(
        advertiser_id=adv["id"],
        title=title,
        memo_text=memo_text,
        budget_ton=budget_ton,
        cost_per_user=TON_SEND_AMOUNT,
        fee_per_user=TON_FEE_AMOUNT,
    )
    return RedirectResponse("/", status_code=303)


@app.get("/campaigns/{campaign_id}", response_class=HTMLResponse)
async def view_campaign(
    campaign_id: int,
    session: Optional[str] = Cookie(default=None)
):
    adv = get_current_advertiser(session)
    if not adv:
        return RedirectResponse("/login", status_code=303)

    import database
    conn = database.get_conn()
    c = conn.execute("SELECT * FROM campaigns WHERE id=? AND advertiser_id=?",
                     (campaign_id, adv["id"])).fetchone()
    conn.close()
    if not c:
        raise HTTPException(404, "Campaign not found")

    total_per = c["cost_per_user"] + c["fee_per_user"]
    max_users = int(c["budget_ton"] / total_per) if total_per else 0

    body = f"""
    <div class="card">
      <h2>{c['title']} &nbsp; {badge(c['status'])}</h2>
      <p><strong>Memo:</strong> {c['memo_text']}</p><br>
      <div class="stat-grid">
        <div class="stat"><div class="val">{c['users_reached']}</div><div class="lbl">Users Reached</div></div>
        <div class="stat"><div class="val">{max_users}</div><div class="lbl">Estimated Max</div></div>
        <div class="stat"><div class="val">{c['budget_ton']:.4f}</div><div class="lbl">Remaining Budget (TON)</div></div>
        <div class="stat"><div class="val">{c['cost_per_user']}</div><div class="lbl">TON Sent / User</div></div>
      </div>
    </div>"""
    return page(f"Campaign: {c['title']}", body)


@app.get("/topup", response_class=HTMLResponse)
async def topup_get(session: Optional[str] = Cookie(default=None), error: str = ""):
    adv = get_current_advertiser(session)
    if not adv:
        return RedirectResponse("/login", status_code=303)

    from config import OXAPAY_CURRENCIES
    currency_options = "".join(
        f'<option value="{c}">{c}</option>' for c in OXAPAY_CURRENCIES
    )
    err_html = f'<div class="alert alert-error">{error}</div>' if error else ""
    body = f"""{err_html}
    <div class="card">
      <h2>Top Up Your Ad Balance</h2>
      <p style="color:#94a3b8;margin-bottom:20px">
        Pay instantly via <strong>@CryptoBot</strong>. Your balance is credited automatically the moment payment is confirmed — no waiting for admin approval.
      </p>
      <form method="post" action="/topup">
        <label>Currency</label>
        <select name="currency" style="width:100%;padding:10px 14px;border-radius:8px;border:1px solid #374151;background:#0f1117;color:#e8eaf6;font-size:15px;margin-bottom:16px">
          {currency_options}
        </select>
        <label>Amount</label>
        <input name="amount" type="number" step="0.000001" min="0.01" required placeholder="e.g. 5">
        <button class="btn btn-primary">Generate Payment Invoice</button>
      </form>
      <p style="margin-top:16px;color:#64748b;font-size:13px">Current balance: <strong>{adv['balance_ton']:.4f} TON</strong></p>
    </div>"""
    return page("Top Up Balance", body)


@app.post("/topup")
async def topup_post(
    currency: str = Form(...),
    amount: float = Form(...),
    session: Optional[str] = Cookie(default=None),
):
    adv = get_current_advertiser(session)
    if not adv:
        return RedirectResponse("/login", status_code=303)

    if amount <= 0:
        return RedirectResponse("/topup?error=Amount+must+be+positive", status_code=303)

    try:
        from oxapay import create_invoice
        invoice = await create_invoice(
            amount=amount,
            currency=currency,
            order_id=str(-adv["id"]),   # negative = advertiser top-up (mirrors bot convention)
            description=f"TON Ad Bot — advertiser top-up {amount} {currency}",
            lifetime=60,
        )
    except Exception as e:
        return RedirectResponse(f"/topup?error=Invoice+creation+failed:+{str(e)[:60]}", status_code=303)

    # Save pending deposit (auto-confirmed via webhook)
    db.create_deposit(
        telegram_id=-adv["id"],
        currency=currency,
        amount=amount,
        invoice_id=invoice.get("track_id"),
    )

    pay_link = invoice["pay_link"]
    # Redirect advertiser directly to OxaPay payment page
    return RedirectResponse(pay_link, status_code=303)


# ── Admin dashboard ────────────────────────────────────────────────────────────

@app.get("/admin/login", response_class=HTMLResponse)
async def admin_login_get(error: str = ""):
    err_html = f'<div class="alert alert-error">{error}</div>' if error else ""
    body = f"""{err_html}
    <div class="card">
      <h2>Admin Login</h2>
      <form method="post" action="/admin/login">
        <label>Password</label><input name="password" type="password" required>
        <button class="btn btn-primary">Login</button>
      </form>
    </div>"""
    return page("Admin Login", body)


@app.post("/admin/login")
async def admin_login_post(password: str = Form(...)):
    if hash_pw(password) != ADMIN_PASSWORD_HASH:
        return RedirectResponse("/admin/login?error=Wrong+password", status_code=303)
    token = make_token()
    admin_sessions.add(token)
    resp = RedirectResponse("/admin", status_code=303)
    resp.set_cookie("session", token, httponly=True, max_age=3600 * 8)
    return resp


@app.get("/admin", response_class=HTMLResponse)
async def admin_dashboard(session: Optional[str] = Cookie(default=None)):
    if not is_admin(session):
        return RedirectResponse("/admin/login", status_code=303)

    stats = db.get_admin_stats()
    balance = await get_wallet_balance(ADMIN_TON_WALLET)

    stat_items = [
        ("Total Users", stats["total_users"]),
        ("Active Users (w/ wallet)", stats["active_users"]),
        ("Advertisers", stats["total_advertisers"]),
        ("Campaigns", stats["total_campaigns"]),
        ("Active Campaigns", stats["active_campaigns"]),
        ("Total Deliveries", stats["total_deliveries"]),
        ("Pending Deposits", stats["pending_deposits"]),
        ("Wallet Balance", f"{balance:.4f} TON"),
    ]

    stat_html = "".join(
        f'<div class="stat"><div class="val">{v}</div><div class="lbl">{l}</div></div>'
        for l, v in stat_items
    )

    body = f"""
    <div class="stat-grid">{stat_html}</div>
    <div style="display:flex;gap:16px;margin-top:24px;flex-wrap:wrap">
      <a href="/admin/deposits" class="btn btn-primary">Manage Deposits</a>
      <a href="/admin/campaigns" class="btn btn-primary">Manage Campaigns</a>
      <a href="/admin/advertisers" class="btn btn-primary">View Advertisers</a>
    </div>"""
    return admin_page("Admin Dashboard", body)


@app.get("/admin/deposits", response_class=HTMLResponse)
async def admin_deposits(session: Optional[str] = Cookie(default=None)):
    if not is_admin(session):
        return RedirectResponse("/admin/login", status_code=303)

    import database as _db2
    conn = _db2.get_conn()
    all_deposits = conn.execute("""
        SELECT d.*, u.username
        FROM deposits d
        LEFT JOIN users u ON d.telegram_id = u.telegram_id
        ORDER BY d.created_at DESC LIMIT 100
    """).fetchall()
    conn.close()

    rows = "".join(f"""
      <tr>
        <td>{d["id"]}</td>
        <td>{"@"+d["username"] if (d["telegram_id"] or 0) > 0 and d["username"] else ("(advertiser)" if (d["telegram_id"] or 0) < 0 else "N/A")}</td>
        <td>{d["amount"]} {d["currency"]}</td>
        <td><span class="badge badge-{d["status"]}">{d["status"]}</span></td>
        <td><code style="font-size:11px">{d["invoice_id"] or "N/A"}</code></td>
      </tr>""" for d in all_deposits)

    body = f"""
    <div class="card">
      <h2>Deposit History <small style="font-size:13px;color:#64748b;font-weight:400">— auto-confirmed via CryptoPay webhook</small></h2>
      <table>
        <tr><th>#</th><th>User</th><th>Amount</th><th>Status</th><th>Invoice ID</th></tr>
        {rows or '<tr><td colspan="5" style="color:#64748b">No deposits yet.</td></tr>'}
      </table>
    </div>"""
    return admin_page("Deposits", body)


@app.get("/admin/campaigns", response_class=HTMLResponse)
async def admin_campaigns(session: Optional[str] = Cookie(default=None)):
    if not is_admin(session):
        return RedirectResponse("/admin/login", status_code=303)

    campaigns = db.get_all_campaigns()
    rows = "".join(f"""
      <tr>
        <td>{c['id']}</td>
        <td>{c['title']}</td>
        <td>{c['adv_email']}</td>
        <td>{badge(c['status'])}</td>
        <td>{c['users_reached']}</td>
        <td>{c['budget_ton']:.4f}</td>
        <td>
          {"" if c['status']=='active' else f'<form method="post" action="/admin/campaigns/{c["id"]}/activate" style="display:inline"><button class="btn btn-success btn-sm">Activate</button></form>'}
          {"" if c['status']!='active' else f'<form method="post" action="/admin/campaigns/{c["id"]}/pause" style="display:inline"><button class="btn btn-sm" style="background:#374151;color:#fff">Pause</button></form>'}
        </td>
      </tr>""" for c in campaigns)

    body = f"""
    <div class="card">
      <h2>All Campaigns</h2>
      <table>
        <tr><th>#</th><th>Title</th><th>Advertiser</th><th>Status</th><th>Reached</th><th>Budget</th><th>Action</th></tr>
        {rows or '<tr><td colspan="7" style="color:#64748b">No campaigns.</td></tr>'}
      </table>
    </div>"""
    return admin_page("Campaigns", body)


@app.post("/admin/campaigns/{cid}/activate")
async def activate_campaign(cid: int, session: Optional[str] = Cookie(default=None)):
    if not is_admin(session):
        return RedirectResponse("/admin/login", status_code=303)
    db.set_campaign_status(cid, "active")
    return RedirectResponse("/admin/campaigns", status_code=303)


@app.post("/admin/campaigns/{cid}/pause")
async def pause_campaign(cid: int, session: Optional[str] = Cookie(default=None)):
    if not is_admin(session):
        return RedirectResponse("/admin/login", status_code=303)
    db.set_campaign_status(cid, "paused")
    return RedirectResponse("/admin/campaigns", status_code=303)


@app.get("/admin/advertisers", response_class=HTMLResponse)
async def admin_advertisers(session: Optional[str] = Cookie(default=None)):
    if not is_admin(session):
        return RedirectResponse("/admin/login", status_code=303)

    import database
    conn = database.get_conn()
    advs = conn.execute("SELECT * FROM advertisers ORDER BY created_at DESC").fetchall()
    conn.close()

    rows = "".join(f"""
      <tr>
        <td>{a['id']}</td>
        <td>{a['email']}</td>
        <td>{a['balance_ton']:.4f} TON</td>
        <td>{datetime.fromtimestamp(a['created_at']).strftime('%Y-%m-%d')}</td>
      </tr>""" for a in advs)

    body = f"""
    <div class="card">
      <h2>Advertisers</h2>
      <table>
        <tr><th>#</th><th>Email</th><th>Balance</th><th>Joined</th></tr>
        {rows or '<tr><td colspan="4" style="color:#64748b">None.</td></tr>'}
      </table>
    </div>"""
    return admin_page("Advertisers", body)