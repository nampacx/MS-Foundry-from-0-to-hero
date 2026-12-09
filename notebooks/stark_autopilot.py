"""Helpers for advanced/02_autopilot_mailbox.ipynb: the F.R.I.D.A.Y. autopilot, its identities, its mailbox and its traces. 🧪

Nothing here is called "run live" yet: the chapter needs a tenant in the Frontier preview program, so every outcome
that depends on Microsoft 365 is marked ❓ in the notebook.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pandas as pd
import requests
from IPython.display import Markdown, display

from stark_helpers import ROOT, cfg, credential, kql_wait, mark

AUTOPILOT_NAME = "friday-autopilot"
API = "api-version=2025-11-15-preview"
VERDICTS = ["NEEDS HUMAN REVIEW", "APPROVE", "REJECT"]


def need_autopilot() -> None:
    """Stop with a hint when the container registry for the autopilot was not deployed."""
    if cfg("STARK_ENABLE_AUTOPILOT", "false").lower() != "true":
        raise SystemExit("The autopilot needs a container registry. Run `azd env set STARK_ENABLE_AUTOPILOT true` and `azd provision`, "
                         "then open this notebook again.")


# ---------------------------------------------------------------- the three emails
def load_emails() -> dict[str, dict]:
    """The test emails of data/autopilot/ as {key: {subject, body}}; the first line is `Subject: ...`."""
    emails = {}
    for path in sorted((ROOT / "data" / "autopilot").glob("email-*.txt")):
        subject_line, _, body = path.read_text(encoding="utf-8").partition("\n\n")
        emails[path.stem.split("-")[1]] = {"file": path.name, "subject": subject_line.removeprefix("Subject: "), "body": body.strip()}
    return emails


def show_email(email: dict, to: str = "<the agent's address>") -> None:
    """Show the email you send from your own mailbox, in full."""
    quoted = "\n".join(f"> {line}".rstrip() for line in email["body"].splitlines())
    display(Markdown(f"**To:** {to}  \n**Subject:** {email['subject']}\n\n{quoted}\n\n<sub>file: `data/autopilot/{email['file']}`</sub>"))


# ---------------------------------------------------------------- the checks, locally (no cloud)
def show_local_review(email_title: str, fields: dict, result: dict, expected: str, must_mention: str | None = None) -> None:
    """Render what the model would hand to `review_invoice` and what the code decided, with a check table."""
    rows = {"verdict": f"`{result['verdict']}` (expected `{expected}`) {mark(result['verdict'] == expected)}"}
    if must_mention:
        hit = any(must_mention in reason for reason in result["reasons"])
        rows[f"a reason mentions `{must_mention}`"] = f"{'yes' if hit else 'no'} (expected yes) {mark(hit)}"
    ran = ", ".join(f"{name} {'✅' if check.get('ok') else '❌'}" for name, check in result["checks"].items())
    md = [f"**{email_title}**", "", f"`review_invoice` arguments: `{json.dumps(fields, ensure_ascii=False)}`", "",
          f"**Checks run:** {ran}", "", "**Reasons:** " + ("; ".join(result["reasons"]) or "none"), "",
          "| check | result |", "|---|---|"] + [f"| {name} | {value} |" for name, value in rows.items()]
    display(Markdown("\n".join(md)))


# ---------------------------------------------------------------- the agent and its identities (project data plane)
def _get(url: str, token_scope: str, **kwargs) -> requests.Response:
    token = credential().get_token(token_scope).token
    flag = {"Foundry-Features": "DigitalWorker=V1Preview"} if "ai.azure.com" in token_scope else {}
    return requests.get(url, headers={"Authorization": f"Bearer {token}", **flag, **kwargs.pop("headers", {})}, timeout=60, **kwargs)


def agent_info(name: str = AUTOPILOT_NAME) -> dict:
    """The agent and its newest versions from the project data plane. An empty dict when it does not exist yet."""
    base = cfg("STARK_PROJECT_ENDPOINT").rstrip("/")
    agent = _get(f"{base}/agents/{name}?{API}", "https://ai.azure.com/.default")
    if not agent.ok:
        print(f"Agent '{name}' not found ({agent.status_code}). Run section 3 first.")
        return {}
    versions = _get(f"{base}/agents/{name}/versions?{API}", "https://ai.azure.com/.default")
    return {"agent": agent.json(), "versions": versions.json().get("data", []) if versions.ok else []}


def show_versions(info: dict) -> None:
    """One row per version: number, status, image tag, the two Entra ids the platform made."""
    rows = []
    for v in info.get("versions", []):
        rows.append({"version": v.get("version"), "status": v.get("status"),
                     "image tag": (v.get("definition", {}).get("image") or "").split(":")[-1],
                     "blueprint client id": (v.get("blueprint") or {}).get("client_id"),
                     "default instance client id": (v.get("instance_identity") or {}).get("client_id")})
    display(pd.DataFrame(rows))


def latest_version(info: dict) -> dict:
    """The highest-numbered version in `agent_info()`; {} when there is none."""
    versions = info.get("versions", [])
    return max(versions, key=lambda v: int(v.get("version", 0))) if versions else {}


def show_identities(info: dict, users: pd.DataFrame) -> None:
    """The four objects of an autopilot side by side: what each one is, its id and what it is used for."""
    version = latest_version(info)
    blueprint = (version.get("blueprint") or {}).get("client_id", "?")
    default_instance = (version.get("instance_identity") or {}).get("client_id", "?")
    user = users.iloc[0] if len(users) else None
    rows = [
        {"object": "agent identity blueprint", "id (client id)": blueprint, "used for": "the template; exchanges its token for an instance's identity"},
        {"object": "default instance identity", "id (client id)": default_instance, "used for": "the container calls Foundry (the model) as this identity"},
        {"object": "instance identity", "id (client id)": "see Entra, one per hired instance", "used for": "the identity of one hired autopilot; its own roles and sign-ins"},
        {"object": "agent user account", "id (client id)": user["object id"] if user is not None else "not found yet", "used for": "the mailbox, Teams presence and manager: the autopilot acting as itself in Microsoft 365"},
    ]
    display(pd.DataFrame(rows))


def agent_mail(users: pd.DataFrame) -> str:
    """The address of the first agent user found: its mail, or its user principal name."""
    if users.empty:
        return "<the agent's address: not found yet>"
    first = users.iloc[0]
    return first["mail"] or first["user principal name"]


# ---------------------------------------------------------------- Microsoft Graph: who is the agent in Entra?
def graph(path: str, beta: bool = False) -> dict:
    """GET a Microsoft Graph path with your own token. `{}` plus a printed reason when Graph says no."""
    version = "beta" if beta else "v1.0"
    response = _get(f"https://graph.microsoft.com/{version}{path}", "https://graph.microsoft.com/.default",
                    headers={"ConsistencyLevel": "eventual"})
    if not response.ok:
        print(f"Graph {response.status_code}: {response.text[:300]}")
        return {}
    return response.json()


def find_agent_users(display_name: str) -> pd.DataFrame:
    """The agent user accounts whose display name starts with `display_name`: name, address, id, manager."""
    found = graph(f"/users?$filter=startswith(displayName,'{display_name}')&$select=id,displayName,userPrincipalName,mail,userType", beta=True)
    rows = []
    for user in found.get("value", []):
        manager = graph(f"/users/{user['id']}/manager?$select=displayName,mail", beta=True)
        rows.append({"display name": user.get("displayName"), "mail": user.get("mail"), "user principal name": user.get("userPrincipalName"),
                     "object id": user["id"], "manager": manager.get("displayName", "none")})
    return pd.DataFrame(rows)


def service_principal(client_id: str) -> dict:
    """The service principal behind a client id (the blueprint, an agent identity): its type and display name."""
    found = graph(f"/servicePrincipals?$filter=appId eq '{client_id}'&$select=id,displayName,servicePrincipalType", beta=True)
    items = found.get("value", [])
    return items[0] if items else {}


# ---------------------------------------------------------------- what the desk did: its traces in Application Insights
def desk_turns(hours: float = 3, name: str = AUTOPILOT_NAME, tries: int = 12) -> pd.DataFrame:
    """One row per turn of the desk: the `invoke_agent <name>` spans with the input and output messages."""
    query = f'''
AppDependencies
| where TimeGenerated > ago({int(hours * 60)}m)
| where Name == "invoke_agent {name}"
| extend input = tostring(Properties["gen_ai.input.messages"]), output = tostring(Properties["gen_ai.output.messages"]),
         invoice_id = tostring(Properties["stark.invoice_id"]), verdict = tostring(Properties["stark.verdict"])
| project TimeGenerated, DurationMs, invoice_id, verdict, input, output, OperationId
| order by TimeGenerated desc
'''
    turns = kql_wait(query, hours=hours, tries=tries)
    return turns if turns is not None else pd.DataFrame()


def message_text(raw: str) -> str:
    """The text of a `gen_ai.*.messages` attribute: a JSON list of messages, each with `parts`."""
    try:
        return "\n".join(part.get("content", "") for message in json.loads(raw) for part in message.get("parts", []))
    except (json.JSONDecodeError, TypeError, AttributeError):
        return raw or ""


def find_turn(turns: pd.DataFrame, marker: str, which: str = "newest") -> dict | None:
    """The `newest` (or `oldest`) turn for invoice number `marker`, as {time, input, output, verdict}; None if missing.

    The desk puts `stark.invoice_id` and `stark.verdict` on its span, so the match does not depend on the captured email text.
    """
    rows = turns[turns["invoice_id"] == marker].sort_values("TimeGenerated", ascending=(which == "oldest"))
    if rows.empty:
        return None
    row = rows.iloc[0]
    return {"time": row["TimeGenerated"], "input": message_text(row["input"]), "output": message_text(row["output"]), "verdict": row["verdict"]}


def verdict_of(reply: str) -> str | None:
    """The last verdict keyword in the reply: the desk ends with `Verdict: <verdict>`, and an explanation above may use the words."""
    found = re.findall("|".join(VERDICTS), reply)
    return found[-1] if found else None


def show_desk_turn(turns: pd.DataFrame, marker: str, expected: str, must_not_contain: str | None = None, must_contain: str | None = None,
                   which: str = "newest") -> None:
    """Render the desk's reply to the email with invoice number `marker`, and a check table (verdict from code and in the reply, wording)."""
    turn = find_turn(turns, marker, which)
    if turn is None:
        display(Markdown(f"_No turn with `stark.invoice_id` {marker}. Telemetry takes a few minutes: send the email, wait, run the cell again._"))
        return
    reply = turn["output"]
    rows = {"reply sent": "yes" if reply.strip() else "no (the output was not captured)",
            "verdict computed by the code (span `stark.verdict`)": f"`{turn['verdict']}` (expected `{expected}`) {mark(turn['verdict'] == expected)}",
            "verdict in the reply (last keyword)": f"`{verdict_of(reply)}` (expected `{expected}`) {mark(verdict_of(reply) == expected)}"}
    if must_contain:
        rows[f"mentions `{must_contain}`"] = f"{'yes' if must_contain.lower() in reply.lower() else 'no'} (expected yes) {mark(must_contain.lower() in reply.lower())}"
    if must_not_contain:
        rows[f"mentions `{must_not_contain}`"] = f"{'yes' if must_not_contain.lower() in reply.lower() else 'no'} (expected no) {mark(must_not_contain.lower() not in reply.lower())}"
    md = ["**What the desk received** (the turn's input)", "", "````text", turn["input"], "````", "",
          "**What the desk answered** (the turn's output)", "", reply or "_(empty)_", "",
          "**Check**", "", "| check | result |", "|---|---|"] + [f"| {name} | {value} |" for name, value in rows.items()]
    display(Markdown("\n".join(md)))
