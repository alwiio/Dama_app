import math
from flask import Blueprint, render_template, request, redirect, url_for, flash
from werkzeug.security import generate_password_hash
from .extensions import db
from .models import User, Organization, Area, Criterion, AuditLog, Assessment
from .security import admin_required, audit, required, confirmed
from flask_login import current_user

bp = Blueprint('admin', __name__, url_prefix='/admin')


def password(value):
    if len(value) < 12 or len(value) > 128:
        raise ValueError('Пароль должен содержать от 12 до 128 символов.')
    return generate_password_hash(value)


@bp.route('/users', methods=['GET','POST'])
@admin_required
def users():
    if request.method == 'POST':
        uid=request.form.get('id')
        user=db.get_or_404(User,int(uid)) if uid else User()
        role=request.form.get('role')
        active=request.form.get('active') == 'on'
        if role not in ('admin','steward'):
            raise ValueError('Неизвестная роль.')
        if uid and user.id == current_user.id and (role != 'admin' or not active):
            raise ValueError('Нельзя отключить собственный доступ администратора.')
        old={'email':user.email,'role':user.role,'active':user.active}
        user.email=required('email').lower()
        if '@' not in user.email:
            raise ValueError('Введите корректную электронную почту.')
        user.full_name=required('full_name',100)
        user.role, user.active=role, active
        if request.form.get('password'):
            user.password_hash=password(request.form['password'])
        elif not uid:
            raise ValueError('Укажите пароль нового пользователя.')
        db.session.add(user)
        db.session.flush()
        audit('Изменение пользователя' if uid else 'Создание пользователя','users',user.id,{'до':old,'после':{'email':user.email,'role':role,'active':active}})
        db.session.commit()
        flash('Пользователь сохранён.','success')
        return redirect(url_for('admin.users'))
    return render_template('users.html',users=User.query.order_by(User.full_name).all())


@bp.post('/users/<int:uid>/delete')
@admin_required
def delete_user(uid):
    confirmed('УДАЛИТЬ')
    user=db.get_or_404(User,uid)
    if user.id == current_user.id or Assessment.query.filter_by(user_id=uid).first() or AuditLog.query.filter_by(user_id=uid).first():
        raise ValueError('Пользователь связан с историей или вошёл в систему. Отключите учётную запись вместо удаления.')
    audit('Удаление пользователя','users',uid,{'email':user.email})
    db.session.delete(user)
    db.session.commit()
    return redirect(url_for('admin.users'))


@bp.route('/catalog',methods=['GET','POST'])
@admin_required
def catalog():
    if request.method == 'POST':
        if request.form.get('kind') == 'area':
            area=db.get_or_404(Area,int(required('id')))
            weight=float(required('weight'))
            if not math.isfinite(weight) or weight<=0 or weight>10000:
                raise ValueError('Вес должен быть положительным конечным числом не более 10000.')
            old={'name':area.name,'weight':area.weight}
            area.name,area.weight=required('name'),weight
            audit('Изменение области','dama_areas',area.id,{'до':old,'после':{'name':area.name,'weight':weight}})
        else:
            c=db.get_or_404(Criterion,int(required('id')))
            old={'description':c.description,'rubric':c.rubric}
            c.description=required('description',2000)
            c.rubric=[required(f'r{i}',2000) for i in range(6)]
            audit('Изменение критерия','criteria',c.id,{'до':old,'после':{'description':c.description,'rubric':c.rubric}})
        db.session.commit()
        flash('Справочник обновлён. Новая редакция применяется к новым оценкам.','success')
        return redirect(url_for('admin.catalog'))
    return render_template('catalog.html',areas=Area.query.order_by(Area.id).all())


@bp.get('/audit')
@admin_required
def logs():
    q=request.args.get('q','')
    rows=AuditLog.query
    if q:
        rows=rows.filter(db.or_(AuditLog.action.contains(q),AuditLog.entity_type.contains(q),AuditLog.details.contains(q)))
    page=rows.order_by(AuditLog.id.desc()).paginate(page=request.args.get('page',1,type=int),per_page=50,error_out=False)
    return render_template('audit.html',page=page,q=q)


