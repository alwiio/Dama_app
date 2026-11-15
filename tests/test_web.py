import io
import re
from pathlib import Path
from app.extensions import db
from app.models import Assessment,Area,Score,User
from app.services.storage import mongo


def test_auth_roles_csrf(app,client,login):
    assert client.get('/dashboard').status_code==302
    assert client.get('/about').status_code==302
    assert login(2).status_code==302
    for path in ['/admin/users','/admin/catalog','/admin/audit','/admin/backups','/admin/retention']:
        assert client.get(path).status_code==403
    assert client.post('/organizations',data={'name':'No'}).status_code==403
    assert client.post('/about',data={}).status_code==403
    app.config['WTF_CSRF_ENABLED']=True
    assert client.post('/logout').status_code==400
    page=client.get('/assessments/').data.decode()
    token=re.search(r'name="csrf_token" value="([^"]+)"',page).group(1)
    assert client.post('/logout',data={'csrf_token':token}).status_code==302


def test_assessment_lifecycle(app,client,login):
    login(2)
    response=client.post('/assessments/',data={'organization_id':1})
    assert response.status_code==302
    url=response.headers['Location']
    assert client.post(url,data={'score_1':'0','comment_1':'<script>bad</script>','action':'draft'}).status_code==302
    assert client.post(url,data={'score_1':'0','action':'complete'}).status_code==400
    with app.app_context():
        assert Assessment.query.first().status=='draft'
        assert Score.query.first().score==0
    assert b'&lt;script&gt;' in client.get(url).data
    login(3)
    assert client.post(url,data={'action':'draft'}).status_code==403
    login(2)
    with app.app_context():
        area=db.session.get(Area,1);area.weight=10;db.session.commit()
    values={f'score_{i}':str(i%6) for i in range(1,21)}
    assert client.post(url,data={**values,'action':'complete'}).status_code==302
    assert client.get(url).status_code==200
    with app.app_context():
        a=Assessment.query.first();assert a.snapshot[0]['weight']==1 and a.status=='completed';assert len(a.scores)==20
    assert client.post(url,data={'action':'draft'}).status_code==403
    assert client.post(url+'/delete',data={'confirm':'УДАЛИТЬ'}).status_code==403
    login(1)
    assert client.post(url,data={'action':'draft'}).status_code==403


def test_csv_upload_and_pages(app,client,login):
    login()
    data=Path('demo/catalog_low.csv').read_bytes()
    response=client.post('/ecology/',data={'organization_id':1,'control_mb':20000,'file':(io.BytesIO(data),'demo.csv')})
    assert response.status_code==302
    assert client.get(response.headers['Location']).status_code==200
    with app.app_context():
        assert mongo().source_metadata.count_documents({'ready':True})==1
        assert mongo().metrics_results.find_one()['metrics']['I'] is not None
    assert client.get(response.headers['Location']+'/export.csv').status_code==200
    for path in ['/dashboard','/organizations','/assessments/','/ecology/','/reports','/about','/admin/users','/admin/catalog','/admin/audit','/admin/backups','/admin/retention']:
        assert client.get(path).status_code==200,path
    assert client.post('/ecology/',data={'organization_id':1,'file':(io.BytesIO(b'bad'),'bad.csv')}).status_code==400
    assert client.get('/ecology/not-an-id').status_code==404


def test_deleted_draft_and_admin_user_changes(app,client,login):
    login()
    url=client.post('/assessments/',data={'organization_id':1}).headers['Location']
    assert client.post(url+'/delete',data={'confirm':'wrong'}).status_code==400
    assert client.post(url+'/delete',data={'confirm':'УДАЛИТЬ'}).status_code==302
    assert client.get(url).status_code==404
    assert client.post('/admin/users',data={'id':1,'email':'u1@example.test','full_name':'Admin','role':'steward','active':'on'}).status_code==400
    assert client.post('/admin/users',data={'id':2,'email':'u2@example.test','full_name':'Analyst','role':'steward'}).status_code==302
    client.post('/logout')
    assert login(2).status_code==401


def test_mongo_outage(app,client,login,monkeypatch):
    from pymongo.errors import ServerSelectionTimeoutError
    login()
    def unavailable(*args,**kwargs):raise ServerSelectionTimeoutError('offline')
    with app.app_context():monkeypatch.setattr(mongo().metrics_results,'find',unavailable)
    assert client.get('/dashboard').status_code==200
    assert 'MongoDB недоступна' in client.get('/ecology/').data.decode()
    assert client.get('/ecology/').status_code==503


def test_catalog_filter_empty_min_and_csv_injection(app,client,login):
    login()
    data=Path('demo/catalog_low.csv').read_bytes()
    response=client.post('/ecology/',data={'organization_id':1,'file':(io.BytesIO(data),'catalog.csv')})
    assert client.get(response.headers['Location']+'?q=clients&min_mb=&before=&sort=size').status_code==200
    with app.test_request_context():
        from app.main import csv_response
        assert "'=HYPERLINK" in csv_response([['=HYPERLINK("evil")']],'test.csv').get_data(as_text=True)
