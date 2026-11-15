import pytest
from app.services.catalog import snapshot
from app.services.maturity import calculate_maturity

def test_all_zero_and_five(app):
    with app.app_context():
        snap=snapshot()
        for value in (0,5):
            result=calculate_maturity(snap,{c['id']:value for a in snap for c in a['criteria']})
            assert result['M']==value

def test_weighted_area_means(app):
    with app.app_context():
        snap=snapshot();snap[0]['weight']=2
        scores={c['id']:i for i,a in enumerate(snap) for c in a['criteria']}
        assert calculate_maturity(snap,scores)['M']==pytest.approx(10/6)

@pytest.mark.parametrize('invalid',[None,-1,6,1.5,True])
def test_invalid_scores(app,invalid):
    with app.app_context():
        snap=snapshot();scores={c['id']:3 for a in snap for c in a['criteria']};scores[1]=invalid
        with pytest.raises(ValueError):calculate_maturity(snap,scores)

def test_missing_not_zero(app):
    with app.app_context():
        snap=snapshot()
        with pytest.raises(ValueError):calculate_maturity(snap,{c['id']:0 for a in snap for c in a['criteria'] if c['id']!=1})
