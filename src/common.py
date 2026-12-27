def fail(message):
    sys.exit(f"cost-blame: {message}")


def git(*arguments, check=True):
    # Reading a repo must not change it or run its hooks.
    result = subprocess.run(
        ["git", *GIT_WITHOUT_HOOKS, *arguments], capture_output=True, encoding="utf-8",
        errors="replace", env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})
    if check and result.returncode != 0:
        fail(result.stderr.strip() or "git failed")
    return result.stdout


def repo_root():
    return os.path.realpath(git("rev-parse", "--show-toplevel").strip())


def profile_path(kind):
    # Lives inside .git, so it can never be committed by accident. The common folder is
    # shared by all worktrees, so results outlive the temporary ones --commits makes.
    git_folder = os.path.abspath(git("rev-parse", "--git-common-dir").strip())
    return os.path.join(git_folder, "cost-blame", f"{kind}.json")


def write_json(path, data):
    # Replaces the file in one step, so Ctrl-C cannot leave half a file behind.
    os.makedirs(os.path.dirname(path), exist_ok=True)
    unfinished_path = f"{path}.{os.getpid()}.tmp"
    with open(unfinished_path, "w") as output:
        json.dump(data, output)
    os.replace(unfinished_path, path)


def printable(text):
    """Keeps text from a commit from controlling the terminal."""
    return "".join(character if character.isprintable() else "?" for character in text)


def split_lines(text):
    # Unlike splitlines(), only counts the line breaks that Python and git count.
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    return lines


def load_history(path=None):
    path = path or profile_path("history")
    if not os.path.isfile(path):
        return []
    with open(path) as source:
        return json.load(source)


def current_version(root):
    """Describes the code being measured: a commit, or uncommitted edits on top of one."""
    details = git("-C", root, "log", "-1", "--format=%H%x00%ct%x00%an%x00%s", check=False).strip()
    if not details:
        return {"commit": "", "dirty": True, "time": 0, "author": "", "subject": ""}
    commit, commit_time, author, subject = details.split("\0")
    changes = git("-C", root, "status", "--porcelain", "--untracked-files=no")
    return {
        "commit": commit,
        "dirty": bool(changes.strip()),
        "time": int(commit_time),
        "author": author,
        "subject": subject,
    }


def file_hash(path):
    with open(path, "rb") as source:
        return hashlib.sha256(source.read()).hexdigest()


