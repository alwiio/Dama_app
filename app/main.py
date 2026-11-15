import csv
import io
from flask import Blueprint, render_template, request, redirect, url_for, Response, flash
from flask_login import login_required, current_user
from pymongo.errors import PyMongoError
from .extensions import db
from .models import Organization, Assessment, Setting, User
from .security import admin_required, audit, required, confirmed
from .services.storage import mongo

bp=Blueprint('main',__name__)


@bp.get('/')
def home():
    return redirect(url_for('main.dashboard') if current_user.is_authenticated else url_for('auth.login'))


@bp.get('/dashboard')
@login_required
def dashboard():
    organizations=Organization.query.order_by(Organization.name).all()
    oid=request.args.get('organization_id',type=int)
    if oid is None and organizations:
        oid=organizations[0].id
    assessments=Assessment.query.filter_by(organization_id=oid,status='completed').order_by(Assessment.completed_at).all()
    latest=assessments[-1] if assessments else None
    offline=False
    try:
        metrics=list(mongo().metrics_results.find({'organization_id':oid,'ready':True}).sort('calculated_at',1))
    except PyMongoError:
        metrics=[]; offline=True
    recent=metrics[-1] if metrics else None
    chart={'areas':latest.result['areas'] if latest else [],
        'maturity':{'labels':[a.completed_at.strftime('%d.%m.%Y') for a in assessments],'values':[a.result['M'] for a in assessments]},
        'ecology':{'labels':[m['calculated_at'][:10] for m in metrics],'values':[m['metrics']['I'] for m in metrics],'volumes':[m['metrics']['total_mb'] for m in metrics]},
        'distribution':recent['metrics']['distribution']['category'] if recent else {}}
    return render_template('dashboard.html',organizations=organizations,oid=oid,latest=latest,recent=recent,offline=offline,chart=chart,
        counts={'organizations':len(organizations),'assessments':Assessment.query.count(),'users':User.query.count()})


@bp.route('/organizations',methods=['GET','POST'])
@login_required
def organizations():
    if request.method=='POST':
        if current_user.role!='admin':
            from flask import abort
            abort(403)
        oid=request.form.get('id',type=int)
        org=db.get_or_404(Organization,oid) if oid else Organization()
        old={'name':org.name,'industry':org.industry,'active':org.active}
        org.name=required('name')
        org.industry=request.form.get('industry','')[:100]
        org.active=request.form.get('active')=='on'
        db.session.add(org); db.session.flush()
        audit('Изменение организации' if oid else 'Создание организации','organizations',org.id,{'до':old,'после':{'name':org.name,'industry':org.industry,'active':org.active}})
        db.session.commit()
        return redirect(url_for('main.organizations'))
    q=request.args.get('q','')
    rows=Organization.query.filter(db.or_(Organization.name.contains(q),Organization.industry.contains(q)))
    if request.args.get('state')=='active': rows=rows.filter_by(active=True)
    if request.args.get('state')=='archive': rows=rows.filter_by(active=False)
    rows=rows.order_by(Organization.name.desc() if request.args.get('sort')=='desc' else Organization.name)
    return render_template('organizations.html',rows=rows.all(),q=q)


@bp.post('/organizations/<int:oid>/delete')
@admin_required
def delete_organization(oid):
    confirmed('УДАЛИТЬ')
    org=db.get_or_404(Organization,oid)
    if Assessment.query.filter_by(organization_id=oid).first() or mongo().source_metadata.find_one({'organization_id':oid}):
        raise ValueError('У организации есть история. Переведите её в архив вместо удаления.')
    audit('Удаление организации','organizations',oid,{'name':org.name})
    db.session.delete(org); db.session.commit()
    return redirect(url_for('main.organizations'))


@bp.route('/about',methods=['GET','POST'])
@login_required
def about():
    setting=db.session.get(Setting,'author')
    if request.method=='POST':
        if current_user.role!='admin':
            from flask import abort
            abort(403)
        value={key:request.form.get(key,'').strip()[:2000] for key in setting.value}
        audit('Изменение автора','settings','author',{'до':setting.value,'после':value})
        setting.value=value; db.session.commit()
        flash('Сведения об авторе сохранены.','success')
        return redirect(url_for('main.about'))
    return render_template('about.html',author=setting.value)


def csv_response(rows,filename):
    output=io.StringIO(); writer=csv.writer(output)
    for row in rows:
        # Avoid spreadsheet formula execution when opening an exported CSV.
        writer.writerow(["'"+v if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@','\t','\r')) else v for v in row])
    return Response('\ufeff'+output.getvalue(),mimetype='text/csv; charset=utf-8',headers={'Content-Disposition':f'attachment; filename="{filename}"'})


@bp.get('/reports')
@login_required
def reports():
    oid=request.args.get('organization_id',type=int)
    query=Assessment.query.filter_by(status='completed')
    if oid: query=query.filter_by(organization_id=oid)
    rows=query.order_by(Assessment.completed_at.desc()).all()
    selected=request.args.getlist('compare',type=int)
    if len(selected)>2: raise ValueError('Выберите не более двух оценок для сравнения.')
    comparison=[a for a in rows if a.id in selected]
    if len(comparison)==2 and comparison[0].organization_id!=comparison[1].organization_id:
        raise ValueError('Для сравнения дат выберите две оценки одной организации.')
    return render_template('reports.html',rows=rows,organizations=Organization.query.all(),oid=oid,comparison=comparison)


@bp.get('/reports/maturity.csv')
@login_required
def export_maturity():
    rows=[['Оценка','Организация','Дата завершения','M','Область','Средний балл','Вес']]
    for a in Assessment.query.filter_by(status='completed').order_by(Assessment.completed_at):
        for area in a.result['areas']:
            rows.append([a.id,a.organization.name,a.completed_at.isoformat(),a.result['M'],area['name'],area['value'],area['weight']])
    audit('Экспорт CSV','assessments'); db.session.commit()
    return csv_response(rows,'maturity.csv')
