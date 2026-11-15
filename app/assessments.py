from flask import Blueprint, render_template, request, redirect, url_for, abort, flash
from flask_login import login_required, current_user
from .extensions import db
from .models import Organization, Assessment, Score, now
from .security import audit, confirmed
from .services.catalog import snapshot
from .services.maturity import calculate_maturity

bp=Blueprint('assessments',__name__,url_prefix='/assessments')


def can_edit(a):
    return a.status=='draft' and (a.user_id==current_user.id or current_user.role=='admin')


@bp.route('/',methods=['GET','POST'])
@login_required
def index():
    if request.method=='POST':
        org=db.get_or_404(Organization,request.form.get('organization_id',type=int))
        if not org.active:
            raise ValueError('Организация находится в архиве.')
        a=Assessment(organization_id=org.id,user_id=current_user.id,snapshot=snapshot())
        db.session.add(a)
        db.session.flush()
        audit('Создание оценки','assessments',a.id)
        db.session.commit()
        return redirect(url_for('assessments.detail',aid=a.id))
    query=Assessment.query.join(Organization)
    q=request.args.get('q','')
    if q:
        query=query.filter(Organization.name.contains(q))
    status=request.args.get('status','')
    if status in ('draft','completed'):
        query=query.filter(Assessment.status==status)
    rows=query.all()
    sort=request.args.get('sort','date')
    rows.sort(key={'name':lambda a:a.organization.name,'M':lambda a:a.result['M'] if a.result else -1}.get(sort,lambda a:a.started_at),reverse=sort!='name')
    return render_template('assessments.html',rows=rows,organizations=Organization.query.filter_by(active=True).all(),q=q,status=status,sort=sort)


@bp.route('/<int:aid>',methods=['GET','POST'])
@login_required
def detail(aid):
    a=db.get_or_404(Assessment,aid)
    if request.method=='POST':
        if not can_edit(a):
            abort(403)
        values={}
        entries=[]
        for area in a.snapshot:
            for c in area['criteria']:
                cid=c['id']; raw=request.form.get(f'score_{cid}','')
                if raw=='':
                    continue
                try:
                    value=int(raw)
                except ValueError:
                    raise ValueError('Выберите целый балл от 0 до 5.')
                if value<0 or value>5:
                    raise ValueError('Баллы допустимы только от 0 до 5.')
                comment=request.form.get(f'comment_{cid}','').strip()
                evidence=request.form.get(f'evidence_{cid}','').strip()
                if max(len(comment),len(evidence))>4000:
                    raise ValueError('Комментарий или подтверждение длиннее 4000 символов.')
                values[cid]=value
                entries.append(Score(criterion_id=cid,score=value,comment=comment,evidence=evidence))
        result=calculate_maturity(a.snapshot,values) if request.form.get('action')=='complete' else None
        old={s.criterion_id:s.score for s in a.scores}
        a.scores.clear()
        db.session.flush()
        a.scores=entries
        if result:
            a.result=result; a.status='completed'; a.completed_at=now()
        audit('Завершение оценки' if result else 'Сохранение черновика','assessments',a.id,{'баллы до':old,'баллы после':values})
        db.session.commit()
        flash('Оценка завершена и защищена от изменений.' if result else 'Черновик сохранён.','success')
        return redirect(url_for('assessments.detail',aid=aid))
    return render_template('assessment_detail.html',a=a,scores={s.criterion_id:s for s in a.scores},editable=can_edit(a))


@bp.post('/<int:aid>/delete')
@login_required
def delete(aid):
    a=db.get_or_404(Assessment,aid)
    if not can_edit(a):
        abort(403)
    confirmed('УДАЛИТЬ')
    audit('Удаление черновика','assessments',aid)
    db.session.delete(a)
    db.session.commit()
    return redirect(url_for('assessments.index'))