@bp.route('/retention',methods=['GET','POST'])
@admin_required
def retention():
    from .models import Setting
    from .services.retention import rules, candidates, execute
    from .services.inventory import seed_files
    if request.method=='POST':
        action=request.form.get('action')
        if action=='auto_setting':
            setting=db.session.get(Setting,'auto_archive')
            if setting is None:
                setting=Setting(key='auto_archive',value=False);db.session.add(setting)
            setting.value=request.form.get('enabled')=='on'
            audit('Настройка автоматического архива','settings','auto_archive',{'включено':setting.value})
        elif action=='seed':
            seed_files(); audit('Создание тестовых файлов','filesystem')
        elif action=='rule':
            category=required('category',100)
            archive=int(required('archive_days')); delete=int(required('delete_days'))
            if not 1<=archive<delete<=36500: raise ValueError('Сроки: 1 ≤ архивирование < удаление ≤ 36500 дней.')
            setting=db.session.get(Setting,'retention')
            old=dict(setting.value); updated=dict(old)
            updated[category]={'archive_days':archive,'delete_days':delete}
            setting.value=updated
            audit('Изменение retention','settings','retention',{'до':old,'после':updated})
        elif action=='remove_rule':
            setting=db.session.get(Setting,'retention'); value=dict(setting.value)
            value.pop(required('category'),None); setting.value=value
            audit('Удаление правила','settings','retention')
        elif action=='auto_archive':
            count=0
            for candidate in candidates():
                if not candidate['archived']:
                    execute(candidate['actual_path'],'archive',candidate['checksum'])
                    audit('Автоматическое архивирование','filesystem',candidate['actual_path']); db.session.commit(); count+=1
            flash(f'Правила применены: архивировано {count} файлов. Архив остаётся на том же диске.','success')
        elif action in ('archive','delete'):
            confirmed('УДАЛИТЬ' if action=='delete' else 'АРХИВ')
            relative=required('path',1000)
            execute(relative,action,required('checksum'))
            audit('Удаление тестового файла' if action=='delete' else 'Архивирование','filesystem',relative)
        else: raise ValueError('Неизвестная операция.')
        db.session.commit()
        return redirect(url_for('admin.retention'))
    return render_template('retention.html',rules=rules(),candidates=candidates(),auto_archive=bool(db.session.get(Setting,'auto_archive') and db.session.get(Setting,'auto_archive').value))


@bp.route('/backups',methods=['GET','POST'])
@admin_required
def backups():
    from .services.backups import list_backups, create_backup, verify_backup, restore_backup
    from flask_login import logout_user
    if request.method=='POST':
        action=request.form.get('action')
        if action=='create':
            result=create_backup(request.form.get('kind','full'),request.form.get('parent'))
            audit('Резервное копирование','backup_metadata',result['id'],{'тип':result['kind']})
            flash('Копия создана; контрольная сумма и цепочка проверены.','success')
        elif action=='verify':
            bid=required('id'); payload,state=verify_backup(bid)
            audit('Проверка восстановления','backup_metadata',bid,{'хеш':payload['state_hash']})
            flash('Копия восстановлена в изолированную SQLite в памяти. Проверены контрольные суммы цепочки, внешние ключи и ссылки MongoDB.','success')
        elif action=='restore':
            confirmed('ВОССТАНОВИТЬ')
            bid=required('id'); operator=current_user.email
            result=restore_backup(bid)
            # The current user might not exist in the restored database.
            from .models import AuditLog
            db.session.add(AuditLog(action='Восстановление',entity_type='backup_metadata',entity_id=bid,details=f'Оператор: {operator}; аварийная копия: {result["safety"]}'))
            db.session.commit(); logout_user()
            flash('Данные восстановлены. Войдите с учётной записью из копии.','success')
            return redirect(url_for('auth.login'))
        else: raise ValueError('Неизвестная операция.')
        db.session.commit()
        return redirect(url_for('admin.backups'))
    return render_template('backups.html',backups=list_backups())
