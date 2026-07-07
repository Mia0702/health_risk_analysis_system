from __future__ import annotations

from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
GITIGNORE_PATH = PROJECT_ROOT / ".gitignore"


def _relative(path: Path) -> str:
    return path.relative_to(PROJECT_ROOT).as_posix()


def find_env_files() -> list[Path]:
    ignored_parts = {".git", ".venv", "venv", "env", "__pycache__"}
    env_files: list[Path] = []

    for path in PROJECT_ROOT.rglob(".env*"):
        if any(part in ignored_parts for part in path.parts):
            continue
        if path.is_file():
            env_files.append(path)

    return sorted(env_files, key=lambda item: _relative(item))


def gitignore_lines() -> set[str]:
    if not GITIGNORE_PATH.exists():
        return set()

    return {
        line.strip()
        for line in GITIGNORE_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }


def main() -> None:
    env_files = find_env_files()
    ignore_rules = gitignore_lines()

    real_env_files = [
        path for path in env_files if path.name.startswith(".env") and path.name != ".env.example"
    ]

    required_ignore_rules = {
        ".env",
        ".env.*",
        "!.env.example",
        "**/.env",
        "**/.env.*",
        "!**/.env.example",
    }

    print("Found env files:")
    if env_files:
        for path in env_files:
            print(f"- {_relative(path)}")
    else:
        print("- none")

    print()
    print("Git ignore status:")
    print(f"- .env ignored: {'yes' if {'.env', '**/.env'} & ignore_rules else 'no'}")
    print(
        "- .env.example allowed: "
        f"{'yes' if {'!.env.example', '!**/.env.example'} & ignore_rules else 'no'}"
    )
    print(
        "- required .env rules present: "
        f"{'yes' if required_ignore_rules.issubset(ignore_rules) else 'no'}"
    )

    print()
    print("Real .env files:")
    if real_env_files:
        for path in real_env_files:
            print(f"- {_relative(path)}")
    else:
        print("- none")

    print()
    print("Warning:")
    print("請確認所有真實 API Key 不要提交到 GitHub。")


if __name__ == "__main__":
    main()
