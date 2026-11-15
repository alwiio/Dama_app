"""Encrypted logical snapshots and row/document deltas with a verified parent chain.

This local application must run in one process. The application lock coordinates
requests. Direct database writers must be stopped before backup or restore.
"""
import hashlib
import json
import re
import sqlite3
import tempfile
import uuid
from pathlib import Path
from datetime import datetime, timezone
from bson import json_util
from cryptography.fernet import Fernet, InvalidToken
from flask import current_app
from ..extensions import db
from .storage import mongo, COLLECTIONS


def encode(value):
    return json_util.dumps(value,sort_keys=True,separators=(',',':')).encode()


def digest(value):
    return hashlib.sha256(encode(value)).hexdigest()


def root():
    path=Path(current_app.config['BACKUP_ROOT']); path.mkdir(parents=True,exist_ok=True)
    return path


def backup_path(bid):
    if not re.fullmatch(r'[0-9a-f]{32}',bid): raise ValueError('Некорректный идентификатор копии.')
    path=root()/f'{bid}.json'
    if path.is_symlink(): raise ValueError('Символические ссылки запрещены.')
    return path


def current_state():
    db.session.remove()
    sql={}
    # Raw DBAPI rows preserve encrypted columns and SQLite JSON representations.
    raw=db.engine.raw_connection()
    try:
        for table in db.metadata.sorted_tables:
            cursor=raw.execute(f'SELECT * FROM "{table.name}"')
            names=[c[0] for c in cursor.description]
            pk=list(table.primary_key.columns)[0].name
            rows=[dict(zip(names,row)) for row in cursor.fetchall()]
            sql[table.name]={str(row[pk]):row for row in rows}
    finally:
        raw.close()
    return {'sqlite':sql,'mongo':{name:{str(doc['_id']):doc for doc in mongo()[name].find()} for name in COLLECTIONS}}


def delta(before,after):
    return {kind:{name:{'upsert':{key:row for key,row in records.items() if key not in before[kind][name] or encode(row)!=encode(before[kind][name][key])},
        'delete':[key for key in before[kind][name] if key not in records]} for name,records in after[kind].items()} for kind in after}


def apply_delta(state,patch):
    for kind,collections in patch.items():
        for name,changes in collections.items():
            for key in changes['delete']: state[kind][name].pop(key,None)
            state[kind][name].update(changes['upsert'])
    return state


def load_chain(bid,seen=None):
    seen=set() if seen is None else seen
    if bid in seen or len(seen)>100: raise ValueError('Цикл или слишком длинная цепочка копий.')
    seen.add(bid)
    path=backup_path(bid)
    try:
        envelope=json.loads(path.read_text())
        token=envelope['payload'].encode()
        if hashlib.sha256(token).hexdigest()!=envelope['sha256']: raise ValueError('Контрольная сумма копии не совпадает.')
        payload=json_util.loads(Fernet(current_app.config['ENCRYPTION_KEY']).decrypt(token))
        if payload['id']!=bid or payload['schema']!=1: raise ValueError('Неподдерживаемый формат копии.')
        if payload['kind']=='full':
            state=payload['data']
        elif payload['kind']=='incremental':
            parent,state=load_chain(payload['parent'],seen)
            if parent['state_hash']!=payload['parent_hash']: raise ValueError('Родительская копия не соответствует цепочке.')
            state=apply_delta(state,payload['data'])
        else: raise ValueError('Неизвестный тип резервной копии.')
        if digest(state)!=payload['state_hash']: raise ValueError('Итоговая контрольная сумма данных не совпадает.')
        return payload,state
    except (OSError,KeyError,TypeError,json.JSONDecodeError,InvalidToken) as exc:
        raise ValueError('Копия отсутствует, повреждена или зашифрована другим ключом.') from exc


def list_backups():
    result=[]
    for path in root().glob('*.json'):
        try:
            envelope=json.loads(path.read_text())
            result.append({**envelope['info'],'bytes':path.stat().st_size})
        except (OSError,ValueError,KeyError):
            continue
    return sorted(result,key=lambda row:row['created_at'],reverse=True)


