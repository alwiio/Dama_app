from datetime import datetime, timezone
from flask import current_app
from flask_login import UserMixin
from cryptography.fernet import Fernet
from sqlalchemy.types import TypeDecorator, Text
from .extensions import db


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class EncryptedText(TypeDecorator):
    """Шифрование подтверждающих сведений и комментариев в SQLite."""
    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        return Fernet(current_app.config['ENCRYPTION_KEY']).encrypt(value.encode()).decode()

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return Fernet(current_app.config['ENCRYPTION_KEY']).decrypt(value.encode()).decode()


class User(UserMixin, db.Model):
    __tablename__ = 'users'
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default='steward')
    full_name = db.Column(db.String(100), nullable=False)
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, default=now, nullable=False)
    __table_args__ = (db.CheckConstraint("role IN ('admin','steward')"),)

    @property
    def is_active(self):
        return self.active


class Organization(db.Model):
    __tablename__ = 'organizations'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(255), nullable=False, unique=True)
    industry = db.Column(db.String(100), default='')
    active = db.Column(db.Boolean, default=True, nullable=False)


class Area(db.Model):
    __tablename__ = 'dama_areas'
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(10), unique=True, nullable=False)
    name = db.Column(db.String(255), nullable=False)
    weight = db.Column(db.Float, nullable=False, default=1)
    __table_args__ = (db.CheckConstraint('weight > 0'),)
    criteria = db.relationship('Criterion', backref='area', order_by='Criterion.id')


class Criterion(db.Model):
    __tablename__ = 'criteria'
    id = db.Column(db.Integer, primary_key=True)
    area_id = db.Column(db.Integer, db.ForeignKey('dama_areas.id'), nullable=False)
    code = db.Column(db.String(10), unique=True, nullable=False)
    description = db.Column(db.Text, nullable=False)
    rubric = db.Column(db.JSON, nullable=False)
    max_score = db.Column(db.Integer, nullable=False, default=5)
    __table_args__ = (db.CheckConstraint('max_score = 5'),)


class Assessment(db.Model):
    __tablename__ = 'assessments'
    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.Integer, db.ForeignKey('organizations.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    started_at = db.Column(db.DateTime, default=now, nullable=False)
    completed_at = db.Column(db.DateTime)
    status = db.Column(db.String(20), default='draft', nullable=False)
    snapshot = db.Column(db.JSON, nullable=False)
    result = db.Column(db.JSON)
    organization = db.relationship('Organization')
    user = db.relationship('User')
    scores = db.relationship('Score', backref='assessment', cascade='all, delete-orphan')
    __table_args__ = (db.CheckConstraint("status IN ('draft','completed')"),)


class Score(db.Model):
    __tablename__ = 'scores'
    id = db.Column(db.Integer, primary_key=True)
    assessment_id = db.Column(db.Integer, db.ForeignKey('assessments.id'), nullable=False)
    criterion_id = db.Column(db.Integer, db.ForeignKey('criteria.id'), nullable=False)
    score = db.Column(db.Integer, nullable=False)
    comment = db.Column(EncryptedText, default='')
    evidence = db.Column(EncryptedText, default='')
    __table_args__ = (db.UniqueConstraint('assessment_id', 'criterion_id'), db.CheckConstraint('score BETWEEN 0 AND 5'))


class AuditLog(db.Model):
    __tablename__ = 'audit_log'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    action = db.Column(db.String(50), nullable=False)
    entity_type = db.Column(db.String(50))
    entity_id = db.Column(db.String(100))
    timestamp = db.Column(db.DateTime, default=now, nullable=False)
    details = db.Column(db.Text, default='')
    user = db.relationship('User')


class Setting(db.Model):
    __tablename__ = 'settings'
    key = db.Column(db.String(50), primary_key=True)
    value = db.Column(db.JSON, nullable=False)
