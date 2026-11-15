import hashlib
from datetime import datetime, timezone
from bson import ObjectId
from flask import Blueprint, render_template, request, redirect, url_for, abort, flash
from flask_login import login_required, current_user
from .extensions import db
from .models import Organization, Assessment
from .security import audit
from .services.storage import mongo
from .services.ecology import parse_csv, calculate_ecology, number
from .services.inventory import inventory

bp=Blueprint('ecology',__name__,url_prefix='/ecology')


def object_id(value):
    if not ObjectId.is_valid(value): abort(404)
    return ObjectId(value)


def store_result(organization_id,rows,kind,name,parameters,extra=None,assessment_id=None,content_checksum=None):
    from .services.retention import rules
    result=calculate_ecology(rows,retention_rules=rules(),**parameters)
    timestamp=datetime.now(timezone.utc).isoformat()
    source={'organization_id':organization_id,'assessment_id':assessment_id,'kind':kind,'name':name,
        'uploaded_at':timestamp,'user_id':current_user.id,'records':rows,'records_count':len(rows),
        'content_checksum':content_checksum,'extra':extra or {},'ready':False}
    m=mongo()
    m.metrics_results.create_index([('organization_id',1),('calculated_at',-1)])
    m.source_metadata.create_index([('organization_id',1),('uploaded_at',-1)])
    sid=m.source_metadata.insert_one(source).inserted_id
    rid=None
    try:
        doc={'organization_id':organization_id,'assessment_id':assessment_id,'source_id':sid,'calculated_at':timestamp,
            'user_id':current_user.id,'metrics':result,'ready':False}
        rid=m.metrics_results.insert_one(doc).inserted_id
        audit('Инвентаризация' if kind=='filesystem' else 'Импорт CSV','source_metadata',sid,{'строк':len(rows),'организация':organization_id})
        db.session.commit()
        m.source_metadata.update_one({'_id':sid},{'$set':{'ready':True}})
        m.metrics_results.update_one({'_id':rid},{'$set':{'ready':True}})
    except Exception:
        # Do not expose incomplete imports on dashboard; compensate both Mongo writes.
        m.source_metadata.delete_one({'_id':sid})
        if rid: m.metrics_results.delete_one({'_id':rid})
        raise
    return rid


@bp.route('/',methods=['GET','POST'])
@login_required
def index():
    if request.method=='POST':
        org=db.get_or_404(Organization,request.form.get('organization_id',type=int))
        if not org.active: raise ValueError('Организация находится в архиве.')
        aid=request.form.get('assessment_id',type=int)
        if aid:
            a=db.get_or_404(Assessment,aid)
            if a.organization_id!=org.id: raise ValueError('Оценка принадлежит другой организации.')
        optional=lambda name: number(request.form[name],name) if request.form.get(name,'').strip() else None
        parameters={'control_mb':optional('control_mb'),'weights':[number(request.form.get(f'w{i}',.25),'Вес') for i in range(4)],
            'price':optional('price'),'energy':optional('energy'),'period':request.form.get('period','')[:100]}
        if request.form.get('kind')=='filesystem':
            rows,extra=inventory()
            rid=store_result(org.id,rows,'filesystem','Управляемый тестовый каталог',parameters,extra,aid)
            from .services.retention import auto_archive
            archived=auto_archive()
            if archived: flash(f'По правилам администратора автоматически архивировано файлов: {archived}. Снимок расчёта отражает состояние до архивирования.','success')
        else:
            upload=request.files.get('file')
            if not upload or not upload.filename.lower().endswith('.csv'):
                raise ValueError('Выберите CSV-файл в кодировке UTF-8.')
            data=upload.read()
            rows=parse_csv(data)
            rid=store_result(org.id,rows,'csv',upload.filename[:255],parameters,assessment_id=aid,content_checksum=hashlib.sha256(data).hexdigest())
        return redirect(url_for('ecology.detail',rid=str(rid)))
    query={'ready':True}
    oid=request.args.get('organization_id',type=int)
    if oid: query['organization_id']=oid
    results=list(mongo().metrics_results.find(query).sort('calculated_at',-1))
    if request.args.get('sort')=='I': results.sort(key=lambda r:r['metrics']['I'] if r['metrics']['I'] is not None else -1,reverse=True)
    orgs=Organization.query.order_by(Organization.name).all()
    return render_template('ecology.html',organizations=orgs,orgnames={o.id:o.name for o in orgs},results=results,oid=oid)


