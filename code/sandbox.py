"""sandbox.py - build OS sandbox invocations for a shell tool. Run: python sandbox.py
Linux: bubblewrap (namespaces + bind mounts). macOS: Seatbelt profile for sandbox-exec.
A seccomp filter is applied by a small helper you supply (Codex: codex-linux-sandbox)."""
import shlex, sys, shutil, subprocess

def bwrap_argv(workspace, command, network=False, protect=(".git", ".agents")):
    argv = ["bwrap", "--die-with-parent", "--new-session", "--unshare-pid", "--unshare-ipc",
            "--ro-bind", "/usr", "/usr", "--ro-bind", "/etc", "/etc",
            "--symlink", "usr/bin", "/bin", "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
            "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
            "--bind", workspace, workspace]
    for p in protect:                                   # inside the workspace but read-only
        argv += ["--ro-bind-try", f"{workspace}/{p}", f"{workspace}/{p}"]
    if not network:
        argv.append("--unshare-net")                    # private network namespace: loopback only
    return argv + ["--chdir", workspace, "--", "/bin/sh", "-c", command]

def seatbelt_profile(workspace, network=False):
    return f"""(version 1)
(deny default)
(allow process-exec process-fork signal sysctl-read mach-lookup)
(allow file-read*)
(deny file-read* (subpath (param "HOME_SSH")))
(allow file-write* (subpath "{workspace}") (subpath "/private/tmp"))
(deny file-write* (subpath "{workspace}/.git"))
{"(allow network*)" if network else "(allow network* (remote ip \"localhost:*\"))"}"""

def run(workspace, command, network=False):
    if sys.platform == "darwin":
        return subprocess.run(["sandbox-exec", "-p", seatbelt_profile(workspace, network),
                               "-D", "HOME_SSH=" + str(__import__("pathlib").Path.home() / ".ssh"),
                               "/bin/sh", "-c", command], capture_output=True, text=True)
    return subprocess.run(bwrap_argv(workspace, command, network), capture_output=True, text=True)

if __name__ == "__main__":
    print(shlex.join(bwrap_argv("/work/repo", "pytest -q")))
    if shutil.which("bwrap"):
        r = run("/tmp", "ls ~ ; echo hi > /tmp/x && cat /tmp/x ; ping -c1 -W1 1.1.1.1 || echo 'no network'")
        print(r.returncode, r.stdout, r.stderr[:200])
    else:
        print("(bwrap not installed: argv shown only)")
