"""Publish the public demo to a Hugging Face Space (Docker SDK).

    hf auth login                                   # once, with a write token
    python scripts/push_space.py <user>/shoji       # create or update the Space
    python scripts/push_space.py <user>/shoji --model <user>/shoji-gliner-pii-in
    python scripts/push_space.py <user>/shoji --set-groq-secret   # copies GROQ_API_KEY from .env

Uploads only what the image needs (Dockerfile, pyproject, src/, dashboard/; files git
does not ignore), with deploy/huggingface/README.md as the Space's README (its card).
Hugging Face then builds the Dockerfile. ``--model`` bakes a different NER model into the image.

``--set-groq-secret`` stores the Groq key as a Space secret, so the demo's "Send to the LLM"
works; without it the demo still detects and redacts. The key is sent to Hugging Face only
as a secret and is never written into the Space's files.
"""

import argparse
import shutil
import subprocess
import tempfile
from pathlib import Path

from huggingface_hub import HfApi

ROOT = Path(__file__).resolve().parent.parent
INCLUDE = ("Dockerfile", ".dockerignore", "pyproject.toml", "src", "dashboard")


def tracked(paths: tuple[str, ...]) -> list[str]:
    """Files under ``paths`` that git tracks or would track (``.gitignore`` respected)."""
    cmd = ["git", "ls-files", "--cached", "--others", "--exclude-standard", *paths]
    out = subprocess.run(cmd, cwd=ROOT, check=True, capture_output=True, text=True).stdout
    return out.splitlines()


def stage(dest: Path, model: str | None) -> None:
    for rel in tracked(INCLUDE):
        (dest / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, dest / rel)
    shutil.copy2(ROOT / "deploy/huggingface/README.md", dest / "README.md")
    if model:
        dockerfile = dest / "Dockerfile"
        text = dockerfile.read_text()
        old = "ARG SHOJI_ML_MODEL=urchade/gliner_multi_pii-v1"
        if old not in text:
            raise SystemExit("Dockerfile has no default SHOJI_ML_MODEL line to replace")
        dockerfile.write_text(text.replace(old, f"ARG SHOJI_ML_MODEL={model}"))


def groq_key() -> str:
    from shoji.config import Settings

    key = Settings().groq_api_key
    if not key:
        raise SystemExit("GROQ_API_KEY is not set in .env")
    return key


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("space", help="<user>/<space-name>")
    parser.add_argument("--model", help="NER model to bake into the image")
    parser.add_argument("--set-groq-secret", action="store_true")
    args = parser.parse_args()

    api = HfApi()
    api.create_repo(args.space, repo_type="space", space_sdk="docker", exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        stage(Path(tmp), args.model)
        api.upload_folder(
            folder_path=tmp,
            repo_id=args.space,
            repo_type="space",
            delete_patterns="*",  # mirror: drop files no longer in the repo
            commit_message="Update SHOJI demo",
        )
    if args.set_groq_secret:
        api.add_space_secret(args.space, "GROQ_API_KEY", groq_key())
        print("set the GROQ_API_KEY secret")
    print(f"https://huggingface.co/spaces/{args.space}")


if __name__ == "__main__":
    main()
