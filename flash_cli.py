"""Local explicit ESP32 four-image flash workflow. No server or auto-flash."""
import argparse, hashlib, json, os, re, struct, subprocess, sys, tempfile, time
from pathlib import Path
from workbench import ports, verify_port, plan_validate
# Established ESP32 image IDs. Other targets remain in manual GUI, not this workflow.
CHIP_IDS={"esp32":0,"esp32s2":2,"esp32c3":5,"esp32s3":9,"esp32c2":12,"esp32c6":13,"esp32h2":16}
ROLES=("bootloader","partitions","boot_app0","application")
TTL=600
def sha(data):return hashlib.sha256(data).hexdigest()
def fingerprint(plan):return sha(json.dumps(plan,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode("ascii"))
def no_duplicates(pairs):
    out={}
    for key,value in pairs:
        if key in out:raise ValueError("duplicate JSON key")
        out[key]=value
    return out
def load_json(path):
    raw=Path(path).read_bytes()
    if len(raw)>65536:raise ValueError("JSON too large")
    return json.loads(raw,object_pairs_hook=no_duplicates,parse_constant=lambda x:(_ for _ in ()).throw(ValueError("Invalid JSON constant")))
def integer(x):return type(x) is int
def target_header(data,chip):
    if len(data)<24 or data[0]!=0xe9 or data[1]<1 or data[1]>16 or int.from_bytes(data[12:14],"little")!=CHIP_IDS[chip]:
        raise ValueError("Invalid ESP32 image header or wrong target chip")
def decode_partitions(data,capacity):
    if not data or len(data)>4096 or len(data)%32:raise ValueError("Invalid partition table length")
    partitions=[]; terminated=False
    for i in range(0,len(data),32):
        block=data[i:i+32]
        if block==b"\xff"*32:
            if any(x!=255 for x in data[i:]):raise ValueError("Data after partition terminator")
            terminated=True;break
        if block[:2]==b"\xeb\xeb":
            if block[2:16]!=b"\xff"*14 or hashlib.md5(data[:i],usedforsecurity=False).digest()!=block[16:]:
                raise ValueError("Partition table MD5 mismatch")
            if any(x!=255 for x in data[i+32:]):raise ValueError("Data after partition checksum")
            terminated=True;break
        if block[:2]!=b"\xaa\x50":raise ValueError("Unexpected partition table entry")
        kind,subtype,offset,size,label,flags=struct.unpack("<BBII16sI",block[2:])
        if not size or offset%4096 or size%4096 or offset+size>capacity:
            raise ValueError("Partition outside flash")
        if kind==0 and offset%65536:raise ValueError("App partition alignment")
        partitions.append((kind,subtype,offset,size,flags))
    if not terminated or not partitions:raise ValueError("Missing partition terminator")
    ordered=sorted(partitions,key=lambda p:p[2])
    if any(a[2]+a[3]>b[2] for a,b in zip(ordered,ordered[1:])):raise ValueError("Overlapping partitions")
    return partitions
def validate_spec(spec,base):
    if not isinstance(spec,dict) or set(spec)!={"chip","flash_mib","images"}:raise ValueError("Spec requires chip, flash_mib, images")
    chip=spec["chip"]; mib=spec["flash_mib"]
    if chip not in CHIP_IDS or not integer(mib) or mib not in (1,2,4,8,16,32):raise ValueError("Unsupported chip/flash size")
    if not isinstance(spec["images"],list) or len(spec["images"])!=4:raise ValueError("Exactly four named images required")
    capacity=mib*1024*1024; by_role={}
    for row in spec["images"]:
        if not isinstance(row,dict) or set(row)!={"role","offset","file","sha256"}:raise ValueError("Image requires role, offset, file, sha256")
        role=row["role"]; offset=row["offset"]; file=row["file"]; expected=row["sha256"]
        if role not in ROLES or role in by_role or not integer(offset) or offset<0 or not isinstance(file,str) or not re.fullmatch("[a-f0-9]{64}",expected or ""):raise ValueError("Invalid role, offset or expected SHA256")
        p=(Path(base)/file).resolve()
        if p.suffix.lower()!=".bin" or not p.is_file() or p.stat().st_size<=0 or p.stat().st_size>capacity:raise ValueError("Invalid BIN size")
        content=p.read_bytes()
        if sha(content)!=expected:raise ValueError("Digest mismatch: "+role)
        by_role[role]={"role":role,"offset":offset,"file":str(p),"sha256":expected,"size":len(content),"data":content}
    if len({r["file"] for r in by_role.values()})!=4:raise ValueError("Duplicate source file")
    plan_validate([(r["offset"],r["file"]) for r in by_role.values()],capacity)
    boot,part,ota,app=[by_role[k] for k in ROLES]
    target_header(boot["data"],chip);target_header(app["data"],chip)
    if app["data"][32:36]!=b"\x32\x54\xcd\xab" or boot["data"][32:36]==b"\x32\x54\xcd\xab":raise ValueError("Application/bootloader role does not match ESP-IDF app descriptor")
    if boot["offset"]!=(0x1000 if chip in ("esp32","esp32s2") else 0):raise ValueError("Unexpected bootloader offset")
    if part["offset"]!=0x8000:raise ValueError("This workflow supports Arduino standard 0x8000 partition table only")
    table=decode_partitions(part["data"],capacity)
    if min(p[2] for p in table)<part["offset"]+4096:raise ValueError("Partition intersects table")
    for row,kind,subtypes in ((ota,1,{0}), (app,0,{0,0x10})):
        candidates=[p for p in table if p[0]==kind and p[1] in subtypes and p[2]==row["offset"] and row["size"]<=p[3] and p[4]==0]
        if len(candidates)!=1:raise ValueError("File doesn't fit intended unencrypted partition: "+row["role"])
    if ota["size"]!=8192:raise ValueError("Expected 8 KiB boot_app0")
    return {"chip":chip,"flash_mib":mib,"images":[{k:v for k,v in by_role[r].items() if k!="data"} for r in ROLES]}
def bind_port(port,current):
    if not isinstance(port,str) or not port or port not in current:raise ValueError("Select explicit enumerated port")
    if len(current)!=1:raise ValueError("Disconnect all other serial devices before selecting the spare")
    info=current[port]
    if not info[2] or info[0] is None or info[1] is None:raise ValueError("Unique USB serial number and VID/PID required")
    verify_port(port,current,current)
    return list(info)
def same_port(port,identity,enumerate_ports):
    now=enumerate_ports()
    if bind_port(port,now)!=identity:raise ValueError("Device identity changed; prepare again")
def run_tool(args, timeout=45):
    cmd=[sys.executable,"-m","esptool",*args]
    print("Running esptool: "+args[-1] if args[-1] in ("read-mac","flash-id") else "Running esptool",file=sys.stderr,flush=True)
    result=subprocess.run(cmd,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=timeout)
    if result.stdout:print(result.stdout,file=sys.stderr,flush=True)
    if result.stderr:print(result.stderr,file=sys.stderr,flush=True)
    if result.returncode:raise RuntimeError("esptool exited "+str(result.returncode))
    return result.stdout+"\n"+result.stderr
def probe(port,chip,mib,identity,enumerate_ports=ports,tool=run_tool):
    same_port(port,identity,enumerate_ports)
    prefix=["--chip",chip,"--port",port]
    # esptool explicit chip argument checks detected chip. Probe can reset the processor.
    a=tool(prefix+["read-mac"])
    mac=re.search(r"(?im)^\s*MAC\s*:\s*([0-9a-f]{2}(?::[0-9a-f]{2}){5})\s*$",a)
    if not mac:raise ValueError("Unable to verify chip MAC")
    same_port(port,identity,enumerate_ports)
    b=tool(prefix+["flash-id"])
    size=re.search(r"(?im)^\s*Detected flash size:\s*(\d+)\s*MB\s*$",b)
    if not size or int(size.group(1))!=mib:raise ValueError("Flash size unknown or differs")
    same_port(port,identity,enumerate_ports)
    return mac.group(1).lower()
def prepare(spec,base,port,enumerate_ports=ports,tool=run_tool,now=time.time):
    checked=validate_spec(spec,base)
    identity=bind_port(port,enumerate_ports())
    mac=probe(port,checked["chip"],checked["flash_mib"],identity,enumerate_ports,tool)
    data={"schema":1,"created":int(now()),"port":port,"identity":identity,"mac":mac,"spec":checked}
    return {"plan":data,"fingerprint":fingerprint(data)}
def recheck(document,port,expected,now=time.time):
    if not isinstance(document,dict) or set(document)!={"plan","fingerprint"}:raise ValueError("Invalid prepared plan")
    plan=document["plan"]
    if not isinstance(plan,dict) or set(plan)!={"schema","created","port","identity","mac","spec"} or plan["schema"]!=1 or not integer(plan["created"]):raise ValueError("Invalid schema")
    if not 0<=now()-plan["created"]<=TTL:raise ValueError("Prepared plan expired; probe again")
    if port!=plan["port"] or expected!=document["fingerprint"] or fingerprint(plan)!=expected:raise ValueError("Port or fingerprint mismatch")
    raw=plan["spec"]
    if not isinstance(raw,dict) or set(raw)!={"chip","flash_mib","images"}:raise ValueError("Invalid plan spec")
    spec={**raw,"images":[{k:v for k,v in r.items() if k!="size"} for r in raw["images"]]}
    if validate_spec(spec,Path.cwd())!=raw:raise ValueError("Prepared data changed")
    return plan
def flash(document,port,expected,confirm,enumerate_ports=ports,tool=run_tool,now=time.time,consume=lambda:None):
    plan=recheck(document,port,expected,now)
    if not confirm(plan,expected):raise ValueError("Explicit confirmation missing")
    plan=recheck(document,port,expected,now)
    spec=plan["spec"];identity=plan["identity"]
    with tempfile.TemporaryDirectory(prefix="espwb-plan-") as td:
        args=["--chip",spec["chip"],"--port",port,"write-flash"]
        # Read each checked file into a private temporary copy for the exact write.
        for index,row in enumerate(spec["images"]):
            src=Path(row["file"]);dst=Path(td)/f"{index}.bin";data=src.read_bytes()
            if len(data)!=row["size"] or sha(data)!=row["sha256"]:raise ValueError("Firmware changed")
            dst.write_bytes(data)
            args.extend([hex(row["offset"]),str(dst)])
            if row["role"] in ("bootloader","application"):
                info=tool(["--chip",spec["chip"],"image-info",str(dst)])
                if re.search(r"(?i)(checksum|validation hash|digest).*(invalid|mismatch|failed)",info):raise ValueError("Image integrity check failed")
        if probe(port,spec["chip"],spec["flash_mib"],identity,enumerate_ports,tool)!=plan["mac"]:raise ValueError("Different hardware MAC")
        recheck(document,port,expected,now);same_port(port,identity,enumerate_ports)
        consume() # one-use plan path, even on a failed flash
        same_port(port,identity,enumerate_ports)
        tool(args,timeout=None)
    return {"flashed":True,"port":port,"fingerprint":expected}
def confirm_interactive(plan,expected):
    if not sys.stdin.isatty():raise ValueError("Interactive local terminal confirmation required; no unattended writes")
    print(json.dumps(plan,ensure_ascii=False,indent=2),file=sys.stderr)
    phrase="FLASH "+plan["port"]+" "+expected
    print("Writing four flash areas; old firmware/data may be replaced. Type exact confirmation:\n"+phrase,file=sys.stderr,flush=True)
    return input().strip()==phrase
def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest="action",required=True)
    sub.add_parser("ports")
    inspect=sub.add_parser("inspect-plan");inspect.add_argument("spec")
    prep=sub.add_parser("prepare");prep.add_argument("spec");prep.add_argument("--port",required=True);prep.add_argument("--probe",action="store_true",required=True);prep.add_argument("--out",required=True)
    go=sub.add_parser("flash");go.add_argument("plan");go.add_argument("--confirm-port",required=True);go.add_argument("--confirm-fingerprint",required=True)
    a=parser.parse_args(argv)
    try:
        if a.action=="ports":result={"ports":ports()}
        elif a.action=="inspect-plan":result=validate_spec(load_json(a.spec),Path(a.spec).resolve().parent)
        elif a.action=="prepare":
            result=prepare(load_json(a.spec),Path(a.spec).resolve().parent,a.port)
            with Path(a.out).open("x",encoding="utf-8") as fp:json.dump(result,fp,ensure_ascii=False,indent=2)
        else:
            path=Path(a.plan);doc=load_json(path)
            def consume():
                used=path.with_name(path.name+".used")
                if used.exists() or load_json(path)!=doc:raise ValueError("Plan already used or changed")
                path.rename(used)
            result=flash(doc,a.confirm_port,a.confirm_fingerprint,confirm_interactive,consume=consume)
        print(json.dumps(result,ensure_ascii=False));return 0
    except (ValueError,RuntimeError,OSError,KeyError,TypeError,subprocess.TimeoutExpired) as exc:
        print(json.dumps({"error":str(exc)},ensure_ascii=False));return 1
if __name__=="__main__":sys.exit(main())
