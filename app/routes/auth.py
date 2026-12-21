from urllib.parse import urljoin, urlparse
from flask import Blueprint, render_template, redirect, url_for, flash, request, session
from flask_login import login_user, logout_user, login_required, current_user
from app import db
from app.models import User
from app.forms import RegistrationForm, LoginForm
from app.security import (limit, client_ip, issue_signup_coupon,
                          issue_first_login_coupon, SIGNUP_COUPON, FIRST_LOGIN_COUPON)

bp = Blueprint('auth', __name__)

# Throttling windows. Registration is the expensive one to abuse: every new
# account starts with demo store credit.
LOGIN_LIMIT_PER_IP = 10          # attempts
LOGIN_LIMIT_WINDOW = 15 * 60
LOGIN_LIMIT_PER_USER = 5
REGISTER_LIMIT_PER_IP = 10
REGISTER_LIMIT_WINDOW = 60 * 60


@bp.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('shop.index'))

    form = RegistrationForm()
    if form.validate_on_submit():
        if not limit('register', REGISTER_LIMIT_PER_IP, REGISTER_LIMIT_WINDOW):
            flash('Too many accounts created from this address. Try again later.', 'danger')
            return render_template('auth/register.html', form=form, title='Register'), 429

        user = User(
            username=form.username.data.strip().lower(),
            email=form.email.data.strip().lower(),
            full_name=form.full_name.data or form.username.data,
            is_confirmed=True,          # For Phase 1 we auto-confirm
            store_credit=1000.00
        )
        user.set_password(form.password.data)
        db.session.add(user)
        db.session.commit()

        # Phase 2: every new account is issued SIGNUP30 exactly once.
        granted = issue_signup_coupon(user)
        flash('Registration successful! You can now log in.', 'success')
        if granted:
            flash('Welcome coupon %s (%d%% off) is now in your account.'
                  % (SIGNUP_COUPON, granted.coupon.discount_percent), 'info')
        return redirect(url_for('auth.login'))

    return render_template('auth/register.html', form=form, title='Register')


@bp.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('shop.index'))

    form = LoginForm()
    if form.validate_on_submit():
        username = form.username.data.strip().lower()

        # The per-account bucket is keyed on username *and* address, so one
        # address cannot lock a real customer out of their own account.
        per_user_key = '%s|%s' % (username, client_ip())
        if (not limit('login_ip', LOGIN_LIMIT_PER_IP, LOGIN_LIMIT_WINDOW) or
                not limit('login_user', LOGIN_LIMIT_PER_USER, LOGIN_LIMIT_WINDOW,
                          key=per_user_key)):
            flash('Too many sign-in attempts. Wait a few minutes and try again.', 'danger')
            return render_template('auth/login.html', form=form, title='Login'), 429

        user = User.query.filter_by(username=username).first()
        if user is None or not user.check_password(form.password.data):
            flash('Invalid username or password.', 'danger')
            return redirect(url_for('auth.login'))

        if not user.is_confirmed:
            flash('Please confirm your account first.', 'warning')
            return redirect(url_for('auth.login'))

        login_user(user, remember=form.remember_me.data)
        flash(f'Welcome back, {user.username}!', 'success')

        # Phase 2: WELCOME10 is issued on the first sign-in only. The grant
        # row is unique per (user, coupon, reason), so logging out and back in
        # cannot mint another one.
        granted = issue_first_login_coupon(user)
        if granted:
            flash('Your %s coupon (%d%% off) has been added to your account.'
                  % (FIRST_LOGIN_COUPON, granted.coupon.discount_percent), 'info')

        # Restrict redirects to this host. A leading // is network-path syntax,
        # so checking only startswith('/') would allow an external redirect.
        # With no ?next= the target is the store front: redirecting to '' used
        # to send an empty Location header, which bounced the user straight
        # back to the login page.
        next_page = request.args.get('next', '')
        if next_page:
            target = urlparse(urljoin(request.host_url, next_page))
            if target.scheme not in {'http', 'https'} or target.netloc != request.host:
                next_page = url_for('shop.index')
        else:
            next_page = url_for('shop.index')
        return redirect(next_page)

    return render_template('auth/login.html', form=form, title='Login')


@bp.route('/logout', methods=['POST'])
@login_required
def logout():
    logout_user()
    # Drop the rest of the session too, so a coupon left in the session does
    # not follow the next person who uses this browser.
    session.clear()
    flash('You have been logged out.', 'info')
    return redirect(url_for('shop.index'))
