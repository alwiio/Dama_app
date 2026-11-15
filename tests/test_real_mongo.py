import os
import uuid
from pathlib import Path
import pytest
from pymongo import MongoClient
from app.services.storage import mongo
from app.services.backups import create_backup,restore_backup
from app.extensions import db
from app.models import Organization

@pytest.mark.integration
@pytest.mark.skipif(os.getenv('RUN_MONGO_TESTS')!='1',reason='Запустите MongoDB и задайте RUN_MONGO_TESTS=1')
def test_real_import_backup_restore(app,client,login):
    import io
    name='dama_test_'+uuid.uuid4().hex
    real=MongoClient(os.getenv('MONGO_URI','mongodb://127.0.0.1:27017/'),serverSelectionTimeoutMS=3000)
    real.admin.command('ping')
    app.extensions['mongo_db']=real[name]
    try:
        login()
        response=client.post('/ecology/',data={'organization_id':1,'control_mb':20000,
            'file':(io.BytesIO(Path('demo/catalog_low.csv').read_bytes()),'catalog.csv')})
        assert response.status_code==302
        with app.app_context():
            assert mongo().metrics_results.count_documents({'ready':True})==1
            full=create_backup('full')
            org=db.session.get(Organization,1);org.industry='Обновлено';db.session.commit()
            mongo().source_metadata.update_one({}, {'$set':{'name':'Изменённый источник'}})
            inc=create_backup('incremental',full['id'])
            mongo().metrics_results.delete_many({})
            restore_backup(inc['id'])
            assert mongo().metrics_results.count_documents({})==1
            assert mongo().source_metadata.find_one()['name']=='Изменённый источник'
            assert db.session.get(Organization,1).industry=='Обновлено'
    finally:
        real.drop_database(name);real.close()
