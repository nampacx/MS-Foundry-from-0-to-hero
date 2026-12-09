"""Build, create and publish the F.R.I.D.A.Y. autopilot blueprint (advanced chapter A2). 🧪 preview, not run live yet.

A Python port of the PowerShell scripts in Microsoft's foundry-samples autopilot sample (build-docker-image-acr,
agent-creation-script, publish-digital-worker). The steps, in order:

  build     copy the skills into src/friday-autopilot, build the image in your registry with `az acr build` (no Docker needed)
  create    a new version of the hosted agent from that image, protocol `activity`, `digital_worker_type: m365`;
            wait until it is `active`; give its default instance identity *Foundry User* on the project; allow Bot Service RBAC
  publish   submit the agent as an autopilot blueprint (`publishAsAutopilot`, `publishScope: Tenant`). A Microsoft 365
            administrator approves it in the admin center. Then someone hires an instance in Teams: that step has no API here.
  status    show the agent, its versions and its identities
  all       build, create, publish

Usage:  python scripts/autopilot.py all            (needs `azd provision` with STARK_ENABLE_AUTOPILOT=true, and `az login`)
Needs:  Owner (or Contributor plus Role Based Access Control Administrator) on the resource group, Foundry User on the project,
        and a tenant in the Frontier preview program with a free Agent 365 license. Details: docs/autopilot.md.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from azure.identity import DefaultAzureCredential
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
AGENT_DIR = ROOT / "src" / "friday-autopilot"
TAG_FILE = AGENT_DIR / ".image-tag"
AZ = shutil.which("az") or "az"
API = "api-version=2025-11-15-preview"
AGENT_NAME = os.environ.get("STARK_AUTOPILOT_NAME", "friday-autopilot")
IMAGE = "friday-autopilot"
FOUNDRY_USER = "53ca6127-db72-4b80-b1b0-d745d6d5456d"   # the role id of Foundry User (formerly Azure AI User)


def need(name: str) -> str:
    """A setting from .env; stop with a hint when it is missing."""
    value = os.environ.get(name, "")
    if not value:
        sys.exit(f"{name} is not set. Run `azd env set STARK_ENABLE_AUTOPILOT true` and `azd provision` (it writes .env).")
    return value


def run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
    """Run a command with the Git Bash path rewriting switched off."""
    return subprocess.run(cmd, text=True, env={**os.environ, "MSYS_NO_PATHCONV": "1"}, **kwargs)


def headers() -> dict[str, str]:
    """Headers for the project data plane: your Entra token for https://ai.azure.com, and the preview feature flag."""
    token = DefaultAzureCredential().get_token("https://ai.azure.com/.default").token
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json", "Foundry-Features": "DigitalWorker=V1Preview"}


def project_url(path: str) -> str:
    """URL under the project endpoint, with the preview API version."""
    return f"{need('STARK_PROJECT_ENDPOINT').rstrip('/')}/{path}?{API}"


def build() -> None:
    """Build the image in the registry (ACR Tasks) and remember its tag."""
    run([sys.executable, str(ROOT / "scripts" / "sync_skills.py")], check=True, capture_output=True)
    registry = need("STARK_ACR_NAME")
    tag = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")   # a unique tag: a version points at exactly this image
    print(f"Building {IMAGE}:{tag} in {registry} ...")
    result = run([AZ, "acr", "build", "--registry", registry, "--image", f"{IMAGE}:{tag}", "--file", "Dockerfile", "."], cwd=AGENT_DIR)
    if result.returncode != 0:
        sys.exit("`az acr build` failed. You need Container Registry Tasks Contributor on the registry (infra/modules/registry.bicep).")
    TAG_FILE.write_text(tag, encoding="utf-8")
    print(f"Image {need('STARK_ACR_LOGIN_SERVER')}/{IMAGE}:{tag}")


