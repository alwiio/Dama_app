"""Авторская методика: объёмные доли, без округления промежуточных значений."""
import csv
import io
import math
import re
from datetime import date, datetime, timezone
from collections import defaultdict

REQUIRED=('dataset_name','size_mb','last_accessed','missing_fields_count','total_fields')


def number(value,label,minimum=0):
    try:
        value=float(value)
    except (TypeError,ValueError):
        raise ValueError(f'{label}: ожидается число.')
    if not math.isfinite(value) or value<minimum or value>1e15:
        raise ValueError(f'{label}: недопустимое число.')
    return value


def date_value(value,label,today):
    try:
        parsed=date.fromisoformat(value)
    except (TypeError,ValueError):
        raise ValueError(f'{label}: ожидается дата ГГГГ-ММ-ДД.')
    if parsed>today:
        raise ValueError(f'{label}: дата не может быть в будущем.')
    return parsed


def validate_rows(rows,today=None):
    today=today or datetime.now(timezone.utc).date()
    if not rows or len(rows)>10000:
        raise ValueError('Каталог должен содержать от 1 до 10000 строк.')
    out=[]
    for i,row in enumerate(rows,2):
        if any(k not in row or row[k] is None for k in REQUIRED):
            raise ValueError(f'Строка {i}: отсутствуют обязательные столбцы.')
        r=dict(row)
        r['dataset_name']=str(r['dataset_name']).strip()
        if not r['dataset_name'] or len(r['dataset_name'])>255:
            raise ValueError(f'Строка {i}: некорректное имя набора.')
        r['size_mb']=number(r['size_mb'],f'Строка {i}, size_mb')
        accessed=date_value(str(r['last_accessed']),f'Строка {i}, last_accessed',today)
        r['last_accessed']=accessed.isoformat()
        for field in ('missing_fields_count','total_fields'):
            v=number(r[field],f'Строка {i}, {field}')
            if not v.is_integer():
                raise ValueError(f'Строка {i}: количество полей должно быть целым.')
            r[field]=int(v)
        if r['missing_fields_count']>r['total_fields']:
            raise ValueError(f'Строка {i}: пустых полей больше, чем всего полей.')
        for key in ('created_at','modified_at'):
            if r.get(key):
                d=date_value(r[key],f'Строка {i}, {key}',today)
                r[key]=d.isoformat()
                if key=='created_at' and d>accessed:
                    raise ValueError(f'Строка {i}: создание позже последнего обращения.')
        if r.get('created_at') and r.get('modified_at') and r['created_at']>r['modified_at']:
            raise ValueError(f'Строка {i}: изменение раньше создания.')
        checksum=str(r.get('checksum') or '').strip().lower()
        if checksum and not re.fullmatch(r'(?:[0-9a-f]{32}|[0-9a-f]{64})',checksum):
            raise ValueError(f'Строка {i}: checksum должен быть MD5 (32) или SHA-256 (64 hex-символа).')
        r['checksum']=checksum
        for key in ('type','owner','category'):
            r[key]=str(r.get(key) or 'Не указано')[:255]
        for key,allowed in {'copy_kind':{'original','backup','derived'},'quality_status':{'ok','conflict','anomaly'},'verified':{'true','false'}}.items():
            if r.get(key) and r[key] not in allowed:
                raise ValueError(f'Строка {i}: недопустимое значение {key}.')
        out.append(r)
    by_hash=defaultdict(set)
    for r in out:
        if r['checksum']:
            by_hash[r['checksum']].add(r['size_mb'])
    if any(len(s)>1 for s in by_hash.values()):
        raise ValueError('Одинаковые контрольные суммы имеют разные размеры. Уточните каталог.')
    return out


def parse_csv(data,today=None):
    try:
        text=data.decode('utf-8-sig')
    except UnicodeDecodeError:
        raise ValueError('CSV должен быть в кодировке UTF-8.')
    if '\x00' in text:
        raise ValueError('CSV содержит недопустимые нулевые байты.')
    try:
        reader=csv.DictReader(io.StringIO(text),strict=True)
        fields=reader.fieldnames or []
        if len(fields)!=len(set(fields)) or not set(REQUIRED)<=set(fields):
            raise ValueError('Нужны уникальные столбцы: '+', '.join(REQUIRED))
        rows=[]
        for r in reader:
            if None in r:
                raise ValueError('В строке CSV больше значений, чем заголовков.')
            rows.append(r)
            if len(rows)>10000:
                raise ValueError('Не более 10000 строк.')
    except csv.Error:
        raise ValueError('Нарушена структура CSV.')
    return validate_rows(rows,today)


