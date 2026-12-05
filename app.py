import ctypes
import os
import queue
import sys
import threading
import tkinter as tk
from tkinter import filedialog, ttk
from pathlib import Path
import pythoncom
from tkinterdnd2 import DND_FILES, TkinterDnD
from routing import LABELS
from clients import Client, NAMES, FL, DISK_NOTICE, initial_client, choose
from shortcuts import resolve

BG="#f3f6f8"
INK="#183137"
MUTED="#52676d"
FONT="Microsoft YaHei UI"
COLORS={"direct":("#e3f4ee","#18694e"),"proxy":("#e3effc","#1c588f"),"tun":("#eee9fa","#60438c")}

class Window:
    def __init__(self, root, client=None):
        self.root=root
        self.client=client or Client(initial_client())
        self.queue=queue.Queue()
        self.busy=False
        self.rows=[]
        self.pending=list(sys.argv[1:])
        self.root.title("应用分流台 · "+self.client.name)
        self.root.configure(bg=BG)
        self.root.geometry("900x660")
        self.root.minsize(760,610)
        self.root.protocol("WM_DELETE_WINDOW",self.close)
        icon=Path(getattr(sys,"_MEIPASS",Path(__file__).parent))/"app.ico"
        if icon.exists(): self.root.iconbitmap(str(icon))
        self.root.option_add("*Font",(FONT,10))
        style=ttk.Style()
        style.theme_use("clam")
        style.configure("Treeview",font=(FONT,10),rowheight=34,background="white",fieldbackground="white",borderwidth=0)
        style.configure("Treeview.Heading",font=(FONT,9,"bold"),background="#e9eff1",foreground=MUTED,relief="flat")
        style.map("Treeview",background=[("selected","#cce6e2")],foreground=[("selected",INK)])
        header=tk.Frame(root,bg="#15383c",padx=26,pady=18)
        header.pack(fill="x")
        tk.Label(header,text="应用分流台",font=(FONT,22,"bold"),fg="white",bg="#15383c").pack(side="left")
        self.client_picker=ttk.Combobox(header,state="readonly",values=NAMES,width=17)
        self.client_picker.set(self.client.name)
        self.client_picker.pack(side="left",padx=(16,4))
        self.client_picker.bind("<<ComboboxSelected>>",self.switch)
        self.folder_button=self.button(header,"目录…",self.folder)
        self.folder_button.pack(side="left")
        self.connection=tk.StringVar(value="正在连接客户端…")
        tk.Label(header,textvariable=self.connection,fg="#d1e9e4",bg="#15383c",font=(FONT,10)).pack(side="right")
        body=tk.Frame(root,bg=BG,padx=24,pady=17)
        body.pack(fill="both",expand=True)
        line=tk.Frame(body,bg=BG)
        line.pack(fill="x")
        self.prompt=self.label(line,"拖入应用，选择出口",15,True)
        self.prompt.pack(side="left")
        self.group=ttk.Combobox(line,state="readonly",width=22)
        self.group.pack(side="right")
        self.label(line,"代理策略组  ").pack(side="right")
        self.hint=self.label(body,"将一个或多个 .lnk 快捷方式或 .exe 拖到下方，也可以点击色块选择文件。",10)
        self.hint.pack(anchor="w",pady=(3,10))
        if self.pending:
            self.prompt.config(text=f"为 {len(self.pending)} 个应用选择出口")
            self.hint.config(text="已接收 "+ "、".join(Path(p).name for p in self.pending)[:65]+"。点击下方色块立即应用。")
        zones=tk.Frame(body,bg=BG)
        zones.pack(fill="x")
        descriptions={"direct":"使用本机网络出口","proxy":"客户端接管的连接走代理","tun":"仅虚拟网卡流量走代理"}
        symbols={"direct":"→","proxy":"⇄","tun":"⇢"}
        for i,mode in enumerate(LABELS):
            zones.columnconfigure(i,weight=1,uniform="zone")
            bg,fg=COLORS[mode]
            frame=tk.Frame(zones,bg=bg,highlightthickness=1,highlightbackground=bg,padx=14,pady=10,cursor="hand2")
            frame.grid(row=0,column=i,sticky="nsew",padx=(0 if i==0 else 5,0 if i==2 else 5))
            symbol=tk.Label(frame,text=symbols[mode],font=("Segoe UI Symbol",18),fg=fg,bg=bg)
            symbol.pack(anchor="w")
            title=tk.Label(frame,text=LABELS[mode],font=(FONT,15,"bold"),fg=INK,bg=bg)
            title.pack(anchor="w")
            caption=tk.Label(frame,text=descriptions[mode],font=(FONT,9),fg=fg,bg=bg)
            caption.pack(anchor="w",pady=(3,1))
            for widget in (frame,symbol,title,caption):
                widget.drop_target_register(DND_FILES)
                widget.dnd_bind("<<Drop>>",lambda e,m=mode:self.drop(e,m))
                widget.dnd_bind("<<DropEnter>>",lambda e,f=frame,c=fg:self.outline(f,c))
                widget.dnd_bind("<<DropLeave>>",lambda e,f=frame,c=bg:self.outline(f,c))
                widget.bind("<Button-1>",lambda e,m=mode:self.pick(m))
        bar=tk.Frame(body,bg=BG)
        bar.pack(fill="x",pady=(18,7))
        self.label(bar,"自定义规则",13,True).pack(side="left")
        self.count=self.label(bar,"")
        self.count.pack(side="left",padx=8)
        self.button(bar,"刷新",self.refresh).pack(side="right")
        self.button(bar,"重新应用",self.reapply).pack(side="right",padx=6)
        table=tk.Frame(body,bg="white",highlightbackground="#d3dfe1",highlightthickness=1)
        table.pack(fill="both",expand=True)
        self.tree=ttk.Treeview(table,columns=("name","mode","group"),show="headings",selectmode="extended",height=4)
        for key,title,width in [("name","应用",280),("mode","出口",135),("group","策略组",200)]:
            self.tree.heading(key,text=title,anchor="w")
            self.tree.column(key,width=width,minwidth=90,anchor="w")
        scroll=ttk.Scrollbar(table,command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right",fill="y")
        self.tree.pack(fill="both",expand=True)
        self.tree.bind("<<TreeviewSelect>>",self.selection)
        self.tree.bind("<Delete>",lambda e:self.remove())
        self.empty=tk.Label(table,text="尚未添加自定义规则\n拖入后会显示在这里",bg="white",fg=MUTED,font=(FONT,10),justify="center")
        self.detail=self.label(body,"",9)
        self.detail.pack(fill="x",anchor="w",pady=(5,3))
        actions=tk.Frame(body,bg=BG)
        actions.pack(fill="x")
        self.selection_buttons=[]
        for mode in LABELS:
            b=self.button(actions,LABELS[mode],lambda m=mode:self.edit(m))
            b.pack(side="left",padx=(0,6))
            self.selection_buttons.append(b)
        b=self.button(actions,"恢复原规则",self.remove)
        b.pack(side="right")
        self.selection_buttons.append(b)
        self.feedback=tk.StringVar(value="正在读取配置…")
        tk.Label(root,textvariable=self.feedback,bg="#e3ebed",fg=INK,padx=24,pady=8,anchor="w",
                 justify="left",wraplength=835,font=(FONT,9)).pack(side="bottom",fill="x")
        self.selection()
        self.root.after(50,self.drain)
        self.refresh()

    def label(self,p,t,size=10,bold=False):
        return tk.Label(p,text=t,bg=BG,fg=INK if bold else MUTED,anchor="w",
                        font=(FONT,size,"bold" if bold else "normal"))
    def button(self,p,t,fn):
        return tk.Button(p,text=t,command=fn,bg="white",fg=INK,activebackground="#cce6e2",
                         relief="flat",bd=0,padx=11,pady=4,cursor="hand2",font=(FONT,9))
    def close(self):
        if self.busy: self.feedback.set("正在与内核通信，请稍候再关闭。")
        else: self.root.destroy()
    def switch(self,*_):
        name=self.client_picker.get()
        choose(name)
        self.client=Client(name)
        self.root.title("应用分流台 · "+name)
        self.connection.set("正在读取…")
        self.group.set("")
        self.display([])
        self.refresh()
    def folder(self):
        path=filedialog.askdirectory(title="选择 "+self.client.name+" 的数据目录")
        if path:
            choose(self.client.name,path)
            self.switch()
    def work(self,job,done,msg):
        if self.busy: return
        self.busy=True
        self.client_picker.configure(state="disabled")
        self.folder_button.configure(state="disabled")
        self.feedback.set(msg)
        def background():
            pythoncom.CoInitialize()
            try: self.queue.put((done,job(),None))
            except Exception as ex: self.queue.put((done,None,str(ex)))
            finally: pythoncom.CoUninitialize()
        threading.Thread(target=background,daemon=True).start()
    def drain(self):
        try:
            done,result,error=self.queue.get_nowait()
            self.busy=False
            self.client_picker.configure(state="readonly")
            self.folder_button.configure(state="normal")
            if error: self.feedback.set(error)
            else: done(result)
        except queue.Empty: pass
        self.root.after(60,self.drain)
    def refresh(self):
        def read():
            try:
                return self.client.read()
            except Exception as ex: return [],{},[],False,False,str(ex)
        def finish(result):
            rows,cfg,groups,system,registered,error=result
            self.display(rows)
            self.group["values"]=groups
            if self.group.get() not in groups:
                self.group.set(next((g for g in groups if any(word in g.lower() for word in ("手动切换","节点选择","proxy","代理"))),groups[0] if groups else ""))
            tun=(cfg.get("tun") or {}).get("enable",False)
            self.connection.set("未连接" if error else "配置文件模式" if self.client.pending else "系统代理 "+("开" if system else "关")+"     TUN "+("开" if tun else "关"))
            if error: message=error
            elif self.client.pending: message="FlClash 外部控制器已关闭。拖入后会保存规则，重启 FlClash 加载。"
            elif cfg.get("mode")!="rule": message="请在客户端切换到规则模式。"
            elif rows and not registered: message="内核当前未加载自定义规则。点击「重新应用」以同步。"
            elif any(r["mode"]!="direct" and r["group"] not in groups for r in rows): message="部分策略组在当前订阅中不可用，请重新选择。"
            elif tun: message="已连接 "+self.client.name+"。新规则对新建连接生效；仅 TUN 规则会让其他入口直连。"
            else: message="TUN 已关闭。只有进入客户端代理端口的应用连接才能分流。"
            self.feedback.set(message)
        self.work(read,finish,"正在读取 "+self.client.name+" 状态…")
    def display(self,rows):
        self.rows=rows
        self.tree.delete(*self.tree.get_children())
        for i,row in enumerate(rows):
            self.tree.insert("","end",iid=str(i),values=(row["name"],LABELS[row["mode"]],row["group"] or "—"))
        self.count.config(text=f"{len(rows)} 个应用")
        if rows: self.empty.place_forget()
        else: self.empty.place(relx=.5,rely=.62,anchor="center")
        self.selection()
    def selected(self):
        return [self.rows[int(k)] for k in self.tree.selection()]
    def selection(self,*_):
        rows=self.selected()
        for b in self.selection_buttons: b.config(state="normal" if rows else "disabled")
        self.detail.config(text=rows[0]["detail"] if len(rows)==1 else f"已选择 {len(rows)} 个应用" if rows else "选中应用可更改出口，或恢复原有分流规则。")
    def drop(self,event,mode):
        frame=event.widget if isinstance(event.widget,tk.Frame) else event.widget.master
        self.outline(frame,COLORS[mode][0])
        self.apply_files(self.root.tk.splitlist(event.data),mode)
        return "copy"
    def outline(self,frame,color):
        frame.config(highlightbackground=color)
        return "copy"
    def pick(self,mode):
        if self.busy:return
        paths=self.pending or filedialog.askopenfilenames(title="选择应用 · "+LABELS[mode],filetypes=[("应用与快捷方式","*.exe *.lnk")])
        if paths:self.apply_files(paths,mode)
    def apply_files(self,files,mode):
        group=self.group.get() if mode!="direct" else ""
        def apply():
            updates=[]
            for file in files:
                try: updates.append(dict(resolve(file),mode=mode,group=group))
                except Exception as ex: raise ValueError(f"{Path(file).name}　{ex}") from ex
            return self.client.write(updates)
        self.perform(apply,f"已应用{LABELS[mode]}，新建连接将使用此规则。")
    def edit(self,mode):
        group=self.group.get() if mode!="direct" else ""
        updates=[dict(r,mode=mode,group=group) for r in self.selected()]
        if updates:self.perform(lambda:self.client.write(updates),"所选应用已改为"+LABELS[mode]+"。")
    def remove(self):
        keys=[r["match"] for r in self.selected()]
        if keys:self.perform(lambda:self.client.write([],keys),"已恢复所选应用原有的分流规则。")
    def reapply(self):
        if self.rows:self.perform(lambda:self.client.write([]),"已重新加载自定义规则。")
        else:self.refresh()
    def perform(self,fn,msg):
        def done(rows):
            self.display(rows)
            if self.pending:
                self.pending=[]
                self.prompt.config(text="拖入应用，选择出口")
                self.hint.config(text="将一个或多个 .lnk 快捷方式或 .exe 拖到下方，也可以点击色块选择文件。")
            self.feedback.set(DISK_NOTICE if self.client.pending else msg)
        self.work(fn,done,"正在解析应用并加载分流规则…")

if __name__=="__main__":
    try: ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except OSError: pass
    app=TkinterDnD.Tk()
    Window(app)
    app.mainloop()
