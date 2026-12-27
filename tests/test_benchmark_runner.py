"""benchmarks/locomo/run_full_matrix.sh keeps what was measured before."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "benchmarks" / "locomo" / "run_full_matrix.sh"

# stands in for eval_b12.py: progress lines first, then the JSON, as the real one prints it
EVAL = '''
import json, sys
a = dict(zip(sys.argv[1::2], sys.argv[2::2])); cell = a["--mode"] + "-" + a["--search"]
print("Loading LoCoMo dataset...")
print(json.dumps({"results": {cell: {"recall@1": .1, "recall@3": .2, "recall@5": .3, "token_f1": .4, "mrr": .5}}}, indent=2))
'''


def _checkout(tmp_path):
    folder = tmp_path / "benchmarks" / "locomo"
    folder.mkdir(parents=True)
    shutil.copy(RUNNER, folder)
    (folder / "eval_b12.py").write_text(EVAL)
    (folder / "results-v11.67.json").write_text('{"version": "11.67.0", "results": "measured in May"}\n')
    (tmp_path / "package.json").write_text('{"version": "12.3.4"}')
    return folder


def _run(folder, *args):
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    env = {"PATH": "/usr/bin:/bin", "HOME": str(folder), "TMPDIR": str(folder.parent), "B12_BENCH_PYTHON": sys.executable}
    done = subprocess.run(["bash", str(folder / RUNNER.name), *args], env=env, capture_output=True, text=True, timeout=60)
    kept = all((folder / name).read_bytes() == data for name, data in before.items())
    return done, kept, sorted(p.name for p in folder.iterdir() if p.name not in before)


def test_without_the_data_it_says_so_and_writes_nothing(tmp_path):
    folder = _checkout(tmp_path)
    done, kept, new = _run(folder)
    assert done.returncode == 1 and kept and new == []
    assert "locomo10.json is missing" in done.stderr and "github.com/snap-research/locomo" in done.stderr
    done, kept, new = _run(folder, str(folder / "results-v11.67.json"))   # also when the file is named
    assert done.returncode == 1 and kept and new == []


def test_a_run_gets_a_file_of_its_own_version(tmp_path):
    folder = _checkout(tmp_path)
    (folder / "locomo10.json").write_text("[]")
    done, kept, new = _run(folder)
    assert done.returncode == 0, done.stderr
    assert kept and new == ["results-v12.3.4.json"]
    result = json.loads((folder / new[0]).read_text())
    assert result["version"] == "12.3.4" and len(result["results"]) == 9