def create_backup(kind='full',parent=None):
    if kind not in ('full','incremental'): raise ValueError('Неизвестный вид резервирования.')
    state=current_state(); bid=uuid.uuid4().hex
    payload={'schema':1,'id':bid,'kind':kind,'created_at':datetime.now(timezone.utc).isoformat(),
        'parent':None,'state_hash':digest(state),'data':state}
    if kind=='incremental':
        if not parent: raise ValueError('Выберите родительскую копию.')
        previous,before=load_chain(parent)
        payload.update(parent=parent,parent_hash=previous['state_hash'],data=delta(before,state))
    token=Fernet(current_app.config['ENCRYPTION_KEY']).encrypt(encode(payload))
    checksum=hashlib.sha256(token).hexdigest()
    info={key:payload[key] for key in ('id','kind','created_at','parent','state_hash')}
    info['sha256']=checksum
    path=backup_path(bid)
    temp=path.with_suffix('.tmp')
    temp.write_text(json.dumps({'info':info,'sha256':checksum,'payload':token.decode()},ensure_ascii=False))
    temp.chmod(0o600); temp.replace(path)
    load_chain(bid)
    try:
        mongo().backup_metadata.insert_one({**info,'size_bytes':path.stat().st_size,'verified':True})
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return info


def stage_sqlite(state):
    expected={t.name for t in db.metadata.sorted_tables}
    if set(state['sqlite'])!=expected or set(state['mongo'])!=set(COLLECTIONS):
        raise ValueError('Схема копии не соответствует приложению.')
    # Reuse live schema in a disposable database; restore no live data yet.
    staged=sqlite3.connect(':memory:')
    raw=db.engine.raw_connection()
    try:
        raw.driver_connection.backup(staged)
    finally: raw.close()
    try:
        staged.execute('PRAGMA foreign_keys=OFF')
        with staged:
            for table in reversed(db.metadata.sorted_tables): staged.execute(f'DELETE FROM "{table.name}"')
            for table in db.metadata.sorted_tables:
                for row in state['sqlite'][table.name].values():
                    columns=[c.name for c in table.columns]
                    if set(row)!=set(columns): raise ValueError('Неподдерживаемые поля в копии.')
                    names=','.join(f'"{name}"' for name in columns)
                    staged.execute(f'INSERT INTO "{table.name}" ({names}) VALUES ({",".join("?" for _ in columns)})',[row[c] for c in columns])
        if staged.execute('PRAGMA integrity_check').fetchone()[0]!='ok' or staged.execute('PRAGMA foreign_key_check').fetchall():
            raise ValueError('Копия не прошла проверку целостности SQLite.')
        if not staged.execute("SELECT 1 FROM users WHERE role='admin' AND active=1").fetchone():
            raise ValueError('В копии нет активного администратора.')
        return staged
    except Exception:
        staged.close(); raise


def verify_backup(bid):
    payload,state=load_chain(bid)
    staged=stage_sqlite(state); staged.close()
    orgs=set(state['sqlite']['organizations'])
    sources=state['mongo']['source_metadata']
    for doc in sources.values():
        if str(doc['organization_id']) not in orgs: raise ValueError('Источник ссылается на отсутствующую организацию.')
    for doc in state['mongo']['metrics_results'].values():
        if str(doc['source_id']) not in sources: raise ValueError('Расчёт ссылается на отсутствующий источник.')
    return payload,state


def replace_mongo(state):
    for name,records in state['mongo'].items():
        collection=mongo()[name]
        collection.delete_many({})
        if records: collection.insert_many(list(records.values()))


def restore_backup(bid):
    payload,state=verify_backup(bid)
    before=current_state()
    # Keep a recovery point on disk even if MongoDB fails part-way through restore.
    safety=create_backup('full')
    staged=stage_sqlite(state)
    raw=None
    try:
        replace_mongo(state)
        db.session.remove()
        raw=db.engine.raw_connection()
        staged.backup(raw.driver_connection)
        raw.commit()
    except Exception as exc:
        try:
            replace_mongo(before)
            undo=stage_sqlite(before)
            if raw is None: raw=db.engine.raw_connection()
            undo.backup(raw.driver_connection); raw.commit(); undo.close()
        except Exception as recovery_error:
            current_app.logger.exception('Restore compensation failed')
            raise ValueError(f'Восстановление прервано. Требуется восстановить аварийную копию {safety["id"]} после запуска MongoDB.') from recovery_error
        raise ValueError('Восстановление отменено, исходное состояние возвращено.') from exc
    finally:
        staged.close()
        if raw: raw.close()
        db.session.remove()
    return {'restored':bid,'safety':safety['id'],'state_hash':payload['state_hash']}
