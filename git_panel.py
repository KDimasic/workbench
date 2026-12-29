"""Tkinter Git panel. Call pack/grid on the returned frame."""
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
from pathlib import Path
import threading, queue
from git_backend import Git, GitError, redact

class GitPanel(ttk.Frame):
    def __init__(self,master,get_project_dir,log=None,set_project_dir=None):
        super().__init__(master,padding=10)
        self.get_project_dir=get_project_dir; self.log=log or (lambda x:None); self.set_project_dir=set_project_dir or (lambda x:None)
        self.repo=None; self.rows=[]; self.busy=False; self.results=queue.Queue(); self.buttons=[]
        bar=ttk.Frame(self); bar.pack(fill='x')
        for title,fn in [('Открыть Git',self.open),('Клонировать',self.clone),('Обновить',self.refresh),('Добавить выбранные',self.stage),('Коммит',self.commit),('Pull',self.pull),('Push…',self.push)]:
            b=ttk.Button(bar,text=title,command=fn); b.pack(side='left',padx=2); self.buttons.append(b)
        self.banner=tk.StringVar(value='Выберите локальный репозиторий Git.')
        ttk.Label(self,textvariable=self.banner,wraplength=950).pack(fill='x',pady=8)
        pan=ttk.Panedwindow(self,orient='horizontal'); pan.pack(fill='both',expand=True)
        left=ttk.Frame(pan); right=ttk.Frame(pan); pan.add(left,weight=1); pan.add(right,weight=2)
        ttk.Label(left,text='Изменённые файлы (Ctrl/Shift — выбор)').pack(anchor='w')
        self.list=tk.Listbox(left,selectmode='extended',exportselection=False,font=('Consolas',10)); self.list.pack(fill='both',expand=True); self.list.bind('<<ListboxSelect>>',self.show_diff)
        tabs=ttk.Notebook(right); tabs.pack(fill='both',expand=True)
        self.difftext=self.text_tab(tabs,'Разница'); self.graph=self.text_tab(tabs,'Дерево версий')
        ttk.Label(self,text='Git Credential Manager / gh auth login настраиваются отдельно. Работайте только с доверенными репозиториями; не коммитьте ключи.').pack(fill='x',pady=5)
        self.after(100,self.poll)
    def text_tab(self,tabs,title):
        f=ttk.Frame(tabs); tabs.add(f,text=title)
        t=tk.Text(f,wrap='none',font=('Consolas',10),state='disabled'); sb=ttk.Scrollbar(f,command=t.yview); t.config(yscrollcommand=sb.set); sb.pack(side='right',fill='y'); t.pack(fill='both',expand=True)
        return t
    def put(self,t,s):
        t.config(state='normal'); t.delete('1.0','end'); t.insert('end',s); t.config(state='disabled')
    def run(self,fn,done=None):
        if self.busy:return
        self.busy=True
        for b in self.buttons:b.config(state='disabled')
        def worker():
            try:self.results.put((done,fn(),None))
            except Exception as e:self.results.put((done,None,redact(str(e))))
        threading.Thread(target=worker,daemon=True).start()
    def poll(self):
        try:
            done,value,error=self.results.get_nowait(); self.busy=False
            for b in self.buttons:b.config(state='normal')
            if error:messagebox.showerror('Git',error,parent=self)
            elif done:done(value)
        except queue.Empty:pass
        if self.winfo_exists(): self.after(100,self.poll)
    def open(self):
        p=filedialog.askdirectory(parent=self,initialdir=self.get_project_dir() or str(Path.home()))
        if not p:return
        if not messagebox.askyesno('Git','Открывать только доверенные репозитории. Продолжить?',parent=self):return
        self.run(lambda:Git(p).root(),self.open_done)
    def open_done(self,p):
        self.repo=Path(p); self.set_project_dir(p); self.refresh()
    def clone(self):
        url=simpledialog.askstring('Клонировать GitHub','HTTPS URL без токена:',parent=self)
        if not url:return
        parent=filedialog.askdirectory(parent=self)
        if not parent:return
        name=simpledialog.askstring('Новая папка','Имя новой папки:',parent=self,initialvalue=url.rstrip('/').split('/')[-1].removesuffix('.git'))
        if not name or Path(name).name!=name or name in ('.','..'):return
        self.run(lambda:Git().clone(url,Path(parent)/name),self.open_done)
    def git(self, refresh=False):
        p=self.get_project_dir() or self.repo
        if not p:raise GitError('Откройте проект')
        g=Git(p); g.path=g.root()
        if self.repo and g.path!=self.repo and not refresh:raise GitError("Проект изменился. Нажмите Обновить и проверьте репозиторий.")
        return g
    def refresh(self):
        def work():
            g=self.git(refresh=True); rows=g.rows()
            try: details=g.details()
            except GitError as e:details=str(e)
            return g.path,rows,details,g.history()
        def done(v):
            self.repo,self.rows,details,graph=v; self.banner.set(str(self.repo)+' | '+details); self.list.delete(0,'end')
            for status,p,old in self.rows:self.list.insert('end',status+'  '+p+(' ← '+old if old else ''))
            self.put(self.graph,graph); self.put(self.difftext,'Выберите файл.')
        self.run(work,done)
    def show_diff(self,event=None):
        sel=self.list.curselection()
        if len(sel)!=1:return
        row=self.rows[sel[0]]
        self.run(lambda:self.git().diff(row[1],True)+'\n'+self.git().diff(row[1]) or '(нет текстового diff)',lambda v:self.put(self.difftext,v))
    def stage(self):
        paths=[self.rows[i][1] for i in self.list.curselection()]
        if not paths:return
        if messagebox.askyesno('Git','Добавить выбранные файлы в индекс? Проверьте, нет ли секретов.',parent=self):self.run(lambda:self.git().stage(paths),lambda _:self.refresh())
    def commit(self):
        def confirm(v):
            repo,author,paths=v
            if not paths:messagebox.showinfo('Git','Сначала добавьте файлы.',parent=self);return
            message=simpledialog.askstring('Git commit',f'{repo}\n{author}\nStaged: '+', '.join(paths[:20])+'\nСообщение коммита:',parent=self)
            if message and messagebox.askyesno('Git','Создать локальный коммит? Не будет Push.',parent=self):self.run(lambda:self.commit_checked(repo,author,paths,message),lambda _:self.refresh())
        self.run(lambda:(self.git().path,self.git().author(),self.git().staged()),confirm)
    def commit_checked(self,repo,author,paths,message):
        g=self.git()
        if g.path!=repo or g.author()!=author or g.staged()!=paths:raise GitError("Репозиторий, автор или индекс изменились. Проверьте заново.")
        g.commit(message)
    def remote(self,push):
        def confirm(expected):
            repo,(name,url)=expected
            action='Push (отправить коммиты)' if push else 'Pull (только fast-forward)'
            if messagebox.askyesno('Git',f'{action}\n{repo}\norigin: {redact(url)}\nВетка: {name}\nТолько чистое дерево. Продолжить?',parent=self):
                self.run(lambda:self.remote_checked(repo,(name,url),push),lambda _:self.refresh())
        self.run(lambda:(self.git().path,self.git().upstream()),confirm)
    def remote_checked(self,repo,expected,push):
        g=self.git()
        if g.path!=repo:raise GitError("Репозиторий изменился.")
        (g.push if push else g.pull)(expected)
    def pull(self):self.remote(False)
    def push(self):self.remote(True)
