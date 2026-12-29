"""Windows installer: user-scoped, explicit files, no device operations."""
import os, sys, subprocess, shutil, json, hashlib, venv
from pathlib import Path
ROOT = Path(__file__).resolve().parent
PACKAGES = (("arduino-cli", "ArduinoSA.CLI"), ("git", "Git.Git"))
OWN = ("workbench.py","git_backend.py","git_panel.py","bootstrap.py","requirements.txt","SETUP.bat","START.bat","INSTALL.bat","UNINSTALL.bat","README.md","README_RU.md","NOTICE.md","CHANGELOG.md","test_workbench.py","test_git_backend.py","test_bootstrap.py","flash_cli.py","test_flash_cli.py","FLASH_CLI.bat","docs/AUTOMATION_RU.md","docs/flash-plan.example.json",".gitignore","docs/01-setup.svg","docs/02-editor.svg","docs/03-com-safety.svg","docs/04-git.svg","examples/Serial_Blink/Serial_Blink.ino")
MARKER = ".espworkbench-owned.json"
def sha(p):
    with p.open("rb") as stream:
        h=hashlib.sha256()
        for b in iter(lambda:stream.read(65536), b""):h.update(b)
    return h.hexdigest()
def dest():
    value=os.environ.get("LOCALAPPDATA")
    if not value:raise RuntimeError("LOCALAPPDATA is unavailable.")
    base=Path(value).resolve()
    target=base/"ESPWorkbench"/"app"
    if not target.resolve().is_relative_to(base) or any(p.is_symlink() or getattr(p,"is_junction",lambda:False)() for p in (target,target.parent)):
        raise RuntimeError("Unsafe install directory.")
    return target
def safe(root, rel):
    rel=Path(rel)
    if rel.is_absolute() or ".." in rel.parts or any(":" in part for part in rel.parts):raise RuntimeError("Unsafe relative path.")
    p=root/rel
    if p.resolve().is_relative_to(root.resolve()) and not p.is_symlink() and not any(parent.is_symlink() or getattr(parent, "is_junction",lambda:False)() for parent in (p,*p.parents) if parent==root or parent.is_relative_to(root)):
        return p
    raise RuntimeError("Unsafe/reparse path: "+str(p))
def manifest(root):
    p=safe(root,MARKER)
    if not p.exists():return {}
    data=json.loads(p.read_text(encoding="utf-8"))
    if data.get("product")!="ESPWorkbench" or not isinstance(data.get("files"),dict):raise RuntimeError("Invalid ownership manifest.")
    for rel, digest in data["files"].items():
        if not isinstance(rel,str) or "\\" in rel or not (rel in OWN or rel.startswith(".venv/")) or not isinstance(digest,str) or len(digest)!=64:
            raise RuntimeError("Unexpected manifest entry.")
        safe(root,rel)
    return data["files"]
def write_manifest(root,files):
    safe(root,MARKER).write_text(json.dumps({"product":"ESPWorkbench","files":files},indent=2),encoding="utf-8")
def stage(src,root):
    root.mkdir(parents=True,exist_ok=True); files=manifest(root)
    if not files and any(root.iterdir()):raise RuntimeError("Install folder already contains unowned files; use another portable folder or move them manually.")
    # Preflight every name: never overwrite an unowned or edited file.
    for rel in OWN:
        p=safe(root,rel);q=safe(src,rel)
        if not q.is_file():raise RuntimeError("Missing installation file "+rel)
        if p.exists() and (rel not in files or sha(p)!=files[rel]):raise RuntimeError("Existing file is not an unmodified app file: "+rel)
    for rel in OWN:
        p=safe(root,rel); q=safe(src,rel)
        if p.resolve()!=q.resolve():
            p.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(q,p)
        files[rel]=sha(p)
    write_manifest(root,files)
    return files
def refresh_path():
    if os.name!="nt":return
    import winreg
    values=[]
    for hive,key in [(winreg.HKEY_LOCAL_MACHINE,r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),(winreg.HKEY_CURRENT_USER,r"Environment")]:
        try:
            with winreg.OpenKey(hive,key) as k:
                value=winreg.QueryValueEx(k,"Path")[0];values.extend(os.path.expandvars(value).split(os.pathsep))
        except OSError:pass
    local=Path(os.environ.get("LOCALAPPDATA","C:/Users/Public"))
    for p in (local/"Microsoft"/"WinGet"/"Links",local/"Programs"/"Git"/"cmd",local/"Programs"/"Arduino CLI",Path(os.environ.get("ProgramFiles","C:/Program Files"))/"Git"/"cmd",Path(os.environ.get("ProgramFiles","C:/Program Files"))/"Arduino CLI"):
        if p.is_dir():values.append(str(p))
    values.extend(os.environ.get("PATH","").split(os.pathsep))
    os.environ["PATH"]=os.pathsep.join(dict.fromkeys(v.strip('"') for v in values if v and os.path.isabs(v.strip('"'))))
def find(name):
    refresh_path()
    # Search explicit absolute PATH directories, never CWD by itself.
    for folder in os.environ.get("PATH","").split(os.pathsep):
        if not os.path.isabs(folder):continue
        p=Path(folder)/(name+(".exe" if os.name=="nt" else ""))
        if p.is_file():return str(p)
