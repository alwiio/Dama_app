import hashlib
import os
import zlib
from datetime import datetime, timezone
from pathlib import Path
from flask import current_app


def managed_root():
    root=Path(current_app.config['MANAGED_ROOT'])
    root.mkdir(parents=True,exist_ok=True)
    return root


def safe_file(relative):
    root=managed_root()
    rel=Path(relative)
    if rel.is_absolute() or '..' in rel.parts:
        raise ValueError('Недопустимый путь.')
    path=root/rel
    if root.is_symlink() or any(p.is_symlink() for p in [path,*path.parents] if p!=root.parent):
        raise ValueError('Символические ссылки запрещены.')
    if not path.resolve().is_relative_to(root.resolve()) or not path.is_file():
        raise ValueError('Файл вне управляемого каталога или отсутствует.')
    if path.stat().st_nlink!=1:
        raise ValueError('Жёсткие ссылки запрещены.')
    return path


def seed_files():
    root=managed_root()
    root.joinpath('test').mkdir(exist_ok=True)
    samples={'test/clients_v1.csv':b'id,name\n1,Example\n'*100,
             'test/clients_copy.csv':b'id,name\n1,Example\n'*100,
             'test/clients_v2.csv':b'id,name\n1,Example updated\n'*100,
             'test/old_report.txt':b'Demonstration archive\n'*200}
    for name,data in samples.items():
        path=root/name
        if not path.exists():
            path.write_bytes(data)
            if name.endswith('old_report.txt'):
                old=datetime(2023,1,1,tzinfo=timezone.utc).timestamp()
                os.utime(path,(old,old))
    return len(samples)


def inventory():
    root=managed_root(); rows=[]; compressed=0; total_bytes=0
    for path in sorted(root.rglob('*')):
        if path.is_symlink():
            raise ValueError('В управляемом каталоге обнаружена символическая ссылка.')
        if not path.is_file(): continue
        if '_archive' in path.relative_to(root).parts: continue
        path=safe_file(str(path.relative_to(root)))
        if len(rows)>=1000 or path.stat().st_size>20*1024*1024:
            raise ValueError('Демонстрационная инвентаризация: до 1000 файлов, каждый до 20 МБ.')
        stat=path.stat(); data=path.read_bytes()
        # Do not let the scanner itself reset the recorded last-access date.
        after=path.stat()
        if after.st_mtime_ns==stat.st_mtime_ns and after.st_size==stat.st_size:
            os.utime(path,ns=(stat.st_atime_ns,stat.st_mtime_ns))
        if total_bytes+len(data)>100*1024*1024:
            raise ValueError('Общий объём тестовой директории ограничен 100 МБ.')
        compressed+=len(zlib.compress(data)); total_bytes+=len(data)
        fmt=lambda t:datetime.fromtimestamp(t,timezone.utc).date().isoformat()
        # Birth time is not portable; ctime is NOT a creation date.
        created=fmt(stat.st_birthtime) if hasattr(stat,'st_birthtime') else ''
        accessed=fmt(stat.st_atime)
        if created and created>accessed: created=''
        rows.append({'dataset_name':path.name,'relative_path':str(path.relative_to(root)),
            'size_mb':stat.st_size/(1024**2),'last_accessed':accessed,'created_at':created,
            'modified_at':fmt(stat.st_mtime),'checksum':hashlib.sha256(data).hexdigest(),
            'type':path.suffix or 'без расширения','owner':str(stat.st_uid),'category':path.relative_to(root).parts[0],
            'missing_fields_count':int(not created),'total_fields':7})
    if not rows:
        raise ValueError('Тестовый каталог пуст. Создайте демонстрационные файлы в административной панели.')
    return rows, {'compression_ratio':compressed/total_bytes if total_bytes else None,'compressed_bytes':compressed,'original_bytes':total_bytes}