@bp.get('/<rid>')
@login_required
def detail(rid):
    result=mongo().metrics_results.find_one({'_id':object_id(rid),'ready':True})
    if not result: abort(404)
    source=mongo().source_metadata.find_one({'_id':result['source_id'],'ready':True})
    if not source: abort(404)
    q=request.args.get('q','').lower(); kind=request.args.get('type','')
    minimum=number(request.args.get('min_mb') or 0,'Минимальный объём')
    before=request.args.get('before','')
    if before:
        from datetime import date
        try: date.fromisoformat(before)
        except ValueError: raise ValueError('Дата фильтра должна иметь формат ГГГГ-ММ-ДД.')
    rows=[dict(r,index=i) for i,r in enumerate(source['records']) if q in (r['dataset_name']+' '+r['owner']+' '+r['category']).lower()
        and (not kind or r['type']==kind) and r['size_mb']>=minimum and (not before or r['last_accessed']<=before)]
    sort=request.args.get('sort','name')
    rows.sort(key=lambda r:r[{'size':'size_mb','date':'last_accessed'}.get(sort,'dataset_name')],reverse=sort=='size')
    return render_template('ecology_detail.html',result=result,m=result['metrics'],source=source,rows=rows,
        organization=db.session.get(Organization,result['organization_id']),types=sorted({r['type'] for r in source['records']}),q=q,
        chart={'components':result['metrics']['components'],'distribution':result['metrics']['distribution']['category']})


@bp.get('/<rid>/export.csv')
@login_required
def export(rid):
    result=mongo().metrics_results.find_one({'_id':object_id(rid),'ready':True})
    if not result: abort(404)
    from .main import csv_response
    org=db.session.get(Organization,result['organization_id'])
    rows=[['Показатель','Значение'],['Организация',org.name if org else ''],['Дата расчёта',result['calculated_at']]]
    labels={'I':'Индекс экологичности I','control_mb':'Контрольный объём, МБ','total_mb':'Общий объём, МБ',
        'duplicate_mb':'Избыточные копии, МБ','stale_mb':'Неиспользуемые данные, МБ','reclaimable_mb':'Потенциальное освобождение, МБ',
        'checksum_coverage':'Покрытие контрольными суммами','avg_age_days':'Средний возраст, дни','max_age_days':'Максимальный возраст, дни',
        'age_coverage':'Покрытие датами создания','incomplete_record_ratio':'Доля неполных записей','cost':'Стоимость, руб.',
        'energy':'Оценочная энергия, кВт·ч','saved_cost':'Потенциальное снижение стоимости, руб.','saved_energy':'Потенциальное снижение энергии, кВт·ч',
        'price':'Тариф, руб./ГБ','energy_rate':'Коэффициент, кВт·ч/ГБ','period':'Период','record_count':'Количество записей',
        'evaluated_on':'Дата оценки','retention_coverage':'Покрытие правилами хранения','expired_mb':'Просроченный объём, МБ',
        'expired_ratio':'Доля просроченного объёма','backup_copy_ratio':'Доля резервных копий','derived_copy_ratio':'Доля производных копий',
        'unverified_ratio':'Доля не прошедших верификацию','conflict_ratio':'Доля противоречий','anomaly_ratio':'Доля аномалий',
        'duplicate_cost':'Стоимость копий, руб.','stale_cost':'Стоимость старых данных, руб.',
        'duplicate_energy':'Энергия копий, кВт·ч','stale_energy':'Энергия старых данных, кВт·ч'}
    for key,value in result['metrics'].items():
        if not isinstance(value,(dict,list)): rows.append([labels.get(key,key),'Недостаточно данных' if value is None else value])
    rows += [[f'Вес {key}',value] for key,value in zip('VDSQ',result['metrics']['weights'])]
    rows += [['Причина неполного расчёта',reason] for reason in result['metrics']['reasons']]
    rows += [[k,v if v is not None else 'Недостаточно данных'] for k,v in result['metrics']['components'].items()]
    rows += [['Рекомендация',r] for r in result['metrics']['recommendations']]
    audit('Экспорт CSV','metrics_results',rid); db.session.commit()
    return csv_response(rows,'ecology.csv')