def calculate_ecology(rows,control_mb=None,weights=None,price=None,energy=None,period='',today=None,retention_rules=None):
    today=today or datetime.now(timezone.utc).date()
    rows=validate_rows(rows,today)
    weights=[.25]*4 if weights is None else [number(w,'Вес') for w in weights]
    if len(weights)!=4 or not math.isclose(sum(weights),1,abs_tol=1e-9):
        raise ValueError('Четыре неотрицательных веса должны давать сумму 1.')
    if control_mb is not None:
        control_mb=number(control_mb,'Контрольный объём')
        if control_mb<=0:
            raise ValueError('Контрольный объём должен быть больше нуля.')
    price=number(price,'Цена') if price is not None else None
    energy=number(energy,'Энергопотребление') if energy is not None else None
    if (price is not None or energy is not None) and not period.strip():
        raise ValueError('Укажите период для стоимости и энергопотребления.')
    total=sum(r['size_mb'] for r in rows)
    stale={i for i,r in enumerate(rows) if (today-date.fromisoformat(r['last_accessed'])).days>365}
    groups=defaultdict(list)
    for i,r in enumerate(rows):
        if r['checksum']:
            groups[r['checksum']].append(i)
    duplicate=set()
    for indices in groups.values():
        # Retain most recently accessed copy; candidates form a union with stale.
        indices.sort(key=lambda i:rows[i]['last_accessed'],reverse=True)
        duplicate.update(indices[1:])
    dup_mb=sum(rows[i]['size_mb'] for i in duplicate)
    stale_mb=sum(rows[i]['size_mb'] for i in stale)
    reclaim=sum(rows[i]['size_mb'] for i in stale|duplicate)
    fields=sum(r['total_fields'] for r in rows)
    missing=sum(r['missing_fields_count'] for r in rows)
    coverage=sum(bool(r['checksum']) for r in rows)/len(rows)
    components={'V':min(total/control_mb,1) if control_mb is not None else None,
        'D':dup_mb/total if total>0 and coverage==1 else None,
        'S':stale_mb/total if total>0 else None,'Q':missing/fields if fields>0 else None}
    reasons=[]
    if control_mb is None: reasons.append('Не задан контрольный объём.')
    if coverage<1: reasons.append('Не у всех объектов есть контрольные суммы; доля D неполна.')
    if total==0: reasons.append('Нулевой общий объём: объёмные доли не определены.')
    if fields==0: reasons.append('Нет проверяемых полей для Q.')
    index=sum(w*(1-v) for w,v in zip(weights,components.values())) if all(v is not None for v in components.values()) else None
    ages=[(today-date.fromisoformat(r['created_at'])).days for r in rows if r.get('created_at')]
    distribution={}
    for field in ('type','owner','category'):
        values=defaultdict(float)
        for r in rows: values[r[field]]+=r['size_mb']
        distribution[field]=dict(values)
    versions=defaultdict(list)
    for r in rows:
        key=re.sub(r'(?i)[_ -](?:v|version|версия)\d+(?=\.|$)','',r['dataset_name'])
        versions[key].append(r['dataset_name'])
    version_candidates=[v for v in versions.values() if len(set(v))>1]
    recommendations=[]
    if dup_mb: recommendations.append(f'Проверить и удалить избыточные копии: {dup_mb:.2f} МБ.')
    if stale_mb: recommendations.append(f'Согласовать архивирование неиспользуемых данных: {stale_mb:.2f} МБ.')
    if missing: recommendations.append(f'Заполнить {missing} обязательных полей в каталоге.')
    if not recommendations: recommendations.append('По доступным проверкам кандидатов на очистку нет; продолжайте регулярную инвентаризацию.')
    retention_rules=retention_rules or {}
    retention_known=[r for r in rows if r['category'] in retention_rules]
    expired_mb=sum(r['size_mb'] for r in retention_known if (today-date.fromisoformat(r['last_accessed'])).days>=retention_rules[r['category']]['delete_days'])
    copy_known=all(r.get('copy_kind') for r in rows)
    quality_known=all(r.get('quality_status') for r in rows)
    verification_known=all(r.get('verified') for r in rows)
    cost=lambda b,c: b/1024*c if c is not None else None
    return {'I':index,'components':components,'weights':weights,'control_mb':control_mb,'total_mb':total,
        'duplicate_mb':dup_mb,'stale_mb':stale_mb,'reclaimable_mb':reclaim,'checksum_coverage':coverage,
        'duplicate_indices':sorted(duplicate),'stale_indices':sorted(stale),'avg_age_days':sum(ages)/len(ages) if ages else None,
        'max_age_days':max(ages) if ages else None,'age_coverage':len(ages)/len(rows),
        'incomplete_record_ratio':sum(r['missing_fields_count']>0 for r in rows)/len(rows),
        'cost':cost(total,price),'energy':cost(total,energy),'saved_cost':cost(reclaim,price),'saved_energy':cost(reclaim,energy),
        'price':price,'energy_rate':energy,'period':period,'reasons':reasons,'recommendations':recommendations,
        'distribution':distribution,'version_candidates':version_candidates,'record_count':len(rows),
        'evaluated_on':today.isoformat(),'retention_rules':retention_rules,
        'retention_coverage':len(retention_known)/len(rows),'expired_mb':expired_mb,
        'expired_ratio':expired_mb/total if total and len(retention_known)==len(rows) else None,
        'backup_copy_ratio':sum(r['size_mb'] for r in rows if r.get('copy_kind')=='backup')/total if total and copy_known else None,
        'derived_copy_ratio':sum(r['size_mb'] for r in rows if r.get('copy_kind')=='derived')/total if total and copy_known else None,
        'unverified_ratio':sum(r.get('verified')=='false' for r in rows)/len(rows) if verification_known else None,
        'conflict_ratio':sum(r.get('quality_status')=='conflict' for r in rows)/len(rows) if quality_known else None,
        'anomaly_ratio':sum(r.get('quality_status')=='anomaly' for r in rows)/len(rows) if quality_known else None,
        'duplicate_cost':cost(dup_mb,price),'stale_cost':cost(stale_mb,price),
        'duplicate_energy':cost(dup_mb,energy),'stale_energy':cost(stale_mb,energy)}
