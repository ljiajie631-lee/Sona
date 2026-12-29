import sys,runpy,os
from pathlib import Path
from unittest.mock import MagicMock
base=Path.cwd()
real=runpy.run_path
runpy.run_path=lambda path: real(str(Path(sys.argv[1])/Path(path).name)) if Path(path).name!='island.py' else real(path)
a=real('app.py')
app=a['QApplication']([])
app.setStyle('Fusion')
app.setStyleSheet(a['STYLE'])
D=a['Desk']
D.connect=lambda self:None
a['threading'].Thread.start=lambda self:None
a['island_api']['Hotkey']=lambda d:MagicMock(status='Ctrl+Alt+Space')
a['Pill'].show=lambda self:None
a['QSystemTrayIcon'].show=lambda self:None
w=D()
w.setAttribute(a['Qt'].WA_DontShowOnScreen)
w.show()
for k in range(4):
    w.page(k)
    app.processEvents()
    w.grab().scaledToWidth(780,a['Qt'].SmoothTransformation).save(str(base/f'{k}.png'))
w.island.grab().save(str(base/'pill.png'))
os._exit(0)

