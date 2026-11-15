import math


def calculate_maturity(snapshot, scores):
    if len(snapshot)!=5 or any(len(a['criteria'])!=4 for a in snapshot):
        raise ValueError('Методика требует ровно 5 областей и 20 критериев.')
    expected={c['id'] for a in snapshot for c in a['criteria']}
    if len(expected)!=20 or set(scores)!=expected:
        raise ValueError('Для завершения заполните все 20 критериев. Ноль — допустимая оценка.')
    if any(type(v) is not int or not 0<=v<=5 for v in scores.values()):
        raise ValueError('Баллы должны быть целыми числами от 0 до 5.')
    areas=[]
    for a in snapshot:
        if not math.isfinite(a['weight']) or a['weight']<=0:
            raise ValueError('Веса областей должны быть положительными конечными числами.')
        value=sum(scores[c['id']] for c in a['criteria'])/4
        areas.append({'code':a['code'],'name':a['name'],'value':value,'weight':a['weight']})
    value=sum(a['value']*a['weight'] for a in areas)/sum(a['weight'] for a in areas)
    return {'M':value,'areas':areas,'recommendations':[f"{a['name']}: формализуйте процессы, назначьте ответственных и регулярные проверки." for a in areas if a['value']<3]}
