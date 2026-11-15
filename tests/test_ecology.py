from datetime import date,timedelta
import pytest
from app.services.ecology import calculate_ecology,parse_csv,validate_rows
TODAY=date(2026,11,15)

def row(**kwargs):
    return {'dataset_name':'a','size_mb':100,'last_accessed':TODAY.isoformat(),'missing_fields_count':1,'total_fields':10,'checksum':'a'*32,**kwargs}

def test_known_example_and_no_double_count():
    rows=[row(),row(dataset_name='copy',last_accessed='2020-01-01')]
    m=calculate_ecology(rows,400,price=2,energy=.5,period='месяц',today=TODAY)
    assert m['components']=={'V':.5,'D':.5,'S':.5,'Q':.1}
    assert m['I']==pytest.approx(.6)
    assert m['duplicate_mb']==100 and m['reclaimable_mb']==100
    assert m['cost']==pytest.approx(200/1024*2)
    assert m['saved_energy']==pytest.approx(100/1024*.5)

def test_volume_clamped():
    assert calculate_ecology([row()],50,today=TODAY)['components']['V']==1

def test_365_boundary():
    rows=[row(last_accessed=(TODAY-timedelta(days=365)).isoformat())]
    assert calculate_ecology(rows,200,today=TODAY)['components']['S']==0

def test_missing_data_and_zero_volume():
    assert calculate_ecology([row()],today=TODAY)['I'] is None
    assert calculate_ecology([row(checksum='')],200,today=TODAY)['components']['D'] is None
    m=calculate_ecology([row(size_mb=0,total_fields=0,missing_fields_count=0)],200,today=TODAY)
    assert m['I'] is None and m['components']['S'] is None and m['components']['Q'] is None

@pytest.mark.parametrize('changes',[{'size_mb':-1},{'size_mb':'NaN'},{'size_mb':'inf'},{'last_accessed':'2099-01-01'},
    {'last_accessed':'no'},{'missing_fields_count':11},{'missing_fields_count':.5},{'checksum':'fake'},
    {'created_at':'2026-11-16'},{'total_fields':-1}])
def test_invalid_rows(changes):
    with pytest.raises(ValueError):validate_rows([row(**changes)],TODAY)

@pytest.mark.parametrize('kwargs',[{'weights':[.2]*4},{'control_mb':0},{'control_mb':float('nan')},{'price':-1},{'energy':2}])
def test_invalid_parameters(kwargs):
    with pytest.raises(ValueError):calculate_ecology([row()],today=TODAY,**kwargs)

def test_contradictory_hash():
    with pytest.raises(ValueError):validate_rows([row(),row(size_mb=50)],TODAY)

def test_csv_bom_and_missing_columns():
    data='\ufeffdataset_name,size_mb,last_accessed,missing_fields_count,total_fields\na,100,2026-01-01,0,10\n'.encode()
    assert parse_csv(data,TODAY)[0]['size_mb']==100
    for invalid in [b'name,size\na,2',b'\xff',b'dataset_name,size_mb,last_accessed,missing_fields_count,total_fields\na,1,no,0,5']:
        with pytest.raises(ValueError):parse_csv(invalid,TODAY)


def test_additional_metrics_without_changing_index():
    rows=[row(copy_kind='backup',verified='false',quality_status='anomaly',category='test',last_accessed='2020-01-01')]
    m=calculate_ecology(rows,200,today=TODAY,retention_rules={'test':{'archive_days':365,'delete_days':730}})
    assert m['backup_copy_ratio']==1 and m['unverified_ratio']==1 and m['anomaly_ratio']==1 and m['expired_ratio']==1
    assert m['I']==pytest.approx((.5+1+0+.9)/4)
