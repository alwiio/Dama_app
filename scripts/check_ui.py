"""Optional local browser QA. Install playwright, use locally installed Chrome.
Credentials come from environment, never from a tracked file.
"""
import os
from pathlib import Path
from playwright.sync_api import sync_playwright

base=os.environ.get('APP_URL','http://127.0.0.1:5055')
out=Path('output');out.mkdir(exist_ok=True)
with sync_playwright() as p:
    browser=p.chromium.launch(channel='chrome',headless=True)
    page=browser.new_page(viewport={'width':1440,'height':1000},device_scale_factor=1)
    errors=[]
    page.on('pageerror',lambda exc:errors.append(str(exc)))
    page.goto(base+'/login');page.screenshot(path=str(out/'login.png'),full_page=True)
    page.get_by_label('Электронная почта',exact=True).fill(os.environ['DEMO_LOGIN_EMAIL'])
    page.get_by_label('Пароль',exact=True).fill(os.environ['DEMO_LOGIN_PASSWORD'])
    page.get_by_role('button',name='Войти →',exact=True).click()
    page.wait_for_url('**/dashboard');page.wait_for_timeout(1000)
    assert page.locator('canvas').count()==5
    assert page.evaluate("Object.values(Chart.instances).length") == 5
    page.screenshot(path=str(out/'dashboard.png'),full_page=True)
    for path in ['/organizations','/assessments/','/ecology/','/reports','/admin/users','/admin/catalog','/admin/retention','/admin/backups','/admin/audit','/about']:
        response=page.goto(base+path)
        assert response.status==200,(path,response.status)
        assert page.locator('h1').count()==1,path
    page.goto(base+'/assessments/1');page.screenshot(path=str(out/'assessment.png'),full_page=True)
    page.goto(base+'/ecology/');page.get_by_role('link',name='Отчёт →').first.click()
    page.screenshot(path=str(out/'ecology.png'),full_page=True)
    page.set_viewport_size({'width':390,'height':844});page.goto(base+'/dashboard');page.wait_for_timeout(500)
    page.screenshot(path=str(out/'mobile.png'),full_page=True)
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), 'Horizontal page overflow'
    assert not errors,errors
    print('Browser QA: login, 13 pages, 5 Chart.js charts, mobile layout; no JS errors.')
    browser.close()
