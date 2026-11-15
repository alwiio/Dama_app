import os
import sqlite3
from pathlib import Path
from threading import RLock
from dotenv import load_dotenv
from flask import Flask, render_template, request
from flask_login import current_user
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from pymongo.errors import PyMongoError
from .extensions import db, login, csrf


@event.listens_for(Engine, 'connect')
def foreign_keys(connection, _):
    if isinstance(connection, sqlite3.Connection):
        connection.execute('PRAGMA foreign_keys=ON')


def create_app(config=None):
    load_dotenv()
    app = Flask(__name__, instance_relative_config=True)
    app.config.update(SECRET_KEY=os.environ.get('SECRET_KEY'), ENCRYPTION_KEY=os.environ.get('ENCRYPTION_KEY'),
        SQLALCHEMY_DATABASE_URI='sqlite:///dama.sqlite', SQLALCHEMY_TRACK_MODIFICATIONS=False,
        MONGO_URI=os.environ.get('MONGO_URI', 'mongodb://127.0.0.1:27017/'), MONGO_DB=os.environ.get('MONGO_DB', 'dama_ecology'),
        MAX_CONTENT_LENGTH=4*1024*1024, SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax',
        WTF_CSRF_TIME_LIMIT=7200)
    app.config.update(config or {})
    if not app.config['SECRET_KEY'] or not app.config['ENCRYPTION_KEY']:
        raise RuntimeError('Нет SECRET_KEY или ENCRYPTION_KEY. Выполните python scripts/setup_local.py.')
    from cryptography.fernet import Fernet
    Fernet(app.config['ENCRYPTION_KEY'])
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)
    app.config.setdefault('MANAGED_ROOT', str(Path(app.instance_path) / 'managed'))
    app.config.setdefault('BACKUP_ROOT', str(Path(app.instance_path) / 'backups'))
    app.extensions['operation_lock'] = RLock()
    db.init_app(app)
    login.init_app(app)
    csrf.init_app(app)
    login.login_view = 'auth.login'
    login.login_message = 'Войдите для продолжения.'
    from .models import User
    @login.user_loader
    def load_user(uid):
        user = db.session.get(User, int(uid))
        return user if user and user.active else None
    from .services.storage import init_mongo
    init_mongo(app)
    from .auth import bp as auth
    from .main import bp as main
    from .admin import bp as admin
    from .assessments import bp as assessments
    from .ecology import bp as ecology
    for bp in (auth, main, admin, assessments, ecology):
        app.register_blueprint(bp)
    from .cli import register_cli
    register_cli(app)
    @app.before_request
    def lock_request():
        # One local process: coordinated SQL/Mongo snapshots and restore.
        app.extensions['operation_lock'].acquire()
    @app.teardown_request
    def unlock_request(exc):
        try:
            app.extensions['operation_lock'].release()
        except RuntimeError:
            pass
    @app.after_request
    def headers(response):
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Referrer-Policy'] = 'same-origin'
        response.headers['Cache-Control'] = 'no-store'
        response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; form-action 'self'; frame-ancestors 'none'"
        return response
    @app.errorhandler(ValueError)
    def validation(exc):
        db.session.rollback()
        return render_template('error.html', code=400, message=str(exc)), 400
    @app.errorhandler(IntegrityError)
    def integrity(exc):
        db.session.rollback()
        return render_template('error.html', code=409, message='Запись уже существует или связана с историей. Изменение отменено.'), 409
    @app.errorhandler(PyMongoError)
    def mongo_error(exc):
        db.session.rollback()
        app.logger.warning('MongoDB operation failed: %s', type(exc).__name__)
        return render_template('error.html', code=503, message='MongoDB недоступна. Запустите docker compose up -d и повторите операцию. Результат не подменяется тестовыми данными.'), 503
    from werkzeug.exceptions import HTTPException
    @app.errorhandler(HTTPException)
    def http_error(exc):
        messages={400:'Проверьте данные формы и обновите страницу (возможен истёкший CSRF-токен).',403:'У вас нет прав на эту операцию.',404:'Запись или страница не найдена.',413:'Файл превышает ограничение 4 МБ.'}
        return render_template('error.html', code=exc.code, message=messages.get(exc.code,'Операция недоступна.')), exc.code
    @app.errorhandler(500)
    def server_error(exc):
        db.session.rollback()
        return render_template('error.html', code=500, message='Операция не завершена. Подробности записаны в серверный журнал.'), 500
    return app
