import unittest,tempfile
from pathlib import Path
from workbench import *
class Tests(unittest.TestCase):
 def test_port(self):
  p={"COM4":(1,2,"id","loc","hw","desc")}
  verify_port("COM4",p,p)
  for other in [{},{"COM4":(1,2,"other","loc","hw","desc")},{**p,"COM5":p["COM4"]}]:
   with self.assertRaises(ValueError):verify_port("COM4",p,other)
 def test_ambiguous(self):
  p={"COM4":(1,2,None,None,"hw","desc")}
  with self.assertRaises(ValueError):verify_port("COM4",p,p)
 def test_plan(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/"app.bin";p.write_bytes(b"abc")
   self.assertEqual(len(plan_validate([(0x10000,p)],1024*1024)),1)
   for rows in [[(3,p)],[(0x10000,p),(0x10000,p)],[(1024*1024,p)]]:
    with self.assertRaises(ValueError):plan_validate(rows,1024*1024)
 def test_boards(self):
  self.assertEqual(len(board_rows({"boards":[{"fqbn":"esp32:esp32:esp32c3"},{"fqbn":"arduino:avr:uno"}]})),1)
 def test_cli(self):
  cmd=cmd_upload("arduino-cli","esp32:esp32:esp32c3","folder","build","COM3")
  self.assertIn("COM3",cmd);self.assertNotIn("--erase-all",cmd)
 def test_runner_fake(self):
  app=App.__new__(App);app.q=queue.Queue();app.proc=None
  self.assertIn("fake compiler",app.run([sys.executable,"-c","print('fake compiler')"]))
  with self.assertRaises(RuntimeError):app.run([sys.executable,"-c","raise SystemExit(4)"])
 def test_hashes(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/"file.ino";p.write_text("a");first=sketch_hashes(d);p.write_text("b");self.assertNotEqual(first,sketch_hashes(d))
if __name__=="__main__":unittest.main()
