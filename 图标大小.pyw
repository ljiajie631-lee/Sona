from pathlib import Path
import tkinter as tk
from tkinter import messagebox
import sys
WS=Path(__file__).resolve().parent
sys.path.insert(0,str(WS/'tools'))
from rebrand_kernel import main, restart, icon_size, CUR_ASSETS, SIZE_FILE
NATIVE_BUILT=WS/'sayhand_core'/'target'/'release'/'sayhand.exe'
root=tk.Tk()
root.title("Sona")
root.resizable(False,False)
root.configure(bg="white")
root.iconbitmap(str(CUR_ASSETS/'icon.ico'))
pic=tk.PhotoImage(file=str(CUR_ASSETS/'ball.png'))
preview=tk.Canvas(root,width=350,height=104,highlightthickness=0,bg="white")
preview.pack()
size=tk.IntVar(value=icon_size())
def draw(*args):
    n=size.get()
    preview.img=pic.zoom(round(n/10)).subsample(36)
    preview.delete("all")
    preview.create_image(175,52,image=preview.img)
    value.config(text=f"桌面图标大小   {n}%")
value=tk.Label(root,bg="white",font=("Microsoft YaHei UI",12))
value.pack()
tk.Scale(root,from_=60,to=120,orient="horizontal",length=260,variable=size,showvalue=False,bg="white",highlightthickness=0,command=draw).pack(pady=10)
def apply():
    button.config(state="disabled",text="正在应用…")
    root.update_idletasks()
    try:
        if NATIVE_BUILT.is_file():
            SIZE_FILE.write_text(str(size.get()), encoding="ascii")
            restart()
        else:
            main(size.get())
    except Exception as e:
        messagebox.showerror("Sona",str(e))
        button.config(state="normal",text="应用并重启 Sona")
    else:
        root.destroy()
button=tk.Button(root,text="应用并重启 Sona",command=apply,bg="#ffdbbf",relief="flat",padx=24,pady=8)
button.pack(pady=16)
draw()
root.mainloop()