def version_ok(name):
    p=find(name)
    if not p:return False
    try:return subprocess.run([p,"version" if name=="arduino-cli" else "--version"],timeout=15,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0
    except (OSError,subprocess.TimeoutExpired):return False
def winget_args(exe,package):
    if package not in dict(PACKAGES).values():raise ValueError("Unknown package")
    return [exe,"install","--id",package,"--exact","--source","winget","--no-upgrade"]
def ensure_tools(runner=subprocess.run, probe=version_ok, locate=find):
    for name,package in PACKAGES:
        if probe(name):print("Already installed:",name);continue
        exe=locate("winget")
        if not exe:raise RuntimeError("Microsoft WinGet is required to install missing "+name+". Update App Installer or install from official vendor.")
        print("Installing:",package,flush=True)
        if runner(winget_args(exe,package)).returncode!=0:raise RuntimeError("WinGet failed: "+package+". Check installer output, then retry.")
        if not probe(name):raise RuntimeError(name+" installed but executable not detected. Open a new terminal and rerun INSTALL/SETUP, or install from official vendor.")
def venv_files(root):
    d=safe(root,".venv")
    if not d.exists():return {}
    files={}
    for p in d.rglob("*"):
        if p.is_file() and not p.is_symlink():
            rel=p.relative_to(root).as_posix();safe(root,rel);files[rel]=sha(p)
    return files
def setup(root,owned=False):
    import tkinter
    if sys.version_info[:2]<(3,10):raise RuntimeError("Python 3.10+ with Tk required.")
    ensure_tools()
    vdir=safe(root,".venv"); py=vdir/"Scripts"/"python.exe"
    files=manifest(root) if owned else {}
    before=venv_files(root) if owned else {}
    if owned and vdir.exists() and not any(rel.startswith(".venv/") for rel in files):raise RuntimeError("Existing unowned virtual environment. Move it manually; no files changed.")
    # No deletion of existing venv; a broken one requires manual repair.
    if not py.exists():
        if vdir.exists():raise RuntimeError("Incomplete virtual environment. Rename it manually and retry.")
        venv.EnvBuilder(with_pip=True).create(vdir)
    try:
        subprocess.run([str(py),"-m","pip","--isolated","install","--index-url","https://pypi.org/simple","-r",str(root/"requirements.txt")],check=True)
        subprocess.run([str(py),"-m","pip","check"],check=True)
        subprocess.run([str(py),"-c","import tkinter,serial,esptool"],check=True)
    finally:
        if owned:
            # Only record new files generated by this install and files already owned.
            after=venv_files(root)
            for rel,h in after.items():
                if rel not in before or (rel in files and before[rel]==files[rel]):files[rel]=h
            write_manifest(root,files)
    print("Environment checked. Arduino CLI and Git available.")
def uninstall(root,confirm=input):
    files=manifest(root)
    if not files:raise RuntimeError("No app ownership manifest: nothing removed.")
    if confirm("Remove only unmodified ESPWorkbench files? Type REMOVE: ").strip()!="REMOVE":return False
    remaining={}
    for rel,h in sorted(files.items(),key=lambda item:len(item[0]),reverse=True):
        p=safe(root,rel)
        if not p.exists():continue
        if not p.is_file() or sha(p)!=h:remaining[rel]=h;continue
        try:p.unlink()
        except OSError:remaining[rel]=h
    for folder in sorted({(root/r).parent for r in files},key=lambda p:len(p.parts),reverse=True):
        while folder!=root and folder.is_relative_to(root):
            try:folder.rmdir()
            except OSError:break
            folder=folder.parent
    if remaining:write_manifest(root,remaining);print("Modified or locked app files kept. See install directory.")
    else:safe(root,MARKER).unlink()
    try:root.rmdir()
    except OSError:pass
    print("Shared tools, Arduino cores, projects and unknown files were not deleted.")
    return True
def main():
    action=sys.argv[1] if len(sys.argv)>1 else "setup"
    if os.name!="nt":raise RuntimeError("Windows installer only. Linux: see README.")
    if action=="uninstall":uninstall(dest());return
    if action=="launch":
        refresh_path()
        if not all(version_ok(n) for n,_ in PACKAGES):raise RuntimeError("Tools not found. Rerun INSTALL.bat or SETUP.bat.")
        subprocess.run([sys.executable,str(ROOT/"workbench.py")],check=True);return
    if action not in ("install","setup"):raise RuntimeError("Unknown action.")
    if action=="install":
        target=dest()
        if ROOT.resolve()!=target.resolve():stage(ROOT,target)
        else:
            if not manifest(target):raise RuntimeError("Installation does not own this folder.")
        setup(target,owned=True)
        print("Installed to:",target)
        refresh_path()
        subprocess.Popen([str(target/".venv"/"Scripts"/"python.exe"),str(target/"bootstrap.py"),"launch"],cwd=target)
    else:setup(ROOT,owned=bool(manifest(ROOT)))
if __name__=="__main__":
    try:main()
    except Exception as e:
        print("ERROR:",e,file=sys.stderr)
        try:
            with (ROOT/"setup.log").open("a",encoding="utf-8") as out:out.write(str(e)+"\n")
        except OSError:pass
        sys.exit(1)
