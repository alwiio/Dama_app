import hashlib
import shutil
from datetime import datetime, timezone
from pathlib import Path
from ..extensions import db
from ..models import Setting
from .inventory import managed_root, safe_file
from .storage import mongo


def rules():
    setting=db.session.get(Setting,'retention')
    return setting.value if setting else {}


def candidates():
    """Use a recorded inventory, validate the live file again before mutations."""
    latest=mongo().source_metadata.find_one({'kind':'filesystem','ready':True},sort=[('uploaded_at',-1)])
    if not latest: return []
    out=[]; policy=rules(); today=datetime.now(timezone.utc).date()
    for r in latest['records']:
        rule=policy.get(r['category'])
        if not rule: continue
        age=(today-datetime.fromisoformat(r['last_accessed']).date()).days
        if age<rule['archive_days']: continue
        relative=r['relative_path']
        archived='_archive/'+relative
        archived_path=managed_root()/archived
        is_archived=archived_path.is_file()
        actual=archived if is_archived else relative
        if not (managed_root()/actual).is_file(): continue
        out.append({**r,'actual_path':actual,'archived':is_archived,'age':age,
            'action':'delete' if age>=rule['delete_days'] else 'archive'})
    return out


def execute(relative,action,expected_checksum):
    candidate=next((r for r in candidates() if r['actual_path']==relative),None)
    if not candidate or candidate['checksum']!=expected_checksum:
        raise ValueError('Список кандидатов изменился. Выполните инвентаризацию заново.')
    path=safe_file(relative)
    if hashlib.sha256(path.read_bytes()).hexdigest()!=expected_checksum:
        raise ValueError('Файл изменился после инвентаризации. Операция отменена.')
    if action=='delete':
        if candidate['action']!='delete': raise ValueError('Срок удаления ещё не наступил.')
        path.unlink()
    elif action=='archive':
        if candidate['archived']: raise ValueError('Файл уже находится в архиве.')
        target=managed_root()/'_archive'/relative
        # Verify every existing parent before writing.
        if any(p.is_symlink() for p in [target,*target.parents]): raise ValueError('Символические ссылки запрещены.')
        if target.exists(): raise ValueError('Файл с таким именем уже находится в архиве.')
        target.parent.mkdir(parents=True,exist_ok=True)
        path.rename(target)
    else: raise ValueError('Неизвестная операция.')
    return candidate


def auto_archive():
    setting=db.session.get(Setting,'auto_archive')
    if not setting or not setting.value: return 0
    from ..security import audit
    count=0
    for candidate in candidates():
        if not candidate['archived']:
            execute(candidate['actual_path'],'archive',candidate['checksum'])
            audit('Автоматическое архивирование по правилу','filesystem',candidate['actual_path'])
            db.session.commit()
            count+=1
    db.session.commit()
    return count
