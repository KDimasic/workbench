"""ESP Workbench 1.0.2-night — local Arduino CLI frontend."""
import sys, os, re, json, shutil, tempfile, subprocess, threading, queue, hashlib
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
ROOT=Path(__file__).resolve().parent
URLS="https://espressif.github.io/arduino-esp32/package_esp32_index.json,https://arduino.esp8266.com/stable/package_esp8266com_index.json"
CORE={"ESP32":"esp32:esp32","ESP8266":"esp8266:esp8266"}
CHIPS=("esp8266","esp32","esp32s2","esp32s3","esp32c2","esp32c3","esp32c5","esp32c6","esp32c61","esp32h2","esp32p4")
def ports():
    from serial.tools.list_ports import comports
    return {p.device:(p.vid,p.pid,p.serial_number,p.location,p.hwid,p.description) for p in comports()}
def verify_port(port,snapshot,current):
    if not port or port not in snapshot or current.get(port)!=snapshot[port]:
        raise ValueError("COM изменился или исчез. Выберите его заново.")
    ident=snapshot[port][:4]
    if not ident[2] and not ident[3]: raise ValueError("Нет серийного номера/USB location: нельзя подтвердить идентичность.")
    if sum(v[:4]==ident for v in current.values())!=1: raise ValueError("Неоднозначный USB идентификатор.")
