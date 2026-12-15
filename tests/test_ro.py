import pytest

from assistant.ro import build


REPO = "/repo"


def test_show_reads_origin_main():
    assert build(["show", "afc/a.java"], REPO) == ["git", "-C", REPO, "show", "origin/main:afc/a.java"]


def test_grep_pattern_cannot_become_an_option():
    argv = build(["grep", "--open-files-in-pager=sh"], REPO)
    assert argv[:4] == ["git", "-C", REPO, "grep"]
    assert argv[argv.index("-e") + 1] == "--open-files-in-pager=sh"
    assert argv[-1] == "origin/main"


def test_grep_with_pathspec_after_double_dash():
    argv = build(["grep", "Foo", "afc/"], REPO)
    assert argv[-2:] == ["--", "afc/"] and "origin/main" in argv


def test_log_and_ls():
    assert build(["log"], REPO) == ["git", "-C", REPO, "log", "--oneline", "-n", "30", "origin/main"]
    assert build(["log", "afc/x"], REPO)[-2:] == ["--", "afc/x"]
    assert build(["ls", "afc"], REPO) == ["git", "-C", REPO, "ls-tree", "--name-only", "origin/main:afc"]


def test_jira_key_validated():
    assert build(["jira", "PTS-6860"], REPO) == ["acli", "jira", "workitem", "view", "PTS-6860"]
    with pytest.raises(ValueError):
        build(["jira", "PTS-1; rm -rf ~"], REPO)


@pytest.mark.parametrize("args", [
    ["show", "--output=/tmp/x"], ["show", "-p"], ["log", "--output=/tmp/x"], ["ls", "-r"],
    ["show"], ["push"], [], ["grep"], ["show", "a\nb"],
])
def test_rejected(args):
    with pytest.raises(ValueError):
        build(args, REPO)
