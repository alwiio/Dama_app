from flask import Blueprint, render_template, request, redirect, url_for, flash, session
from flask_login import login_user, logout_user, login_required, current_user
from werkzeug.security import check_password_hash
from .extensions import db
from .models import User
from .security import audit

bp = Blueprint('auth', __name__)


@bp.route('/login', methods=['GET','POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('main.dashboard'))
    if request.method == 'POST':
        user = User.query.filter_by(email=request.form.get('email','').strip().lower()).first()
        if user and user.active and check_password_hash(user.password_hash, request.form.get('password','')):
            session.clear()
            login_user(user)
            audit('Вход', 'users', user.id)
            db.session.commit()
            return redirect(url_for('main.dashboard'))
        flash('Неверная почта или пароль, либо учётная запись отключена.', 'danger')
        return render_template('login.html'), 401
    return render_template('login.html')


@bp.post('/logout')
@login_required
def logout():
    audit('Выход','users',current_user.id)
    db.session.commit()
    logout_user()
    session.clear()
    return redirect(url_for('auth.login'))
