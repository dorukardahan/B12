"""The package and the shell installer must support the same embedding runtime."""
from pathlib import Path
import re
import tomllib

ROOT = Path(__file__).resolve().parents[1]


def test_embedding_dependency_is_consistent():
    deps = tomllib.loads((ROOT / 'pyproject.toml').read_text())['project']['dependencies']
    spec, = [d for d in deps if d.startswith('sentence-transformers')]
    assert spec == 'sentence-transformers>=2.2,<7'
    installer = (ROOT / 'install.sh').read_text()
    requirements = re.findall(r'''['"](sentence-transformers[^'"\s]*)['"]''', installer)
    assert len(requirements) == 3 and set(requirements) == {spec}
    assert f"'{spec}'" in (ROOT / 'docs' / 'setup.md').read_text()
