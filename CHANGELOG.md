# Changelog

## Phase 2 (hardening + account coupons)

### Blocking bug fixed first

- **`app/forms.py:58` stopped the app from importing.** `URL(require_tld=True, schemes={'http', 'https'})` passes a `schemes` argument that WTForms 3.1.2 does not have, so `python run.py` died with `TypeError: URL.__init__() got an unexpected keyword argument 'schemes'`. Replaced with a small `HttpUrl` validator (`app/forms.py`) that rejects anything that is not a full `http://` or `https://` URL with a host, and still rejects embedded credentials.

### New: coupons issued to an account

- **`SIGNUP30` (30%) is issued at registration.** `app/routes/auth.py` calls `issue_signup_coupon()` right after the account is committed; the customer sees it in the confirmation flash and on **My Coupons**.
- **`WELCOME10` (10%) is issued on the first successful sign-in.** `issue_first_login_coupon()` runs after `login_user()`. Issuance is idempotent, so signing out and back in does not mint another coupon.
- **New model `UserCoupon`** (`app/models.py`): one row per `(user_id, coupon_id, reason)` with a unique constraint. That constraint, not an `if` statement, is what makes issuance once-per-account even under concurrent logins.
- **Private vs public codes.** `Coupon.is_public` is new. `WELCOME10` and `SIGNUP30` are private: they only work for an account that holds a grant, so the code cannot be shared with friends. `NEWSLETTER15` stays public because the newsletter form is open to visitors. Admin-created coupons default to public, with a checkbox for each.
- **`NEWCUST5` removed** from the seed data and from every reference. Startup also deletes it from an existing database (or deactivates it if redemptions point at it).
- **New pages:** My Coupons (`/account/coupons`) lists issued coupons with an Available/Used badge; the checkout page lists the coupons the customer can still use.

### Security fixes

| # | Finding | Fix |
| --- | --- | --- |
| 1 | Checkout was read-then-write, so parallel submits could place several orders against one balance and one stock count (confirmed: 6 parallel POSTs made 3 orders, 2 orders for one $59.99 charge, 40 units sold from 22). | `_place_order()` now claims the cart with a `DELETE ... WHERE user_id = :id` and checks the affected row count, debits credit with `UPDATE users SET store_credit = store_credit - :total WHERE id = :id AND store_credit >= :total`, and decrements stock with `UPDATE products SET stock = stock - :q WHERE id = :pid AND stock >= :q`, rolling back when a row count is not 1. |
| 2 | One-time coupons could be redeemed twice under concurrency. | The redemption insert relies on the existing unique `(user_id, coupon_id)` constraint; an `IntegrityError` rolls the whole order back with a friendly message. `used_count` is incremented with an atomic `UPDATE`. |
| 3 | Duplicate cart rows for the same product were possible under concurrency. | Unique constraint `uq_cart_user_product` on `cart_items`, with `IntegrityError` handling in `add_to_cart`. |
| 4 | No rate limiting anywhere: password guessing, account farming, coupon guessing. | In-process limiter (`app/security.py`) applied to login (10/15 min per address, 5/15 min per account+address), registration (10/h per address), newsletter (5/h), coupon entry (10/min per account) and checkout (30/min per account). Exceeding a limit returns a 429 page. |
| 5 | Weak passwords: only a length check, so `aaaaaaaaaaaa` and `123456789012` were accepted. | `password_problems()`: 12-128 characters, at least three character classes, at least six distinct characters, no common password or dictionary/number-sequence fragment, and it must not contain the username or the email name. |
| 6 | Registration told an attacker whether a username or an email existed. | One shared message for both cases. |
| 7 | The coupon form was an oracle: "invalid", "already used" and "limit reached" were different messages. | Unknown, un-issued, exhausted and misconfigured codes all return the same message; "already used" is only shown to the account that used it. |
| 8 | HSTS never reached the browser behind a TLS proxy (`request.is_secure` stayed false). | `ProxyFix` is applied when `TRUST_PROXY_HEADERS=true`, so `request.is_secure` and generated URLs reflect the real scheme. |
| 9 | Authenticated pages (orders, coupons, cart) were cacheable. | `Cache-Control: no-store, private` on authenticated responses. |
| 10 | CSP forbade inline scripts, but the admin delete buttons used `onsubmit="return confirm(...)"`, so the confirmations silently did nothing. | `data-confirm` attributes plus `static/js/app.js`. Also removed `data:` from `img-src` and added `referrerpolicy="no-referrer"` to product images so third-party image hosts do not learn the page URL. |
| 11 | The email address on an account could be changed with only a session cookie (it is the address password resets would use). | Changing the email requires the current password. |
| 12 | No way to change a password at all. | `/account/password`, rate limited, requires the current password, and rejects reusing it. |
| 13 | The last administrator could be demoted, locking everyone out of the admin area. | `toggle_admin` refuses to demote the only remaining admin. |
| 14 | Successful login redirected to `''`, sending an empty `Location` header, so the browser bounced back to the login page. | Default the target to the store front before the host check. |
| 15 | No request size cap: a huge form body was parsed into memory. | `MAX_CONTENT_LENGTH = 1 MB`, with a 413 page. |
| 16 | The Werkzeug debugger could be turned on while bound to a public interface. | `run.py` refuses to start with `FLASK_DEBUG` on unless the bind address is loopback. |
| 17 | Unhandled errors rendered the framework's default page. | Plain 400/403/404/413/429/500 pages with no internals. |
| 18 | A product with no description crashed the store front (`description[:60]` on `None`). | Template guards the value. |
| 19 | An admin could configure a 90% coupon that the checkout silently capped at 50%. | The admin form is limited to the 50% ceiling the checkout enforces. |
| 20 | `Werkzeug==3.0.3` is affected by GHSA-q34m-jh98-gwm2 (form-data resource exhaustion). | Pinned `Werkzeug==3.0.6`. |
| 21 | Logout left the rest of the session (for example a coupon code) behind for the next person on the browser. | `session.clear()` on logout. |

### Verified, not changed (already correct)

Password hashing (scrypt), CSRF on every POST, ownership checks on cart items and orders, `HttpOnly`/`SameSite=Lax` session cookie, `session_protection='strong'`, safe `?next=` handling, POST-only logout, ORM-only queries, autoescaping with no `|safe`, admin decorator on every admin route, secret key generated to `instance/.secret_key` at mode 0600 and git-ignored, no secrets in the repository.

### Tests

- `tests/test_csrf_product.py` still passes unchanged.
- `tests/test_phase2_coupons.py` added: seeded coupons, `SIGNUP30` once at registration, `WELCOME10` once at first login (and not again after repeated logins), per-account grants, private code rejected for an account that does not hold it, public code accepted, discount math and redemption recorded, overspend refused, password policy.

### Files touched

`config.py`, `run.py`, `requirements.txt`, `README.md`, `app/__init__.py`, `app/models.py`, `app/forms.py`, `app/security.py` (new), `app/routes/auth.py`, `app/routes/shop.py`, `app/routes/account.py`, `app/routes/admin.py`, `app/templates/base.html`, `app/templates/account/{index,profile,coupons,password}.html`, `app/templates/shop/{index,product_detail,cart,checkout}.html`, `app/templates/admin/{products,coupons,coupon_form}.html`, `app/templates/errors/error.html` (new), `app/static/js/app.js` (new), `tests/test_phase2_coupons.py` (new).
