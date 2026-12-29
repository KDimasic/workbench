"""Git CLI wrapper for ESP Workbench. No shell, no token storage, no forced updates."""
from pathlib import Path
import os, re, shutil, subprocess

class GitError(RuntimeError): pass
URL = re.compile(r'https://github\.com/[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]+(?:\.git)?\Z')
SECRET = re.compile(r'(?i)(^|/)(\.env(?:\..*)?|id_(?:rsa|ed25519)|secrets?(?:\..*)?|credentials?(?:\..*)?|.*\.(?:pem|pfx|p12|key)|.*(?:token|password).*|wifi_config\..*|sdkconfig\.old)$')

def safe_url(url):
    return bool(URL.fullmatch(url)) and not any(p in ('.','..') for p in url.split('/'))

def secret_path(path):
    return bool(SECRET.search(path.replace('\\','/')))

class Git:
    def __init__(self, path=None, *, test_local=False, timeout=120):
        self.path=Path(path).resolve() if path else None
        self.test_local=test_local
        self.timeout=timeout
        self.exe=shutil.which('git')
        if not self.exe: raise GitError('Установите Git: https://git-scm.com/downloads')
    def run(self,*args, cwd=None, allow=(0,)):
        env={k:v for k,v in os.environ.items() if not k.startswith('GIT_')}
        env.update(GIT_TERMINAL_PROMPT='0', GIT_PAGER='cat', GIT_OPTIONAL_LOCKS='0', GIT_LITERAL_PATHSPECS='1')
        command=[self.exe,'--no-pager','-c','core.hooksPath='+os.devnull,'-c','core.fsmonitor=false','-c','protocol.ext.allow=never','-c','protocol.file.allow='+('always' if self.test_local else 'never'),'-c','submodule.recurse=false',*map(str,args)]
        try:
            p=subprocess.run(command,cwd=str(cwd or self.path or Path.cwd()),env=env,capture_output=True,timeout=self.timeout)
        except (OSError,subprocess.TimeoutExpired) as e:
            raise GitError('Git недоступен или превышено время операции') from e
        # Outputs may contain URLs with credentials; redact before presenting.
        out=p.stdout.decode('utf-8','replace')
        err=p.stderr.decode('utf-8','replace')
        if p.returncode not in allow: raise GitError(redact(err or out).strip() or f'Git: код {p.returncode}')
        return out
    def root(self):
        return Path(self.run('rev-parse','--show-toplevel').strip()).resolve()
    def clone(self,url,dest):
        if not safe_url(url) and not (self.test_local and Path(url).is_dir()): raise GitError('Нужен обычный HTTPS URL github.com/владелец/репозиторий без токенов')
        dest=Path(dest).resolve()
        if dest.exists(): raise GitError('Папка назначения уже существует; выберите новую')
        self.run('clone','--no-recurse-submodules','--',url,str(dest),cwd=dest.parent)
        return dest
    def rows(self):
        raw=self.run('status','--porcelain=v1','-z','--untracked-files=all')
        parts=raw.split('\0'); result=[]; i=0
        while i<len(parts) and parts[i]:
            line=parts[i]; i+=1
            if len(line)<4: raise GitError('Некорректный вывод Git status')
            xy,path=line[:2],line[3:]; old=None
            if 'R' in xy or 'C' in xy:
                if i>=len(parts): raise GitError('Некорректное переименование')
                old=parts[i]; i+=1
            result.append((xy,path,old))
        return result
    def diff(self,path=None, staged=False):
        args=['diff','--no-ext-diff','--no-textconv','--no-color']
        if staged: args.append('--cached')
        if path: args.extend(['--',path])
        return redact(self.run(*args))
    def history(self):
        return redact(self.run('log','--graph','--all','--decorate','--oneline','--max-count=100','--no-color',allow=(0,128)))
    def branch(self):
        name=self.run('symbolic-ref','--quiet','--short','HEAD',allow=(0,1)).strip()
        if not name or name.startswith('-'): raise GitError('Выберите обычную ветку; detached HEAD запрещён')
        self.run('check-ref-format','--branch',name)
        return name
    def upstream(self):
        name=self.branch(); remote=self.run('config','--get','branch.'+name+'.remote',allow=(0,1)).strip()
        merge=self.run('config','--get','branch.'+name+'.merge',allow=(0,1)).strip()
        if remote!='origin' or merge!='refs/heads/'+name:
            raise GitError('Нужна явно настроенная origin/'+name+' (ветка upstream того же имени)')
        urls=self.run('remote','get-url','--all','origin').splitlines()
        push=self.run('remote','get-url','--push','--all','origin').splitlines()
        if len(urls)!=1 or len(push)!=1 or urls!=push: raise GitError('Неоднозначный origin или отдельный push URL')
        url=urls[0]
        if not safe_url(url) and not (self.test_local and Path(url).is_dir()): raise GitError('origin должен быть HTTPS GitHub без токенов')
        return name,url
    def details(self):
        name=self.branch()
        try:
            _,url=self.upstream()
            counts=self.run('rev-list','--left-right','--count','HEAD...@{upstream}').split()
            if len(counts)!=2: raise GitError('Не определена синхронизация')
            return f'{name} • origin: {redact(url)} • впереди {counts[0]}, позади {counts[1]} (локальный снимок)'
        except GitError as e: return f'{name} • {e}'
    def stage(self, paths):
        rows={p:(xy,old) for xy,p,old in self.rows()}
        if not paths or any(p not in rows for p in paths): raise GitError('Выберите существующие изменения заново')
        all_paths=[]
        for p in paths:
            xy,old=rows[p]
            if 'U' in xy or xy in ('AA','DD'): raise GitError('Сначала разрешите конфликты')
            for x in (p,old):
                if x:
                    if secret_path(x): raise GitError('Возможный секрет: файл не добавлен. Проверьте .gitignore')
                    all_paths.append(x)
        self.run('add','--',*all_paths)
    def staged(self):
        raw=self.run('diff','--cached','--name-only','-z','--no-ext-diff','--no-textconv')
        return raw.rstrip('\0').split('\0') if raw else []
    def author(self):
        name=self.run('config','--get','user.name',allow=(0,1)).strip()
        email=self.run('config','--get','user.email',allow=(0,1)).strip()
        if not name or not email: raise GitError('Настройте user.name и user.email в Git')
        return f'{name} <{email}>'
    def commit(self,message):
        self.branch(); self.author()
        paths=self.staged()
        if not message.strip() or len(message)>4096: raise GitError('Введите сообщение коммита (до 4096 символов)')
        if not paths: raise GitError('Нет staged-файлов')
        if any(secret_path(p) for p in paths): raise GitError('В staged-файлах возможный секрет; удалите его из индекса вручную')
        if any('U' in x or x in ('AA','DD') for x,_,_ in self.rows()): raise GitError('Сначала разрешите конфликты')
        self.run('commit','--no-gpg-sign','-m',message)
    def clean(self):
        if self.rows(): raise GitError('Сначала сохраните/закоммитьте изменения; дерево должно быть чистым')
        for marker in ('MERGE_HEAD','CHERRY_PICK_HEAD','REVERT_HEAD','rebase-merge','rebase-apply'):
            if (self.path / self.run('rev-parse','--git-path',marker).strip()).exists(): raise GitError('Другая операция Git не завершена')
    def pull(self,expected):
        self.clean()
        if self.upstream()!=expected: raise GitError('origin или ветка изменились')
        name,_=expected
        self.run('pull','--ff-only','--no-rebase','--no-recurse-submodules','origin',name)
    def push(self,expected):
        self.clean()
        if self.upstream()!=expected: raise GitError('origin или ветка изменились')
        name,_=expected
        self.run('push','--no-follow-tags','origin','HEAD:refs/heads/'+name)

def redact(s):
    return re.sub(r'(https?://)[^\s/@]+@',r'\1[скрыто]@',s)
