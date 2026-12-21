# SecureShop

SecureShop is a Flask and SQLite e-commerce demonstration for the CET431 Software Security project (Phase 1 build, hardened in Phase 2).

## Features

- Account registration, login, logout, profile management and password change
- Product search, category filtering, and pagination
- Per-user carts, inventory checks, checkout, store credit, and coupons
- Coupons issued to an account: `SIGNUP30` at registration, `WELCOME10` at first sign-in
- User order history, a coupon wallet, and an admin dashboard
- CSRF protection on state-changing forms, server-side validation, password hashing, ownership checks, and security response headers

## Local setup

Requires Python 3.10 or newer.

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python run.py
```

Open http://127.0.0.1:5000. On first run, the app creates the SQLite database and sample catalog. It does not create accounts with published passwords. Register a regular account in the UI. To bootstrap an administrator on a trusted first run, set these environment variables before starting the app:

```powershell
$env:BOOTSTRAP_ADMIN_USERNAME = 'shopadmin'
$env:BOOTSTRAP_ADMIN_EMAIL = 'admin@example.test'
$env:BOOTSTRAP_ADMIN_PASSWORD = '<your own long random password>'
python run.py
```

Replace the password placeholder with your own value; do not paste it literally. Bootstrap creates an administrator only when no admin exists. Clear the bootstrap variables after the first launch. For deployment, set a long random `SECRET_KEY`, configure `DATABASE_URL`, serve through a production WSGI server and HTTPS reverse proxy, and set `SESSION_COOKIE_SECURE=true` and `TRUST_PROXY_HEADERS=true`. The development server is bound to `127.0.0.1` and must not be exposed publicly.

## Coupons (Phase 2)

Coupons are either **issued** to an account or **public**.

| Code | Discount | How it is obtained | Who can use it |
| --- | --- | --- | --- |
| `SIGNUP30` | 30% (max $100) | Issued once at registration | Only the account it was issued to |
| `WELCOME10` | 10% (max $100) | Issued once at first successful sign-in | Only the account it was issued to |
| `NEWSLETTER15` | 15% (max $50) | Public newsletter code | Any signed-in customer |

- Issuance is recorded in `user_coupons`, with a unique constraint on `(user_id, coupon_id, reason)`. Signing in again, or signing out and back in, cannot mint a second coupon.
- A private code typed by an account that does not hold it is rejected, so codes cannot be shared between accounts.
- Each coupon is still single-use per account (`coupon_redemptions`), and the redemption is recorded in the same transaction as the order.
- `NEWCUST5` was removed in Phase 2. If an older database still contains it, startup deletes it (or deactivates it when redemptions reference it).
- Customers see what they hold on **My Coupons**, and the checkout page lists the coupons that are still available.

## Security notes

- Passwords are stored with Werkzeug's password hashing. New passwords need 12-128 characters, at least three character types, no common words or number sequences, and must not contain the username or email name.
- Flask-WTF validates CSRF tokens on POST requests.
- SQLAlchemy ORM queries are used; user-controlled values are not interpolated into SQL.
- Jinja autoescaping remains enabled and no template marks data as safe.
- Login redirects are restricted to the current host.
- Product image URLs accept HTTP or HTTPS only, and product images are loaded with `referrerpolicy="no-referrer"`.
- Admin deletion actions deactivate products and coupons so order and redemption history remains intact.
- Security headers include a restrictive Content Security Policy (no inline scripts; the confirm dialogs use `static/js/app.js`), clickjacking protection, MIME sniffing protection, and a referrer policy. Authenticated pages are sent with `Cache-Control: no-store`.
- Sign-in, registration, newsletter signup, coupon entry and checkout are rate limited per address and per account. The limiter is in-process, so a multi-worker deployment needs a shared store (Redis) or edge rate limiting.
- Checkout runs in one transaction with conditional `UPDATE` statements: the cart is claimed, the credit is debited and the stock is decremented only when the database still agrees, so parallel submits cannot double-spend credit or oversell stock.
- Changing the email address on an account requires the current password.
- The sample store-credit workflow is for demonstration. It is not a payment processor; production commerce needs transactional payment integration, email verification, stronger concurrency controls, migrations, monitoring, and operational rate limiting.

Flask's session cookie is signed, not encrypted. Treat it as a bearer credential. The local signing key is generated into `instance/.secret_key` (mode 0600), which is excluded from version control. Never publish the key, database, or session cookie.

## Known limitations

- Money is stored as SQLite `FLOAT`. Totals are rounded to two decimals at every boundary, but production code should use integer cents or `NUMERIC`.
- Every new account starts with $1000 of demo store credit. Registration is rate limited, but a demo store has no email verification, so it is not a real anti-abuse control.
- The rate limiter keeps counters in process memory; restarting the app clears them.
- `db.create_all()` is used instead of migrations. One small startup step adds the `coupons.is_public` column to an older database; anything larger needs Alembic.

## Project structure

```text
app/
  routes/       Flask blueprints
  templates/    Server-rendered pages
  static/js/    Small script for confirm dialogs (CSP has no inline scripts)
  forms.py      WTForms validation and CSRF-aware forms
  models.py     SQLAlchemy models
  security.py   Rate limiter, password policy, coupon issuance
config.py       Application and cookie configuration
run.py          Local development entry point
tests/          Regression tests (Phase 1 + Phase 2)
```

Run the included regression suite with:

```powershell
python -m unittest discover -s tests -v
```
