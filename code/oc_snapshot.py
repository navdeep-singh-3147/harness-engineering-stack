"""Model of OpenCode's snapshot store: a separate git directory per
(project, worktree) that captures the work tree as tree objects, without
touching the user's own .git, index or history."""
import hashlib, os, subprocess, tempfile

def git(gitdir, work, *args, inp=None):
    env = dict(os.environ, GIT_DIR=gitdir, GIT_WORK_TREE=work,
               GIT_AUTHOR_NAME="snap", GIT_AUTHOR_EMAIL="s@x",
               GIT_COMMITTER_NAME="snap", GIT_COMMITTER_EMAIL="s@x")
    return subprocess.run(["git", *args], cwd=work, env=env, input=inp,
                          capture_output=True, text=True, check=True).stdout.strip()

class Snapshots:
    def __init__(self, data_dir, project_id, worktree):
        h = hashlib.sha1(worktree.encode()).hexdigest()[:12]
        self.gitdir = os.path.join(data_dir, "snapshot", project_id, h)
        self.work = worktree
        if not os.path.exists(self.gitdir):
            subprocess.run(["git", "init", "-q", "--bare", self.gitdir], check=True)
    def capture(self):                      # stage everything, write a tree; no commit, no branch
        git(self.gitdir, self.work, "add", "-A", ".")
        return git(self.gitdir, self.work, "write-tree")
    def files(self, a, b):                  # which files changed between two snapshots
        return git(self.gitdir, self.work, "diff", "--name-status", a, b).splitlines()
    def restore(self, tree):                # put the work tree back to a snapshot
        git(self.gitdir, self.work, "read-tree", tree)
        git(self.gitdir, self.work, "checkout-index", "-a", "-f")
        cur = set(git(self.gitdir, self.work, "ls-files").splitlines())
        for root, _, fs in os.walk(self.work):   # remove files the snapshot did not have
            for f in fs:
                p = os.path.relpath(os.path.join(root, f), self.work)
                if p not in cur and not p.startswith(".git"):
                    os.remove(os.path.join(root, f))

if __name__ == "__main__":
    data, work = tempfile.mkdtemp(), tempfile.mkdtemp()
    open(os.path.join(work, "app.py"), "w").write("print('v1')\n")
    s = Snapshots(data, "proj1", work)
    before = s.capture()
    print("step 1 snapshot", before[:10], "| user .git exists:", os.path.exists(os.path.join(work, ".git")))
    # the agent edits one file and creates another during a step
    open(os.path.join(work, "app.py"), "w").write("print('v2')\n")
    open(os.path.join(work, "notes.md"), "w").write("scratch\n")
    after = s.capture()
    print("step 2 snapshot", after[:10])
    print("changed in step:", s.files(before, after))
    s.restore(before)
    print("after revert:", sorted(os.listdir(work)), open(os.path.join(work, "app.py")).read().strip())
