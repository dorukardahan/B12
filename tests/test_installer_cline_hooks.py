"""The compaction hook for Cline only left copies of whole conversations behind. The installer takes both away."""
from __future__ import annotations

import pytest

from tests.test_installer_leaves_links import _home, _run


@pytest.mark.parametrize("own", [False, True], ids=["of an older B12", "of the user"])
def test_the_old_compaction_hook_goes(own, tmp_path):
    home = _home(tmp_path, "Documents/Cline/Hooks/PreCompact")
    hooks, staging = home / "Documents/Cline/Hooks", home / ".B12/memory-staging"
    hook = "#!/bin/bash\n" + ("echo mine\n" if own else "# B12 ↔ Cline PreCompact hook.\n")
    (hooks / "PreCompact").write_text(hook)
    staging.mkdir(parents=True)
    for name in ("cline-precompact-2026-01-02T03-04-05Z.json", "working-memory.json"):
        (staging / name).write_text("{}")
    out = _run(home, "inject_cline_hooks")
    assert sorted(p.name for p in hooks.iterdir()) == ["PreCompact"] * own + ["TaskStart", "UserPromptSubmit"], out
    assert not own or (hooks / "PreCompact").read_text() == hook
    assert [p.name for p in staging.iterdir()] == ["working-memory.json"]