def stop_sessions() -> None:
    """Stop the agent's active sessions, so the new version's container starts clean (a step of the sample's scripts)."""
    base = f"{need('STARK_PROJECT_ENDPOINT').rstrip('/')}/agents/{AGENT_NAME}/endpoint/sessions"
    head = {**headers(), "Foundry-Features": "HostedAgents=V1Preview"}
    listing = requests.get(f"{base}?api-version=v1&limit=100", headers=head, timeout=60)
    if not listing.ok:   # 404: the agent does not exist yet
        return
    for session in listing.json().get("data", []):
        if session.get("status") == "active" and session.get("agent_session_id"):
            requests.post(f"{base}/{session['agent_session_id']}:stop?api-version=v1", headers=head, timeout=60)
            print(f"Stopped session {session['agent_session_id']}.")


def lookup_object_id(identity: dict) -> str:
    """The object id of an agent identity: from the API response, else from Graph by client id (a role assignment needs it)."""
    for key in ("principal_id", "object_id", "objectId", "id"):
        if identity.get(key):
            return identity[key]
    client_id = identity.get("client_id", "")
    for cmd in ([AZ, "ad", "sp", "show", "--id", client_id, "--query", "id", "-o", "tsv"],
                [AZ, "rest", "--method", "get", "--url", f"https://graph.microsoft.com/beta/servicePrincipals?$filter=appId eq '{client_id}'",
                 "--query", "value[0].id", "-o", "tsv"]):
        out = run(cmd, capture_output=True).stdout.strip()
        if out and out != "None":
            return out
    return ""


def create() -> dict:
    """Create the agent version, wait for `active`, grant the identity its role and open the endpoint."""
    if not TAG_FILE.exists():
        sys.exit("No image yet. Run `python scripts/autopilot.py build` first.")
    tenant = os.environ.get("AZURE_TENANT_ID") or run([AZ, "account", "show", "--query", "tenantId", "-o", "tsv"],
                                                      capture_output=True).stdout.strip()
    endpoint_config = {"protocols": ["activity"], "protocol_configuration": {"activity": {"enable_m365_public_endpoint": True}}}
    body = {
        "definition": {
            "kind": "hosted",
            "image": f"{need('STARK_ACR_LOGIN_SERVER')}/{IMAGE}:{TAG_FILE.read_text(encoding='utf-8').strip()}",
            "cpu": "2", "memory": "4Gi",
            "environment_variables": {
                "CONNECTIONS__SERVICE_CONNECTION__SETTINGS__AUTHORITY": f"https://login.microsoftonline.com/{tenant}",
                "CONNECTIONS__SERVICE_CONNECTION__SETTINGS__TENANTID": tenant,
                "ModelDeployment": need("STARK_CHAT_MODEL"),
            },
            "container_protocol_versions": [{"protocol": "activity_protocol", "version": "2.0.0"}],
        },
        "metadata": {"enableVnextExperience": "true"},
        "description": "F.R.I.D.A.Y., the invoice desk of Stark Industries, as an autopilot.",
        "agent_endpoint": endpoint_config,
        "digital_worker_type": "m365",
    }
    stop_sessions()
    response = requests.post(project_url(f"agents/{AGENT_NAME}/versions"), headers=headers(), json=body, timeout=120)
    if not response.ok:
        sys.exit(f"Creating the version failed ({response.status_code}): {response.text}")
    version = response.json()
    print(f"Version {version['version']} created, status {version.get('status')}.")

    for _ in range(30):   # up to five minutes
        if version.get("status") in ("active", "failed"):
            break
        time.sleep(10)
        poll = requests.get(project_url(f"agents/{AGENT_NAME}/versions/{version['version']}"), headers=headers(), timeout=60)
        if poll.ok:
            version = poll.json()
        print(f"  status: {version.get('status')}")
    if version.get("status") != "active":
        sys.exit(f"The version is '{version.get('status')}', not active: {json.dumps(version.get('error'))}")

    identity = version.get("instance_identity") or {}
    instance = identity.get("client_id")
    object_id = lookup_object_id(identity)
    if not object_id:
        sys.exit(f"Could not find the object id of the default instance identity. The API returned: {json.dumps(identity)}\n"
                 f"Find it in the Entra admin center (Agent ID, client id {instance}) and run:\n"
                 f"  az role assignment create --assignee-object-id <object id> --assignee-principal-type ServicePrincipal "
                 f"--role {FOUNDRY_USER} --scope <project resource id>")
    scope = (f"/subscriptions/{need('AZURE_SUBSCRIPTION_ID')}/resourceGroups/{need('AZURE_RESOURCE_GROUP')}/providers/"
             f"Microsoft.CognitiveServices/accounts/{need('STARK_FOUNDRY_ACCOUNT')}/projects/{need('STARK_FOUNDRY_PROJECT')}")
    role = run([AZ, "role", "assignment", "create", "--assignee-object-id", object_id, "--assignee-principal-type", "ServicePrincipal",
                "--role", FOUNDRY_USER, "--scope", scope, "-o", "none"], capture_output=True)
    if role.returncode == 0 or "RoleAssignmentExists" in (role.stderr or ""):
        print("Foundry User is assigned to the default instance identity on the project.")
    else:
        sys.exit(f"Could not assign Foundry User: {role.stderr}")

    endpoint_config["authorization_schemes"] = [{"type": "BotServiceRbac"}]
    patch = requests.patch(project_url(f"agents/{AGENT_NAME}"), headers=headers(), json={"agent_endpoint": endpoint_config}, timeout=60)
    if not patch.ok:
        sys.exit(f"Could not set the endpoint authorization ({patch.status_code}): {patch.text}")
    print("Endpoint: Activity protocol with Bot Service RBAC.")
    return version


