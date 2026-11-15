from functools import wraps
import json
from flask import abort, request
from flask_login import current_user, login_required
from .extensions import db
from .models import AuditLog


def admin_required(fn):
    @wraps(fn)
    @login_required
    def wrapped(*args, **kwargs):
        if current_user.role != 'admin':
            abort(403)
        return fn(*args, **kwargs)
    return wrapped


def audit(action, entity='', identifier=None, details=None):
    db.session.add(AuditLog(user_id=current_user.id if current_user.is_authenticated else None,
        action=action, entity_type=entity, entity_id=str(identifier) if identifier is not None else None,
        details=json.dumps(details or {}, ensure_ascii=False)))


def required(name, maxlen=255):
    value = request.form.get(name, '').strip()
    if not value or len(value) > maxlen:
        labels={'full_name':'ФИО','email':'Электронная почта','name':'Название','description':'Описание','weight':'Вес','category':'Категория','archive_days':'Срок архивирования','delete_days':'Срок удаления','id':'Идентификатор'}
        raise ValueError(f'Поле «{labels.get(name,name)}» обязательно, длина до {maxlen} символов.')
    return value


def confirmed(word):
    if request.form.get('confirm') != word:
        raise ValueError(f'Для подтверждения введите {word}.')
