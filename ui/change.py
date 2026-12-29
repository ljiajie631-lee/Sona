from pathlib import Path
import re
a=Path("app.py").read_text("utf8")
i=Path("island.py").read_text("utf8")
def palette(t):
    for old,new in zip("e8ca8b f4d9a6 fffaf0 f7f1e6 aeb8cb 10203b 0b172e 0a1529 081224 7da8d6 0d1b34 6d7b92 0e1d38 5d88bd c9b38c 1f3152".split(),"badbff d8ebff f8faff f1f4f9 b3bdca 152335 374150 252d39 181e28 badbff 222a35 8994a3 425064 84a9cf 92b5d9 414b59".split()):
        t=t.replace('#'+old,'#'+new)
    return t.replace('244,217,166','255,255,255').replace('232,202,139','196,220,248')
a=palette(a).replace('GOLD = "#badbff"\nMINT = GOLD','ACCENT = "#badbff"').replace('MINT','ACCENT').replace('232, 202, 139, 36','168, 206, 251, 26').replace('62, 108, 168, 22','120, 161, 204, 12')
a=a.replace('self.setWindowTitle','self.setObjectName("desk")\n        self.setWindowTitle').replace('menu = QMenu(self)','menu = QMenu(self)\n        menu.setStyleSheet(island_api["MENU_STYLE"])')
a=a.replace('QWidget{background:#08142a;', '''#desk{background:qradialgradient(cx:0.58,cy:0.22,radius:0.88,fx:0.58,fy:0.22,stop:0 #303c4d,stop:0.58 #202833,stop:1 #141922);}
QWidget{background:transparent;''').replace('QLabel{background:transparent;}','QDialog,QMessageBox,QToolTip{background:#242c37;color:#f1f4f9;}')
def glass(top,bottom):
    return f'qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 rgba(255,255,255,{top}),stop:1 rgba(255,255,255,{bottom}))'
a=a.replace('#0b1830',glass(16,5)).replace('#1a2c4a','rgba(255,255,255,22)').replace('#101e36',glass(24,11)).replace('#223554','rgba(255,255,255,34)').replace('#233758','rgba(255,255,255,30)').replace('#182742',glass(49,23)).replace('#12223d','rgba(255,255,255,23)').replace('#16294a','rgba(255,255,255,37)').replace('#4c4b47','rgba(255,255,255,55)').replace('#23283a','#384758').replace('#0d192e','#252c36').replace('#1a2a45','#363f4c').replace('#4b473d','#394451').replace('#9b978c','#aeb8c3').replace('#192c4d','#424c59').replace('#354b70','#718297').replace('#253a5e','#536172').replace('#26334a','#394758').replace('#go{background:#badbff','#go{background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #d9ecff,stop:1 #aaccee)').replace('border-radius:10px','border-radius:14px').replace('border-radius:16px','border-top-color:rgba(255,255,255,69);border-radius:21px')
a=a.replace('QComboBox::drop-down','QPushButton:pressed{background:rgba(255,255,255,12);}\nQComboBox::drop-down')
a=a.replace('self.resize(1030', '''# Match native Windows chrome to the dark glass surface.
        try:
            dark = ctypes.c_int(1)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(int(self.winId())), 20, ctypes.byref(dark), 4
            )
        except OSError:
            pass
        self.resize(1030''')
i=palette(i).replace('Moonlit midnight navy & champagne gold palette (见字如愈 inspired)','Smoked glass with a cool upper edge').replace('244, 217, 166','255, 255, 255').replace('232, 202, 139','186, 219, 255').replace('24, 42, 72, 235','255, 255, 255, 22').replace('setAlpha(244)','setAlpha(216)').replace('setAlpha(246)','setAlpha(239)').replace('grad.setColorAt(1.0, bg_bot)','grad.setColorAt(0.46, QColor(37, 45, 56, 228))\n        grad.setColorAt(1.0, bg_bot)').replace('gold_soft','secondary').replace('gold','accent').replace('moonlit accent','').replace('accent if i < 4 else mist','accent').replace('        mist = QColor("#badbff")\n','').replace('(6, 12, 18, 10, 15, 7)','(7, 14, 21, 11, 16, 7)')
Path("app.py").write_text(a,"utf8")
Path("island.py").write_text(i,"utf8")
