import tempfile, unittest, copy, struct
from pathlib import Path
import flash_cli as c
class FlashTest(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
  def image(app=False):
   b=bytearray(256);b[0]=0xe9;b[1]=1;b[12:14]=(5).to_bytes(2,"little")
   if app:b[32:36]=b"\x32\x54\xcd\xab"
   return bytes(b)
  def entry(kind,sub,offset,size):return struct.pack("<HBBII16sI",0x50aa,kind,sub,offset,size,b"",0)
  data=[image(),entry(1,0,0xe000,0x2000)+entry(0,0x10,0x10000,0x140000)+b"\xff"*32,b"\xff"*8192,image(True)]
  self.spec={"chip":"esp32c3","flash_mib":4,"images":[]}
  for role,offset,raw in zip(c.ROLES,[0,0x8000,0xe000,0x10000],data):
   name=role+".bin";(self.root/name).write_bytes(raw)
   self.spec["images"].append(dict(role=role,offset=offset,file=name,sha256=c.sha(raw)))
  self.info=(0x303a,0x1001,"SYNTHETIC","1-2","hw","desc");self.snapshot={"COM7":self.info};self.calls=[]
 def enum(self):return self.snapshot
 def tool(self,args,timeout=45):
  self.calls.append(args)
  if args[-1]=="read-mac":return "MAC: 11:22:33:44:55:66\n"
  if args[-1]=="flash-id":return "Detected flash size: 4MB\n"
  return "ok"
 def plan(self):return c.prepare(self.spec,self.root,"COM7",self.enum,self.tool,lambda:100)
 def flash(self,p,confirm=lambda *_:True,now=lambda:101):
  return c.flash(p,"COM7",p["fingerprint"],confirm,self.enum,self.tool,now)
 def test_success(self):
  p=self.plan();self.assertTrue(self.flash(p)["flashed"])
  self.assertEqual(sum("write-flash" in a for a in self.calls),1)
  self.assertFalse(any("--force" in a or "erase-flash" in a for a in self.calls))
 def test_corrupt(self):
  p=self.plan();(self.root/"application.bin").write_bytes(b"changed")
  with self.assertRaises(ValueError):self.flash(p)
  self.assertFalse(any("write-flash" in a for a in self.calls))
 def test_bad_target(self):
  s=copy.deepcopy(self.spec);s["chip"]="esp32s3"
  with self.assertRaises(ValueError):c.validate_spec(s,self.root)
 def test_wrong_partition(self):
  s=copy.deepcopy(self.spec);s["images"][3]["offset"]=0x20000
  with self.assertRaises(ValueError):c.validate_spec(s,self.root)
 def test_no_serial(self):
  self.snapshot={"COM7":(1,2,None,"loc","hw","desc")}
  with self.assertRaises(ValueError):self.plan()
 def test_changed_port(self):
  p=self.plan();self.snapshot={"COM8":self.info}
  with self.assertRaises(ValueError):self.flash(p)
 def test_other_board(self):
  p=self.plan();self.snapshot={"COM7":(1,2,"other","loc","hw","desc")}
  with self.assertRaises(ValueError):self.flash(p)
 def test_ambiguous(self):
  self.snapshot["COM8"]=self.info
  with self.assertRaises(ValueError):self.plan()
 def test_expired(self):
  p=self.plan()
  with self.assertRaises(ValueError):self.flash(p,now=lambda:701)
 def test_rejected(self):
  p=self.plan()
  with self.assertRaises(ValueError):self.flash(p,confirm=lambda *_:False)
  self.assertFalse(any("write-flash" in a for a in self.calls))
 def test_mutated_plan(self):
  p=self.plan();p["plan"]["port"]="COM4"
  with self.assertRaises(ValueError):self.flash(p)
 def test_different_mac(self):
  p=self.plan()
  def tool(args,timeout=45):
   if args[-1]=="read-mac":return "MAC: 00:00:00:00:00:00"
   return self.tool(args,timeout)
  with self.assertRaises(ValueError):c.flash(p,"COM7",p["fingerprint"],lambda *_:True,self.enum,tool,lambda:101)
  self.assertFalse(any("write-flash" in a for a in self.calls))
 def test_bad_size(self):
  def tool(args,timeout=45):
   if args[-1]=="flash-id":return "Detected flash size: 8MB"
   return self.tool(args,timeout)
  with self.assertRaises(ValueError):c.prepare(self.spec,self.root,"COM7",self.enum,tool,lambda:100)
if __name__=="__main__":unittest.main()
