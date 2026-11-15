import click
from flask import current_app
from flask.cli import with_appcontext
from werkzeug.security import generate_password_hash
from .extensions import db
from .models import User, Organization, Assessment, Score, AuditLog, now
from .services.catalog import seed_catalog, snapshot
from .services.maturity import calculate_maturity


def register_cli(app):
    @app.cli.command('init-db')
    def init_db():
        db.create_all(); seed_catalog()
        db.session.add(AuditLog(action='Инициализация базы через CLI',entity_type='system'))
        db.session.commit()
        click.echo('SQLite и справочник 5 × 4 готовы.')

    @app.cli.command('create-admin')
    @click.option('--email',prompt='Почта администратора')
    @click.option('--name',prompt='Имя администратора')
    @click.password_option(prompt='Пароль (не менее 12 символов)')
    def create_admin(email,name,password):
        from .admin import password as hash_password
        email=email.strip().lower()
        if '@' not in email or not name.strip(): raise click.ClickException('Укажите почту и имя.')
        if User.query.filter_by(email=email).first(): raise click.ClickException('Пользователь уже существует.')
        user=User(email=email,full_name=name,role='admin',password_hash=hash_password(password))
        db.session.add(user);db.session.flush()
        db.session.add(AuditLog(user_id=user.id,action='Создание администратора через CLI',entity_type='users',entity_id=str(user.id)))
        db.session.commit(); click.echo('Администратор создан.')

    @app.cli.command('seed-demo')
    def seed_demo():
        user=User.query.filter_by(role='admin',active=True).first()
        if not user: raise click.ClickException('Сначала создайте администратора.')
        from datetime import timedelta
        from flask_login import login_user
        from .ecology import store_result
        from .services.ecology import parse_csv
        from .services.inventory import seed_files
        from pathlib import Path
        from .services.storage import mongo
        mongo().command('ping')
        for name,base in [('Северный контур (демо)',1),('Вектор данных (демо)',3)]:
            org=Organization.query.filter_by(name=name).first()
            if org is None:
                org=Organization(name=name,industry='Учебная организация')
                db.session.add(org); db.session.flush()
            existing=Assessment.query.filter_by(organization_id=org.id,status='completed').order_by(Assessment.id.desc()).first()
            a=existing
            for age,bonus in ([] if existing else [(45,0),(0,1)]):
                snap=snapshot()
                values={c['id']:min(5,base+bonus+(c['id']%3==0)) for a in snap for c in a['criteria']}
                a=Assessment(organization_id=org.id,user_id=user.id,snapshot=snap,status='completed',started_at=now()-timedelta(days=age+1),completed_at=now()-timedelta(days=age),result=calculate_maturity(snap,values))
                db.session.add(a); db.session.flush()
                for cid,value in values.items(): db.session.add(Score(assessment_id=a.id,criterion_id=cid,score=value,comment='Обоснованно смоделированные учебные данные',evidence='Демонстрационный сценарий'))
            db.session.commit()
            with app.test_request_context():
                login_user(user)
                filename='catalog_low.csv' if base==1 else 'catalog_high.csv'
                data=(Path(app.root_path).parent/'demo'/filename).read_bytes()
                if not mongo().source_metadata.find_one({'organization_id':org.id,'name':filename,'ready':True}):
                    store_result(org.id,parse_csv(data),'csv',filename,{'control_mb':20000,'price':2,'energy':.01,'period':'месяц'},assessment_id=a.id)
        seed_files()
        db.session.add(AuditLog(user_id=user.id,action='Подготовка демонстрации через CLI',entity_type='system'))
        db.session.commit()
        click.echo('Демонстрационные организации, оценки, расчёты MongoDB и тестовые файлы готовы (повторный запуск не дублирует данные).')

    @app.cli.command('backup')
    @click.option('--kind',type=click.Choice(['full','incremental']),default='full')
    @click.option('--parent',default=None)
    def backup(kind,parent):
        from .services.backups import create_backup
        result=create_backup(kind,parent)
        db.session.add(AuditLog(action='Резервное копирование через CLI',entity_type='backup_metadata',entity_id=result['id']))
        db.session.commit()
        click.echo(f"Копия {result['id']} ({result['kind']}); SHA-256 {result['sha256']}")

    @app.cli.command('verify-backup')
    @click.argument('backup_id')
    def verify(backup_id):
        from .services.backups import verify_backup
        payload,_=verify_backup(backup_id)
        click.echo(f"Цепочка и восстановленная структура корректны: {payload['state_hash']}")

    @app.cli.command('restore-backup')
    @click.argument('backup_id')
    @click.confirmation_option(prompt='Сервер остановлен? Заменить SQLite и MongoDB выбранной копией?')
    def restore(backup_id):
        from .services.backups import restore_backup
        from .models import AuditLog
        result=restore_backup(backup_id)
        db.session.add(AuditLog(action='Восстановление через CLI',entity_type='backup_metadata',entity_id=backup_id,
            details=f"Аварийная копия: {result['safety']}"))
        db.session.commit()
        click.echo(f"Данные восстановлены. Аварийная копия: {result['safety']}")
