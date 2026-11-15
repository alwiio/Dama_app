import pytest
import mongomock
from cryptography.fernet import Fernet
from werkzeug.security import generate_password_hash
from app import create_app
from app.extensions import db
from app.models import User,Organization
from app.services.catalog import seed_catalog

@pytest.fixture
def app(tmp_path):
    app=create_app({'TESTING':True,'SECRET_KEY':'test-only-session-key','ENCRYPTION_KEY':Fernet.generate_key(),
        'SQLALCHEMY_DATABASE_URI':f'sqlite:///{tmp_path}/test.sqlite','WTF_CSRF_ENABLED':False,
        'MONGO_TEST_DB':mongomock.MongoClient().test,'MANAGED_ROOT':str(tmp_path/'managed'),'BACKUP_ROOT':str(tmp_path/'backups')})
    with app.app_context():
        db.create_all();seed_catalog()
        for i,role in enumerate(['admin','steward','steward'],1):
            db.session.add(User(id=i,email=f'u{i}@example.test',full_name=f'Пользователь {i}',role=role,password_hash=generate_password_hash('test-password-123')))
        db.session.add(Organization(id=1,name='Тестовая организация',industry='Обучение'))
        db.session.commit()
    yield app
    with app.app_context(): db.session.remove();db.engine.dispose()

@pytest.fixture
def client(app): return app.test_client()

@pytest.fixture
def login(client):
    def run(uid=1):
        client.post('/logout')
        return client.post('/login',data={'email':f'u{uid}@example.test','password':'test-password-123'})
    return run
