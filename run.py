"""Локальный сервер. Запуск: python run.py (после настройки по README)."""
from app import create_app

if __name__ == '__main__':
    create_app().run(host='127.0.0.1',port=5055,debug=False,threaded=True,use_reloader=False)
