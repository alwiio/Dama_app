from flask import current_app
from pymongo import MongoClient

COLLECTIONS = ('source_metadata', 'metrics_results', 'backup_metadata')


def mongo():
    return current_app.extensions['mongo_db']


def init_mongo(app):
    if app.config.get('MONGO_TEST_DB') is not None:
        if not app.testing:
            raise RuntimeError('Подмена MongoDB разрешена только в тестах.')
        app.extensions['mongo_db'] = app.config['MONGO_TEST_DB']
    else:
        client = MongoClient(app.config['MONGO_URI'], serverSelectionTimeoutMS=1500, timeoutMS=5000)
        app.extensions['mongo_client'] = client
        app.extensions['mongo_db'] = client[app.config['MONGO_DB']]
