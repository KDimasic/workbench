import os, subprocess,tempfile,unittest
from pathlib import Path
from git_backend import Git,GitError,safe_url,secret_path
class TestGit(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        base=Path(self.temp.name); self.remote=base/'remote.git'; self.repo=base/'repo'
        subprocess.run(['git','init','--bare','--initial-branch=main',str(self.remote)],check=True,capture_output=True)
        self.g=Git(test_local=True); self.g.clone(str(self.remote),self.repo); self.g.path=self.repo
        self.g.run('config','user.name','Local Fixture'); self.g.run('config','user.email','fixture@example.invalid')
        (self.repo/'main.ino').write_text('void setup() {}\n')
        self.g.stage(['main.ino']); self.g.commit('first'); self.g.run('push','-u','origin','main')
    def test_graph(self):
        self.assertIn('first',self.g.history()); self.assertIn('main',self.g.details())
    def test_stage_and_push(self):
        (self.repo/'main.ino').write_text('void loop() {}\n')
        self.assertIn('loop',self.g.diff('main.ino')); self.g.stage(['main.ino'])
        self.assertIn('loop',self.g.diff('main.ino',True)); self.g.commit('second')
        self.g.push(self.g.upstream()); self.assertIn('впереди 0',self.g.details())
    def test_secret(self):
        (self.repo/'.env').write_text('fake=test')
        with self.assertRaises(GitError):self.g.stage(['.env'])
        self.assertEqual(self.g.staged(),[])
    def test_dirty_and_changed_remote(self):
        expected=self.g.upstream(); (self.repo/'main.ino').write_text('dirty')
        with self.assertRaises(GitError):self.g.pull(expected)
        with self.assertRaises(GitError):self.g.push(expected)
    def test_detached(self):
        self.g.run('checkout','--detach')
        with self.assertRaises(GitError):self.g.upstream()
    def test_urls(self):
        self.assertTrue(safe_url('https://github.com/Test/repo.git'))
        for x in ('https://github.com/Test/..','https://token@github.com/u/r','https://github.com.evil/u/r','file:///tmp/x'):
            self.assertFalse(safe_url(x))
    def test_pull(self):
        other=self.repo.parent/'other'; g=Git(test_local=True); g.clone(str(self.remote),other); g.path=other
        g.run('config','user.name','Fixture');g.run('config','user.email','fixture@example.invalid')
        (other/'README.md').write_text('next');g.stage(['README.md']);g.commit('third');g.push(g.upstream())
        self.g.pull(self.g.upstream());self.assertEqual((self.repo/'README.md').read_text(),'next')
if __name__=='__main__':unittest.main()
