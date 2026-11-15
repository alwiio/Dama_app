import click
from flask import current_app
from flask.cli import with_appcontext
from werkzeug.security import generate_password_hash
from .extensions import db
from .models import User, Organization, Assessment, Score, now
from .services.catalog import seed_catalog, snapshot
from .services.maturity import calculate_maturity


def register_cli(app):
    @app.cli.command('init-db')
    def init_db():
        db.create_all(); seed_catalog()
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
        db.session.add(User(email=email,full_name=name,role='admin',password_hash=hash_password(password)))
        db.session.commit(); click.echo('Администратор создан.')

    @app.cli.command('seed-demo')
    def seed_demo():
        user=User.query.filter_by(role='admin',active=True).first()
        if not user: raise click.ClickException('Сначала создайте администратора.')
        if Organization.query.filter_by(name='Северный контур (демо)').first():
            click.echo('Демонстрационные организации уже существуют.'); return
        from datetime import timedelta
        from flask_login import login_user
        from .ecology import store_result
        from .services.ecology import parse_csv
        from .services.inventory import seed_files
        from pathlib import Path
        from .services.storage import mongo
        mongo().command('ping')
        for name,base in [('Северный контур (демо)',1),('Вектор данных (демо)',3)]:
            org=Organization(name=name,industry='Учебная организация')
            db.session.add(org); db.session.flush()
            for age,bonus in [(45,0),(0,1)]:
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
                store_result(org.id,parse_csv(data),'csv',filename,{'control_mb':20000,'price':2,'energy':.01,'period':'месяц'},assessment_id=a.id)
        seed_files()
        click.echo('Созданы две организации, четыре завершённые оценки, два расчёта MongoDB и тестовые файлы.')
