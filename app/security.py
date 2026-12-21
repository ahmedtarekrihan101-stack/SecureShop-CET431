"""Small, dependency-free security helpers shared by the routes.

Three things live here:

* a thread-safe in-process rate limiter (no new third-party package),
* the password policy,
* coupon issuance, so a coupon can be handed to an account exactly once.
"""

import re
import threading
import time
from collections import deque

from flask import current_app, request
from sqlalchemy.exc import IntegrityError

from app import db
from app.models import Coupon, UserCoupon

# --------------------------------------------------------------------------
# Rate limiting
# --------------------------------------------------------------------------
# A single-process limiter is enough for this demo (it runs on one worker).
# With several workers each worker keeps its own counters, so a real
# deployment should move this to Redis or the reverse proxy. That trade-off
# is documented in the README.


class RateLimiter:
    """Fixed-window counter keyed by (bucket, client) pairs."""

    def __init__(self, max_keys=20000):
        self._lock = threading.Lock()
        self._hits = {}
        self._max_keys = max_keys

    def hit(self, bucket, key, limit, window_seconds):
        """Record one hit. Returns False when the caller is over the limit."""
        now = time.time()
        composite = (bucket, key)
        with self._lock:
            if len(self._hits) > self._max_keys:
                self._prune(now)
            timestamps = self._hits.setdefault(composite, deque())
            while timestamps and timestamps[0] <= now - window_seconds:
                timestamps.popleft()
            if len(timestamps) >= limit:
                return False
            timestamps.append(now)
            return True

    def reset(self, bucket, key):
        with self._lock:
            self._hits.pop((bucket, key), None)

    def clear(self):
        """Forget every counter (used by the tests)."""
        with self._lock:
            self._hits.clear()

    def _prune(self, now):
        for composite in list(self._hits):
            timestamps = self._hits[composite]
            while timestamps and timestamps[0] <= now - 3600:
                timestamps.popleft()
            if not timestamps:
                self._hits.pop(composite, None)


limiter = RateLimiter()


def client_ip():
    """Client address. Correct behind a proxy once ProxyFix is enabled."""
    return request.remote_addr or 'unknown'


def limit(bucket, limit_per_window, window_seconds, key=None):
    """Return True when the request is allowed."""
    return limiter.hit(bucket, key or client_ip(), limit_per_window, window_seconds)


def too_many_attempts(message):
    """Standard 429 response used by the throttled routes."""
    return message, 429


# --------------------------------------------------------------------------
# Password policy
# --------------------------------------------------------------------------

MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128

# Deliberately short: this is a course demo, not a breach corpus. The point is
# that length alone is not a policy.
COMMON_PASSWORDS = {
    '123456789012', '1234567890123', 'password1234', 'password12345',
    'qwertyuiop12', 'qwerty123456', 'iloveyou1234', 'welcome12345',
    'administrator', 'letmein12345', 'changeme1234', 'aaaaaaaaaaaa',
    '111111111111', 'abcabcabcabc', 'passwordpassword',
}

_COMMON_FRAGMENTS = ('password', 'qwerty', 'letmein', 'welcome', 'admin',
                     'iloveyou', 'changeme', '123456', 'abcdef')


def password_problems(password, username=None, email=None):
    """Return a list of human-readable policy violations (empty means OK)."""
    problems = []
    if len(password) < MIN_PASSWORD_LENGTH:
        problems.append('Password must be at least %d characters.' % MIN_PASSWORD_LENGTH)
    if len(password) > MAX_PASSWORD_LENGTH:
        problems.append('Password must be at most %d characters.' % MAX_PASSWORD_LENGTH)

    lowered = password.lower()
    if lowered in COMMON_PASSWORDS:
        problems.append('That password is too common. Choose something unique.')
    if any(fragment in lowered for fragment in _COMMON_FRAGMENTS):
        problems.append('Avoid dictionary words and number sequences such as "password" or "123456".')

    classes = sum(bool(re.search(pattern, password)) for pattern in
                  (r'[a-z]', r'[A-Z]', r'\d', r'[^A-Za-z0-9]'))
    if classes < 3:
        problems.append('Use at least three of: lowercase letters, uppercase letters, digits, symbols.')

    if len(set(password)) < 6:
        problems.append('Password repeats too few distinct characters.')

    for hint in (username, (email or '').split('@')[0]):
        if hint and len(hint) >= 3 and hint.lower() in lowered:
            problems.append('Password must not contain your username or email name.')
            break

    return problems


# --------------------------------------------------------------------------
# Coupons issued to an account
# --------------------------------------------------------------------------

SIGNUP_COUPON = 'SIGNUP30'
FIRST_LOGIN_COUPON = 'WELCOME10'

COUPON_REASON_SIGNUP = 'signup'
COUPON_REASON_FIRST_LOGIN = 'first_login'


def issue_coupon(user, code, reason):
    """Grant `code` to `user` once per (user, coupon, reason).

    Returns the new UserCoupon, or None when it was already issued (or the
    coupon does not exist). The unique constraint on user_coupons is the
    real guarantee: two concurrent logins cannot both insert a grant.
    """
    coupon = Coupon.query.filter_by(code=code).first()
    if coupon is None:
        return None

    already = UserCoupon.query.filter_by(
        user_id=user.id, coupon_id=coupon.id, reason=reason).first()
    if already:
        return None

    grant = UserCoupon(user_id=user.id, coupon_id=coupon.id, reason=reason)
    db.session.add(grant)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return None
    return grant


def issue_signup_coupon(user):
    return issue_coupon(user, SIGNUP_COUPON, COUPON_REASON_SIGNUP)


def issue_first_login_coupon(user):
    return issue_coupon(user, FIRST_LOGIN_COUPON, COUPON_REASON_FIRST_LOGIN)


def user_may_use_coupon(user, coupon):
    """Public coupons are open to everyone; issued coupons only to their owner."""
    if coupon.is_public:
        return True
    return UserCoupon.query.filter_by(user_id=user.id, coupon_id=coupon.id).first() is not None


def coupon_used_by(user, coupon):
    from app.models import CouponRedemption
    return CouponRedemption.query.filter_by(user_id=user.id, coupon_id=coupon.id).first() is not None


# --------------------------------------------------------------------------
# Misc
# --------------------------------------------------------------------------

def app_config(key, default=None):
    return current_app.config.get(key, default)
