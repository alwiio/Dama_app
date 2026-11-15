import json
from pathlib import Path
import pytest
from app.extensions import db
from app.models import Organization
from app.services.storage import mongo
from app.services.backups import create_backup,load_chain,verify_backup,restore_backup,backup_path,current_state
from app.services.inventory import seed_files,inventory,managed_root
from app.services.retention import candidates,execute


def test_full_incremental_restore_sql_and_mongo(app):
    with app.app_context():
        full=create_backup('full')
        org=db.session.get(Organization,1);org.name='Изменено'
        db.session.add(Organization(id=2,name='Новая'));db.session.commit()
        marker=mongo().backup_metadata.insert_one({'label':'new'}).inserted_id
        inc=create_backup('incremental',full['id'])
        payload,state=load_chain(inc['id'])
        assert payload['kind']=='incremental'
        assert 'users' in payload['data']['sqlite']
        assert payload['data']['sqlite']['users']['upsert']=={}
        assert state['sqlite']['organizations']['1']['name']=='Изменено'
        db.session.delete(db.session.get(Organization,2));db.session.commit()
        mongo().backup_metadata.delete_one({'_id':marker})
        inc2=create_backup('incremental',inc['id'])
        payload2,state2=verify_backup(inc2['id'])
        assert payload2['data']['sqlite']['organizations']['delete']==['2']
        assert str(marker) in payload2['data']['mongo']['backup_metadata']['delete']
        restore_backup(inc['id'])
        assert db.session.get(Organization,2).name=='Новая'
        assert mongo().backup_metadata.find_one({'_id':marker})['label']=='new'
        restore_backup(full['id'])
        assert db.session.get(Organization,1).name=='Тестовая организация'
        assert db.session.get(Organization,2) is None


def test_corrupt_backup_does_not_touch_live_data(app):
    with app.app_context():
        full=create_backup('full');path=backup_path(full['id'])
        doc=json.loads(path.read_text());doc['payload']='bad';path.write_text(json.dumps(doc))
        with pytest.raises(ValueError):restore_backup(full['id'])
        assert db.session.get(Organization,1).name=='Тестовая организация'


def test_inventory_and_retention_guard(app,client,login):
    login()
    with app.app_context():
        seed_files();rows,extra=inventory()
        assert len(rows)==4
        assert len({r['checksum'] for r in rows})==3
        assert extra['compression_ratio']<1
        mongo().source_metadata.insert_one({'kind':'filesystem','ready':True,'uploaded_at':'2026-11-15','records':rows})
        items=candidates();assert len(items)==1
        item=items[0]
        execute(item['actual_path'],'archive',item['checksum'])
        assert candidates()[0]['archived']
        item=candidates()[0]
        path=managed_root()/item['actual_path'];path.write_text('changed')
        with pytest.raises(ValueError):execute(item['actual_path'],'delete',item['checksum'])
        assert path.exists()
        with pytest.raises(ValueError):execute('../../outside','delete',item['checksum'])


def test_retention_confirmation_and_roles(client,login,app):
    login(2)
    assert client.post('/admin/retention',data={'action':'seed'}).status_code==403
    login()
    assert client.post('/admin/retention',data={'action':'delete','confirm':'no'}).status_code==400
    assert client.post('/admin/backups',data={'action':'restore','confirm':'no'}).status_code==400


def test_symlink_blocked(app,tmp_path):
    from app.services.inventory import safe_file
    with app.app_context():
        outside=tmp_path/'outside.txt';outside.write_text('secret')
        (managed_root()/'link').symlink_to(outside)
        with pytest.raises(ValueError):safe_file('link')
        with pytest.raises(ValueError):inventory()


def test_automatic_archive_after_inventory(app,client,login):
    login()
    assert client.post('/admin/retention',data={'action':'seed'}).status_code==302
    assert client.post('/admin/retention',data={'action':'auto_setting','enabled':'on'}).status_code==302
    response=client.post('/ecology/',data={'organization_id':1,'kind':'filesystem','control_mb':1})
    assert response.status_code==302
    with app.app_context():
        assert (managed_root()/'_archive/test/old_report.txt').is_file()
        assert not (managed_root()/'test/old_report.txt').exists()


def test_scan_does_not_change_access_time(app):
    with app.app_context():
        seed_files();first,_=inventory();second,_=inventory()
        assert [(r['dataset_name'],r['last_accessed']) for r in first]==[(r['dataset_name'],r['last_accessed']) for r in second]


def test_web_restore_logs_out_and_recovers_data(app,client,login):
    from app.services.backups import list_backups
    login()
    assert client.post('/admin/backups',data={'action':'create','kind':'full'}).status_code==302
    with app.app_context():bid=list_backups()[0]['id']
    assert client.post('/organizations',data={'id':1,'name':'После копии','industry':'Тест','active':'on'}).status_code==302
    assert client.post('/admin/backups',data={'action':'verify','id':bid}).status_code==302
    response=client.post('/admin/backups',data={'action':'restore','id':bid,'confirm':'ВОССТАНОВИТЬ'})
    assert response.status_code==302 and response.headers['Location']=='/login'
    assert client.get('/dashboard').status_code==302
    with app.app_context():assert db.session.get(Organization,1).name=='Тестовая организация'