def publish(app_version: str) -> None:
    """Publish the agent as an autopilot blueprint. A Microsoft 365 administrator approves it next."""
    body = {
        "agentDisplayName": "F.R.I.D.A.Y. invoice desk",
        "publishAsAutopilot": True,
        "publishScope": "Tenant",           # always Tenant for an autopilot
        "appVersion": app_version,
        "canRespondWithoutMention": True,
        "shortDescription": "Reviews supplier invoices that arrive by email.",
        "fullDescription": "Checks the arithmetic, vendor, bank account, duplicates and approval limit of an invoice and answers the sender from its own mailbox.",
        "developerName": "Stark Industries workshop",
        "developerWebsiteUrl": "https://github.com/nampacx/MS-Foundry-from-0-to-hero",
        "privacyUrl": "https://privacy.microsoft.com",
        "termsOfUseUrl": "https://www.microsoft.com/legal/terms-of-use",
    }
    response = requests.post(project_url(f"agents/{AGENT_NAME}/microsoft365/publish"), headers=headers(), json=body, timeout=120)
    if response.ok:
        print("Published. A request is waiting in the Microsoft 365 admin center: Agents > All agents > Requests.")
    elif "version already exists" in response.text:
        print(f"appVersion {app_version} was published before. Use --app-version to publish new display details.")
    else:
        sys.exit(f"Publishing failed ({response.status_code}): {response.text}")


def status() -> None:
    """Print the agent, its latest versions and the identities."""
    agent = requests.get(project_url(f"agents/{AGENT_NAME}"), headers=headers(), timeout=60)
    if not agent.ok:
        sys.exit(f"Agent '{AGENT_NAME}' not found ({agent.status_code}). Run `python scripts/autopilot.py create`.")
    print(json.dumps(agent.json(), indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("step", choices=["build", "create", "publish", "status", "all"])
    parser.add_argument("--app-version", default="1.0.0", help="appVersion of the publish request (a new publish needs a new one)")
    args = parser.parse_args()
    if args.step in ("build", "all"):
        build()
    if args.step in ("create", "all"):
        create()
    if args.step in ("publish", "all"):
        publish(args.app_version)
    if args.step == "status":
        status()


if __name__ == "__main__":
    main()
