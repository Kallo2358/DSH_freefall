"""Test the detached widget only. No Freefall executor or desktop input."""
import sys,io,json,contextlib
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt,QTimer
from PySide6.QtTest import QTest
import companion as c
sys.argv.append('--preview')
c.app=QApplication([])
c.timer=QTimer()
c.pill=c.Pill()
c.drop=c.Drop()
for key in ['cancel','allow','timeout','stop']:
    out=io.StringIO()
    with contextlib.redirect_stdout(out):
        c.messages.put(dict(state='Working' if key=='stop' else 'Confirm',id=key,label='记事本 · 输入“你好世界”'))
        c.tick()
        c.app.processEvents()
        c.pill.grab()
        if key=='timeout':
            c.start-=31
            c.tick()
        else:
            point=c.pill.buttons[key].center().toPoint()
            QTest.mouseClick(c.pill,Qt.LeftButton,Qt.NoModifier,point)
    assert json.loads(out.getvalue())['key']==('cancel' if key=='timeout' else key)
    assert c.pill.isHidden()
    print(key,'OK')