def digest(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def plan_validate(rows,capacity):
    if not rows or capacity<=0: raise ValueError("Нужны адреса и известный размер flash.")
    spans=[]
    for offset,path in rows:
        p=Path(path)
        if p.suffix.lower()!=".bin" or not p.is_file(): raise ValueError("Нужен существующий BIN")
        if offset<0 or offset%4096 or p.stat().st_size<=0 or offset+p.stat().st_size>capacity: raise ValueError("Неизвестный/неверный адрес или выход за flash")
        spans.append((offset,offset+((p.stat().st_size+4095)//4096)*4096,p,digest(p)))
    spans.sort()
    if any(a[1]>b[0] for a,b in zip(spans,spans[1:])): raise ValueError("BIN пересекаются по секторам")
    if spans[-1][1]>capacity: raise ValueError("Сектор выходит за flash")
    return spans
def sketch_hashes(folder):
    return {str(p):digest(p) for p in Path(folder).rglob("*") if p.is_file() and p.suffix.lower() in (".ino",".cpp",".c",".h",".hpp",".S")}
def board_rows(data):
    return [b for b in data.get("boards",[]) if b.get("fqbn","").startswith(("esp32:esp32:","esp8266:esp8266:"))]
def cmd_compile(cli,fqbn,folder,build):
    return [cli,"compile","--fqbn",fqbn,"--build-path",str(build),str(folder)]
def cmd_upload(cli,fqbn,folder,build,port):
    return [cli,"upload","--fqbn",fqbn,"--port",port,"--input-dir",str(build),str(folder)]
class App:
    def __init__(self,r):
        self.r=r; r.title("ESP Workbench 1.0.2-night"); r.geometry("1180x800"); r.minsize(900,600)
        self.cli=tk.StringVar(value=shutil.which("arduino-cli") or "")
        self.chip=tk.StringVar(value=""); self.port=tk.StringVar(); self.board=tk.StringVar(); self.opts=tk.StringVar()
        self.status=tk.StringVar(value="Готово • выберите проект и плату")
        self.tabs={}; self.boards={}; self.snapshot={}; self.previous=set(); self.folder=None; self.build=None; self.busy=False; self.proc=None
        self.q=queue.Queue(); self.serial_stop=None; self.serial_thread=None
        style=ttk.Style(r); style.theme_use("clam"); style.configure("TButton",padding=7); style.configure("Header.TLabel",font=("Segoe UI",18,"bold"),foreground="#20354b")
        top=ttk.Frame(r,padding=10); top.pack(fill="x")
        ttk.Label(top,text="ESP WORKBENCH",style="Header.TLabel").pack(side="left")
        ttk.Label(top,text="  •  Arduino CLI / esptool  •  локальная разработка").pack(side="left")
        bar=ttk.Frame(r,padding=(10,0));bar.pack(fill="x")
        for label,fn in [("Новый проект",self.new),("Открыть",self.open),("Файл +",self.add),("Сохранить",self.save),("Найти",self.find),("Сборка",self.compile),("Прошить",self.upload),("BIN → flash",self.direct),("Стоп сборки",self.cancel)]:
            ttk.Button(bar,text=label,command=fn).pack(side="left",padx=2)
        conf=ttk.LabelFrame(r,text="Плата / COM / параметры",padding=8);conf.pack(fill="x",padx=10,pady=8)
        ttk.Label(conf,text="Плата").grid(row=0,column=0);self.bc=ttk.Combobox(conf,textvariable=self.board,state="readonly",width=45);self.bc.grid(row=0,column=1,sticky="ew");ttk.Button(conf,text="Обновить платы",command=self.refresh_boards).grid(row=0,column=2)
        ttk.Label(conf,text="Опции FQBN").grid(row=1,column=0);ttk.Entry(conf,textvariable=self.opts).grid(row=1,column=1,sticky="ew");ttk.Button(conf,text="Список опций",command=self.options).grid(row=1,column=2)
        ttk.Label(conf,text="Порт").grid(row=2,column=0);self.pc=ttk.Combobox(conf,textvariable=self.port,state="readonly",width=45);self.pc.grid(row=2,column=1,sticky="ew");ttk.Button(conf,text="Скан COM",command=self.refresh_ports).grid(row=2,column=2)
        ttk.Label(conf,text="Чип для проверки").grid(row=3,column=0);ttk.Combobox(conf,textvariable=self.chip,values=CHIPS,state="readonly").grid(row=3,column=1,sticky="ew");ttk.Button(conf,text="Монитор Serial",command=self.monitor).grid(row=3,column=2)
        ttk.Label(conf,text="arduino-cli").grid(row=4,column=0);ttk.Entry(conf,textvariable=self.cli).grid(row=4,column=1,sticky="ew");ttk.Button(conf,text="Инструменты",command=self.tools_dialog).grid(row=4,column=2);conf.columnconfigure(1,weight=1)
        pane=ttk.Panedwindow(r,orient="vertical");pane.pack(fill="both",expand=True,padx=10)
        self.nb=ttk.Notebook(pane);pane.add(self.nb,weight=4)
        logs=ttk.Frame(pane);ttk.Label(logs,text="ЖУРНАЛ  •  сборка / загрузка / диагностика").pack(anchor="w");self.log=tk.Text(logs,height=12,bg="#172536",fg="#e2ebf5",font=("Consolas",10),wrap="word",state="disabled");self.log.pack(fill="both",expand=True);pane.add(logs,weight=1)
        ttk.Label(r,textvariable=self.status,padding=8).pack(fill="x")
        r.protocol("WM_DELETE_WINDOW",self.close);r.after(100,self.poll)
        try:
            from git_panel import GitPanel
            gitbutton=ttk.Button(top,text="Git / GitHub",command=lambda:self.open_git(GitPanel));gitbutton.pack(side="right")
        except ImportError:pass
        r.bind("<Control-s>",lambda e:self.save());r.bind("<Control-f>",lambda e:self.find())
        self.refresh_ports()
    def open_git(self,cls):
        if self.busy or not self.save_prompt():return
        w=tk.Toplevel(self.r);w.title("Git / GitHub");w.geometry("1000x700");panel=cls(w,lambda:self.folder,self.say,self.load);panel.pack(fill="both",expand=True)
    def say(self,s): self.q.put(("log",str(s)))
    def poll(self):
        try:
            while True:
                k,v=self.q.get_nowait()
                if k=="log": self.log.configure(state="normal");self.log.insert("end",v+"\n");self.log.see("end");self.log.configure(state="disabled")
                elif k=="done":
                    self.busy=False;self.status.set("Готово" if v is None else "Ошибка: "+v)
                    if v: messagebox.showerror("ESP Workbench",v)
                elif k=="boards":
                    self.boards={b["name"]+"  |  "+b["fqbn"]:b["fqbn"] for b in v};self.bc["values"]=list(self.boards);self.board.set("")
        except queue.Empty: pass
        self.r.after(100,self.poll)
    def run(self,args,*,capture=False):
        self.say(subprocess.list2cmdline(args));p=subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding="utf-8",errors="replace",shell=False);self.proc=p
        lines=[]
        for line in p.stdout:
            lines.append(line);self.say(line.rstrip())
        p.stdout.close();rc=p.wait();self.proc=None
        if rc: raise RuntimeError(f"Команда завершилась с кодом {rc}")
        return "".join(lines)
    def task(self,fn,flash=False):
        if self.busy: messagebox.showwarning("Занято","Дождитесь завершения.");return
        self.busy=True;self.flashing=flash;self.status.set("Прошивка: не отключать!" if flash else "Выполняется…")
        def go():
            try: fn(); self.q.put(("done",None))
            except Exception as e:self.q.put(("done",str(e)))
        threading.Thread(target=go,daemon=True).start()
    def cancel(self):
        if self.busy and self.proc and not self.flashing:self.proc.terminate()
        elif self.busy:messagebox.showwarning("Прошивка","Не прерывайте запись flash.")
    def close(self):
        if self.busy:messagebox.showwarning("Занято","Дождитесь окончания операции.");return
        self.stop_monitor()
        if self.save_prompt(): self.r.destroy()
    def save_prompt(self):
        if any(t.edit_modified() for _,t,_ in self.tabs.values()):
            answer=messagebox.askyesnocancel("Изменения","Сохранить файлы?")
            if answer is None:return False
            if answer:self.save()
        return True
    def load(self,folder):
        if self.busy or not self.save_prompt():return
        self.folder=Path(folder);self.build=None
        for tab in self.nb.tabs():self.nb.forget(tab)
        self.tabs={}
        for p in sorted(self.folder.iterdir()):
            if p.is_file() and p.suffix.lower() in (".ino",".h",".hpp",".cpp",".c"):self.tab(p)
        self.status.set(str(self.folder))
    def tab(self,p):
        frame=ttk.Frame(self.nb);num=tk.Text(frame,width=5,bg="#e7eef5",fg="#64748b",font=("Consolas",13),state="disabled");num.pack(side="left",fill="y")
        t=tk.Text(frame,font=("Consolas",13),undo=True,wrap="none",bg="#f7fafc",fg="#20354b",insertbackground="#20354b");t.pack(side="left",fill="both",expand=True)
        s=ttk.Scrollbar(frame,command=lambda *a:(t.yview(*a),num.yview(*a)));s.pack(side="right",fill="y");t.configure(yscrollcommand=lambda a,b:(s.set(a,b),num.yview_moveto(a)))
        t.insert("1.0",p.read_text(encoding="utf-8"));t.edit_modified(False);self.nb.add(frame,text=p.name);self.tabs[str(frame)]=(p,t,num)
        def highlight(_=None):
            src=t.get("1.0","end-1c");n=src.count("\n")+1;num.configure(state="normal");num.delete("1.0","end");num.insert("1.0","\n".join(map(str,range(1,n+1))));num.configure(state="disabled")
            for tag,color,pattern in [("kw","#6d28d9",r"\b(?:void|int|bool|float|return|if|else|while|for|const|uint32_t|class|include|define|true|false)\b"),("str","#087e63",r'"(?:[^"\\]|\\.)*"'),("comment","#64748b",r"//[^\n]*")]:
                t.tag_remove(tag,"1.0","end");t.tag_configure(tag,foreground=color)
                for m in re.finditer(pattern,src):t.tag_add(tag,f"1.0+{m.start()}c",f"1.0+{m.end()}c")
        t.bind("<KeyRelease>",highlight);highlight()
    def new(self):
        base=filedialog.askdirectory();name=simpledialog.askstring("Новый","Имя проекта (латиница, _)")
        if not base or not name:return
        if not re.fullmatch(r"[A-Za-z0-9_]+",name):return messagebox.showerror("Имя","Только латиница, цифры и _")
        p=Path(base)/name
        try:p.mkdir();(p/(name+".ino")).write_text("void setup() { Serial.begin(115200); }\nvoid loop() { Serial.println(millis()); delay(1000); }\n",encoding="utf-8");self.load(p)
        except Exception as e:messagebox.showerror("Проект",str(e))
    def open(self):
        p=filedialog.askopenfilename(filetypes=[("Sketch","*.ino")]); 
        if p:self.load(Path(p).parent)
    def add(self):
        if self.busy or not self.folder:return
        name=simpledialog.askstring("Файл","Имя .h/.cpp/.ino/.c")
        if name and re.fullmatch(r"[\w.-]+\.(ino|h|hpp|cpp|c)",name):
            p=self.folder/name
            try:p.touch(exist_ok=False);self.tab(p)
            except Exception as e:messagebox.showerror("Файл",str(e))
    def save(self):
        if self.busy:return
        for p,t,_ in self.tabs.values():
            if t.edit_modified():p.write_text(t.get("1.0","end-1c"),encoding="utf-8");t.edit_modified(False);self.build=None
    def find(self):
        active=self.tabs.get(self.nb.select());s=simpledialog.askstring("Поиск","Текст")
        if active and s:
            t=active[1];i=t.search(s,"insert",stopindex="end") or t.search(s,"1.0",stopindex="end")
            if i:t.tag_remove("sel","1.0","end");t.tag_add("sel",i,f"{i}+{len(s)}c");t.mark_set("insert",f"{i}+{len(s)}c");t.see(i)
    def cli_path(self):
        p=self.cli.get().strip()
        if not p:raise ValueError("Укажите Arduino CLI (Инструменты).")
        return p
    def fqbn(self):
        f=self.boards.get(self.board.get());o=self.opts.get().strip()
        if not f:raise ValueError("Выберите плату.")
        if o and re.search(r"erase[^,=]*=(?:all|true|enabled|yes)",o,re.I):raise ValueError("Полное стирание отключено.")
        if o and not re.fullmatch(r"[\w.-]+=[\w.-]+(?:,[\w.-]+=[\w.-]+)*",o):raise ValueError("Опции: key=value,key2=value")
        return f+(":"+o if o else "")
    def refresh_boards(self):
        try:cli=self.cli_path();self.task(lambda:self.q.put(("boards",board_rows(json.loads(self.run([cli,"board","listall","--json"]))))))
        except Exception as e:messagebox.showerror("Платы",str(e))
    def options(self):
        try:cli=self.cli_path();f=self.fqbn().split(":")[:3];self.task(lambda:self.run([cli,"board","details","--fqbn",":".join(f),"--full"]))
        except Exception as e:messagebox.showerror("Опции",str(e))
    def refresh_ports(self):
        try:
            p=ports();self.snapshot=p;self.port.set("");self.pc["values"]=[k+" | "+("NEW | " if k not in self.previous else "")+str(v[5])+f" | VID/PID={v[0]}/{v[1]} | SN={v[2]} | loc={v[3]}" for k,v in p.items()];self.previous=set(p)
        except ImportError:self.say("Установите pyserial через SETUP.bat")
    def tools_dialog(self):
        w=tk.Toplevel(self.r);w.title("Инструменты");w.geometry("640x350")
        ttk.Label(w,text="Arduino CLI (исполняемый файл)").pack();ttk.Entry(w,textvariable=self.cli,width=80).pack();ttk.Button(w,text="Выбрать",command=lambda:self.cli.set(filedialog.askopenfilename())).pack()
        def install(core):
            v=simpledialog.askstring("Версия",f"Версия {core}; пусто = последняя")
            if v is None:return
            if v and not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+",v):return
            cli=self.cli_path()
            self.task(lambda:(self.run([cli,"core","update-index","--additional-urls",URLS]),self.run([cli,"core","install",core+("@"+v if v else ""),"--additional-urls",URLS])))
        for title,core in CORE.items():ttk.Button(w,text="Установить core "+title,command=lambda c=core:install(c)).pack()
        def lib():
            s=simpledialog.askstring("Библиотека","Точное имя из Library Manager, можно Name@version")
            if s and not s.startswith("-") and re.fullmatch(r"[\w .+@()-]+",s):self.task(lambda:self.run([self.cli.get(),"lib","install",s]))
        ttk.Button(w,text="Установить библиотеку из индекса",command=lib).pack()
        ttk.Label(w,text="Официальные индексы Espressif / ESP8266. Установки запускаются только вручную.").pack(pady=5)
    def compile(self):
        if self.busy:return
        try:
            if not self.folder:raise ValueError("Откройте проект.")
            self.save();cli=self.cli_path();f=self.fqbn();folder=self.folder;build=Path(tempfile.mkdtemp(prefix="espwb-"));self.build=None
            def compile_it():
                before=sketch_hashes(folder);self.run(cmd_compile(cli,f,folder,build))
                if before!=sketch_hashes(folder):raise ValueError("Исходники изменились во время сборки.")
                self.build=(f,folder,build,before)
            self.task(compile_it)
        except Exception as e:messagebox.showerror("Сборка",str(e))
    def target(self):
        port=self.port.get().split(" | ")[0];chip=self.chip.get();snap=dict(self.snapshot)
        if chip not in CHIPS:raise ValueError("Выберите точную модель чипа.")
        verify_port(port,snap,ports())
        if len(ports())!=1:raise ValueError("Для безопасности отключите остальные последовательные USB устройства и пересканируйте.")
        if simpledialog.askstring("Подтверждение",f"Прошивка {port}, {chip}. Данные на участках flash будут заменены. Введите {port} для подтверждения:")!=port:raise ValueError("Отменено.")
        return port,chip,snap
    def probe(self,port,chip,snap):
        verify_port(port,snap,ports());self.run([sys.executable,"-m","esptool","--chip",chip,"--port",port,"read-mac"]);verify_port(port,snap,ports())
    def upload(self):
        try:
            if self.busy:raise ValueError("Операция идёт")
            self.stop_monitor();self.save();f=self.fqbn()
            if not self.build or self.build[0]!=f or self.build[1]!=self.folder:raise ValueError("Сначала сборка выбранной платы.")
            _,folder,build,hashes=self.build
            if hashes!=sketch_hashes(folder):raise ValueError("Исходники изменились. Соберите заново.")
            port,chip,snap=self.target();cli=self.cli_path()
            if not messagebox.askyesno("Плата",f"Проверьте соответствие чипа {chip} и FQBN {f}. Продолжить?"):return
            def upload_it():
                if hashes!=sketch_hashes(folder):raise ValueError("Исходники изменились.")
                apps=[p for p in build.glob("*.ino.bin")]
                if len(apps)!=1:raise ValueError("Не найден однозначный application BIN.")
                self.run([sys.executable,"-m","esptool","--chip",chip,"image-info",str(apps[0])])
                self.probe(port,chip,snap)
                verify_port(port,snap,ports());self.run(cmd_upload(cli,f,folder,build,port))
            self.task(upload_it,flash=True)
        except Exception as e:messagebox.showerror("Загрузка",str(e))
    def direct(self):
        try:
            if self.busy:raise ValueError("Операция идёт")
            self.stop_monitor();rows=[];capacity=simpledialog.askinteger("Flash","Размер flash в MiB по документации платы",minvalue=1,maxvalue=128)
            if not capacity:return
            while True:
                p=filedialog.askopenfilename(filetypes=[("BIN","*.bin")]); 
                if not p:return
                a=simpledialog.askstring("Адрес",f"Адрес из проверенной схемы прошивки: {Path(p).name} (0x...)")
                if a is None:return
                rows.append((int(a,0),p))
                if not messagebox.askyesno("План","Добавить ещё BIN?"):break
            spans=plan_validate(rows,capacity*1024*1024)
            if len(rows)==1 and not messagebox.askyesno("Одна область flash","Это не полный комплект первой прошивки. Для app-only существующая таблица и размер раздела должны совпадать, для merged BIN нужен адрес из инструкции. Продолжить?"):return
            if not messagebox.askyesno("План записи","\n".join(f"{a:#x}  {p.name}\nSHA256 {h}" for a,b,p,h in spans)+"\n\nАдреса проверены вами по оригинальной инструкции?"):return
            port,chip,snap=self.target()
            def flash():
                self.probe(port,chip,snap)
                result=self.run([sys.executable,"-m","esptool","--chip",chip,"--port",port,"flash-id"])
                detected=re.search(r"Detected flash size:\s*(\d+)\s*MB",result,re.I)
                if not detected or int(detected.group(1))!=capacity:raise ValueError("Размер flash не подтверждён или отличается.")
                with tempfile.TemporaryDirectory() as d:
                    args=[sys.executable,"-m","esptool","--chip",chip,"--port",port,"write-flash"]
                    for n,(a,b,p,h) in enumerate(spans):
                        q=Path(d)/f"{n}.bin";shutil.copyfile(p,q)
                        if digest(q)!=h:raise ValueError("BIN изменился.")
                        args += [hex(a),str(q)]
                    verify_port(port,snap,ports());self.run(args)
            self.task(flash,flash=True)
        except Exception as e:messagebox.showerror("BIN",str(e))
    def monitor(self):
        if self.busy:return
        if self.serial_thread and self.serial_thread.is_alive():self.stop_monitor();return
        try:
            port=self.port.get().split(" | ")[0];verify_port(port,self.snapshot,ports());baud=simpledialog.askinteger("Serial","Скорость",initialvalue=115200,minvalue=300,maxvalue=2000000)
            if not baud:return
            self.serial_stop=threading.Event()
            def read():
                try:
                    import serial
                    with serial.Serial(port,baud,timeout=.2) as s:
                        while not self.serial_stop.is_set():
                            b=s.readline()
                            if b:self.say(b.decode("utf-8",errors="replace").rstrip())
                except Exception as e:self.say("Serial: "+str(e))
            self.serial_thread=threading.Thread(target=read,daemon=True);self.serial_thread.start();self.say("Serial открыт; повторная кнопка закрывает.")
        except Exception as e:messagebox.showerror("Serial",str(e))
    def stop_monitor(self):
        if self.serial_stop:self.serial_stop.set()
        if self.serial_thread:self.serial_thread.join(2)
        if self.serial_thread and self.serial_thread.is_alive():raise ValueError("Serial ещё занят.")
if __name__=="__main__":
    root=tk.Tk();App(root);root.mainloop()
