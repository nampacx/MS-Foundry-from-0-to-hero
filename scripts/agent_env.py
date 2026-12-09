"""Create or update the azd environment of an agent project from .env (chapters 09, 16 and 17).

The root `azd up` deploys only the MCP function. The agents are their own azd projects, which provision nothing:
their `azure.ai.*` services deploy into the project that the root `azd up` created.

    python scripts/agent_env.py hosted     # src/azure.yaml: the hosted agents (chapters 09, 17), azd env `stark-hosted`
    python scripts/agent_env.py harness    # src/jarvis-harness/azure.yaml: the Copilot harness (chapter 16), azd env `stark-harness`

The script copies the values those services read from .env into the azd environment.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
PROJECTS = {   # name -> (folder with the azure.yaml, azd environment)
    "hosted": (ROOT / "src", "stark-hosted"),
    "harness": (ROOT / "src" / "jarvis-harness", "stark-harness"),
}
AZD = shutil.which("azd") or "azd"

load_dotenv(ROOT / ".env")


def azd(folder: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    out = subprocess.run([AZD, *args], capture_output=True, text=True, cwd=folder)
    if check and out.returncode != 0:
        sys.exit(f"azd {' '.join(args[:2])} failed:\n{out.stdout}{out.stderr}")
    return out


def main() -> None:
    name = sys.argv[1] if len(sys.argv) > 1 else ""
    if name not in PROJECTS:
        sys.exit(f"Usage: python scripts/agent_env.py {{{'|'.join(PROJECTS)}}}")
    folder, env_name = PROJECTS[name]
    need = ["AZURE_SUBSCRIPTION_ID", "AZURE_RESOURCE_GROUP", "AZURE_LOCATION",
            "STARK_FOUNDRY_ACCOUNT", "STARK_FOUNDRY_PROJECT", "STARK_PROJECT_ENDPOINT", "STARK_CHAT_MODEL"]
    missing = [k for k in need if not os.environ.get(k)]
    if missing:
        sys.exit(f".env has no {', '.join(missing)}. Run `azd up` in the repo root first.")
    e = os.environ
    project_id = (f"/subscriptions/{e['AZURE_SUBSCRIPTION_ID']}/resourceGroups/{e['AZURE_RESOURCE_GROUP']}"
                  f"/providers/Microsoft.CognitiveServices/accounts/{e['STARK_FOUNDRY_ACCOUNT']}"
                  f"/projects/{e['STARK_FOUNDRY_PROJECT']}")
    values = {   # the same names the root infra/azd/main.bicep outputs for the azure.ai.* hosts
        "AZURE_SUBSCRIPTION_ID": e["AZURE_SUBSCRIPTION_ID"],
        "AZURE_RESOURCE_GROUP": e["AZURE_RESOURCE_GROUP"],
        "AZURE_LOCATION": e["AZURE_LOCATION"],
        "AZURE_AI_ACCOUNT_NAME": e["STARK_FOUNDRY_ACCOUNT"],
        "AZURE_AI_PROJECT_NAME": e["STARK_FOUNDRY_PROJECT"],
        "AZURE_AI_PROJECT_ID": project_id,
        "AZURE_AI_PROJECT_ENDPOINT": e["STARK_PROJECT_ENDPOINT"],
        "FOUNDRY_PROJECT_ENDPOINT": e["STARK_PROJECT_ENDPOINT"],
        "STARK_PROJECT_ENDPOINT": e["STARK_PROJECT_ENDPOINT"],
        "STARK_CHAT_MODEL": e["STARK_CHAT_MODEL"],
    }
    for optional in ("STARK_ACCOUNT_ENDPOINT", "STARK_MCP_URL"):   # read by invoice-workflow and morning-briefing
        if e.get(optional):
            values[optional] = e[optional]

    if azd(folder, "env", "select", env_name, check=False).returncode != 0:
        azd(folder, "env", "new", env_name, "--subscription", e["AZURE_SUBSCRIPTION_ID"],
            "--location", e["AZURE_LOCATION"], "--no-prompt")
    for key, value in values.items():
        azd(folder, "env", "set", key, value)
    print(f"azd environment '{env_name}' in {folder.relative_to(ROOT)} is ready ({len(values)} values).")


if __name__ == "__main__":
    main()
