import os
import subprocess
import sys


def test_cli_loads_dotenv_before_provider_urls_and_preserves_exports(tmp_path):
    (tmp_path / ".env").write_text(
        "UNSLOTH_STUDIO_URL=https://studio.example.test/v1/\n"
        "UNSLOTH_API_KEY='sample-local-key'\n"
        "OLLAMA_BASE_URL=http://file.example.test\n"
    )
    env = {**os.environ, "OLLAMA_BASE_URL": "http://exported.example.test"}
    for name in ("UNSLOTH_STUDIO_URL", "UNSLOTH_API_KEY"):
        env.pop(name, None)
    script = """
import sys
from crucible import cli

def commands():
    from crucible import providers
    assert providers.UNSLOTH_BASE_URL == 'https://studio.example.test/v1'
    assert providers.OLLAMA_BASE_URL == 'http://exported.example.test'
    assert providers.unsloth_headers()['Authorization'] == 'Bearer sample-local-key'
    return {'run': lambda: None}

cli._commands = commands
sys.argv = ['crucible', 'run']
cli.main()
"""
    subprocess.run([sys.executable, "-c", script], cwd=tmp_path, env=env, check=True)
