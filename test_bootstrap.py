import tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import bootstrap as b
class BootstrapTest(unittest.TestCase):
 def test_existing(self):
  called=[]
  b.ensure_tools(lambda args:called.append(args),lambda n:True,lambda n:None)
  self.assertEqual(called,[])
 def test_missing_install(self):
  installed=set();called=[]
  def run(args):
   called.append(args);installed.add({"ArduinoSA.CLI":"arduino-cli","Git.Git":"git"}[args[3]])
   return SimpleNamespace(returncode=0)
  b.ensure_tools(run,lambda n:n in installed,lambda n:"winget.exe")
  self.assertEqual(len(called),2);self.assertTrue(all("--exact" in c and "--no-upgrade" in c and "--source" in c for c in called))
 def test_errors(self):
  with self.assertRaises(RuntimeError):b.ensure_tools(lambda a:None,lambda n:False,lambda n:None)
  with self.assertRaises(RuntimeError):b.ensure_tools(lambda a:SimpleNamespace(returncode=1),lambda n:False,lambda n:"winget")
  with self.assertRaises(RuntimeError):b.ensure_tools(lambda a:SimpleNamespace(returncode=0),lambda n:False,lambda n:"winget")
  with self.assertRaises(ValueError):b.winget_args("winget","untrusted")
 def test_stage_uninstall(self):
  with tempfile.TemporaryDirectory() as tmp:
   src=Path(tmp)/"source";src.mkdir();dst=Path(tmp)/"install"
   (src/"workbench.py").write_text("original");(src/"README.md").write_text("guide")
   with patch.object(b,"OWN",("workbench.py","README.md")):
    b.stage(src,dst);b.stage(src,dst)
    (dst/"project.ino").write_text("keep me");(dst/"workbench.py").write_text("owner edit")
    with self.assertRaises(RuntimeError):b.stage(src,dst)
    self.assertFalse(b.uninstall(dst,lambda _: "no"));self.assertTrue((dst/"README.md").exists())
    self.assertTrue(b.uninstall(dst,lambda _: "REMOVE"));self.assertFalse((dst/"README.md").exists())
    self.assertEqual((dst/"project.ino").read_text(),"keep me");self.assertEqual((dst/"workbench.py").read_text(),"owner edit")
 def test_unowned_target(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);(root/"project.ino").write_text("x")
   with self.assertRaises(RuntimeError):b.stage(root,root)
   with self.assertRaises(RuntimeError):b.safe(root,".venv/../..")
if __name__=="__main__":unittest.main()
