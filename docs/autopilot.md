# 🪪 18 · Autopilots: a hosted agent with its own identity and mailbox

> 💡 **TL;DR:** An **autopilot** is a Foundry hosted agent that also has an Entra **agent user account**. That account gives it its own email address, calendar, Teams presence and a manager, so it acts in Microsoft 365 **as itself**, not on behalf of a user. You build a **blueprint**; people **hire instances** from it, each with its own identity. 🧪 Preview: it needs a tenant in the Frontier program and a Microsoft 365 administrator. ❓ Nothing in this doc that touches Microsoft 365 was run live.

| | Assistive | Background service | Autopilot |
|---|---|---|---|
| Identity | agent identity + signed-in user | agent identity | agent identity **+ agent user account** |
| Acts in Microsoft 365 | only as that user | no | yes, as itself |
| Works without a user present | no | yes | yes |
| Agent types that can be one | prompt, hosted | prompt, hosted | **hosted only** |

Hands-on: [notebooks/advanced/02_autopilot_mailbox.ipynb](../notebooks/advanced/02_autopilot_mailbox.ipynb) (chapter A2). Code: [src/friday-autopilot](../src/friday-autopilot).

---

## 🗺️ The big picture

```mermaid
flowchart LR
  B[autopilot.py build<br/>az acr build] --> V[autopilot.py create<br/>hosted agent version<br/>Activity protocol]
  V --> P[autopilot.py publish<br/>publishAsAutopilot]
  P --> A[Administrator approves<br/>M365 admin center]
  A --> H[Hire an instance<br/>Teams, Agents for your team]
  H --> I[Instance: agent identity<br/>+ agent user account + mailbox]
  M[Email to the mailbox] --> I
  I --> C[Container: invoice desk<br/>Responses API + tools]
  C --> R[Reply from the mailbox]
```

---

## 1 · Who is who

Four Entra objects take part. They are not interchangeable.

| Object | Is a | Holds | In this repo |
|---|---|---|---|
| **Agent identity blueprint** | application | the template and its credential; may only impersonate its own identities | created when the agent is created |
| **Agent identity** (default instance) | service principal | the permissions the *container* authenticates with | gets *Foundry User* on the project from [autopilot.py](../scripts/autopilot.py); [agent.py](../src/friday-autopilot/agent.py) calls the model as it |
| **Agent identity** (hired instance) | service principal | one per hire, its own roles and sign-ins | created by the hire |
| **Agent user account** | user | display name, manager, user principal name, mailbox, Teams presence | created by the hire; one per instance, one license |

Rules from Microsoft Learn that matter:

- The agent user account has no password. It can only sign in with a token issued to its parent agent identity.
- The parent link is 1:1 and cannot change. A user account cannot be shared between identities.
- A tool is not access. A mailbox does not let the agent send mail, and a SharePoint tool opens no site.
- An agent user account created only through Graph has **no** Microsoft 365 mailbox. Create it by hiring in Teams.

---

## 2 · Build the blueprint

[scripts/autopilot.py](../scripts/autopilot.py) is a Python port of the PowerShell scripts in Microsoft's [autopilot sample](https://github.com/microsoft-foundry/foundry-samples/tree/main/samples/python/foundry-autopilot-agent).

| Step | Command | What it does |
|---|---|---|
| Registry | `azd env set STARK_ENABLE_AUTOPILOT true && azd provision` | [registry.bicep](../infra/modules/registry.bicep): a Basic registry without admin password, *AcrPull* for the project, *Container Registry Tasks Contributor* for you |
| Build | `python scripts/autopilot.py build` | copies the skills in, runs `az acr build` with a timestamp tag |
| Create | `python scripts/autopilot.py create` | a hosted version with `container_protocol_versions: activity_protocol`, `digital_worker_type: m365`; waits for `active`; grants *Foundry User*; sets `BotServiceRbac` on the endpoint |
| Publish | `python scripts/autopilot.py publish` | `publishAsAutopilot: true`, `publishScope: Tenant` |

Why not `azd deploy`? Chapter 09's agents use code mode and the Responses protocol. This one is an image with the Activity protocol, which needs the Microsoft 365 host. The sample builds it the same way.

> ⚠️ Each publish needs a new `appVersion`. To change behaviour, create a new agent **version**, do not republish.

---

## 3 · Approve and hire

| Who | Role | What |
|---|---|---|
| Administrator | *Global Administrator* or *AI Administrator* | approves the request in the Microsoft 365 admin center, picks the **hiring scope**, a policy template and grants admin consent |
| You | member of the hiring scope | **Create instance** in Teams or Copilot (**Agents for your team**), name, alias, domain, manager |

Each hire uses one Microsoft Agent 365 Frontier license (25 seats on enrollment). A tenant without a free seat builds fine and fails at the hire. There is no API for approval or hire in this repo.

---

## 4 · An email arrives

[host_agent_server.py](../src/friday-autopilot/host_agent_server.py) (copied from Microsoft's sample) turns the Microsoft 365 activity into a call on [agent.py](../src/friday-autopilot/agent.py).

| Arrives as | Handler | The returned text goes to |
|---|---|---|
| email in the mailbox | `handle_agent_notification_activity` | the sender, as an email reply from the agent's mailbox |
| Teams message | `process_user_message` | the chat |

The model gets two function tools from [invoice_desk.py](../src/friday-autopilot/invoice_desk.py). `review_invoice` runs the `invoice-review` skill's scripts (chapter 16) and computes the verdict in code. `review_history` lists the ledger.

| | Mailbox turn (strangers) | Teams turn (colleagues) |
|---|---|---|
| Tools offered | `review_invoice` only | both |
| Conversation memory | none: every email starts a fresh chain | per conversation id |

The mailbox text is untrusted: the agent has **no** tool that sends, pays or forwards, and a sender cannot ask for the ledger or see another sender's email. The code puts `stark.invoice_id` and `stark.verdict` on the turn's span, which is how the notebook checks the verdict without trusting the model's wording; the reply ends with a `Verdict:` line.

> 🚫 **Demo-grade:** the duplicate ledger is a file in the container's temporary folder. A restart or a second replica forgets it. Conversation memory is in memory too.

---

## 5 · What to check

| Check | How | Status |
|---|---|---|
| Invoice rules and verdicts | notebook section 2, no cloud | ✅ ran |
| Function-call loop | scripted fake model, locally | ✅ ran |
| REST calls of `autopilot.py` | mocked HTTP, locally | ✅ ran |
| Bicep compiles | `bicep build infra/azd/main.bicep` | ✅ ran, not deployed |
| Build, version, publish, approval, hire | notebook sections 3 to 5 | ❓ |
| Reply from the agent's own mailbox, trace attributes | notebook section 6 | ❓ |

---

## 🔭 What if (not implemented)

- **Steps of the sample this repo leaves out.** Resource provider registration (`Microsoft.App`, `Microsoft.ContainerService`), the Foundry Toolbox and `optionalPermissionScopes` of the publish call (they belong to the sample's Agent 365 tools). `autopilot.py create` does stop active sessions before a new version, like the sample.

- **Mail, Word, Teams and Calendar tools.** The sample's `ToolingManifest.json` connects Agent 365 MCP servers with the agent user's token. This repo leaves them out, so the agent cannot look into mailboxes or post to Teams on its own.
- **Agent 365 observability.** Hosted agents export activity to Agent 365 through its SDK and extra Entra permissions ([Learn](https://learn.microsoft.com/azure/foundry/agents/how-to/grant-agent-365-permissions)).
- **Private networking.** The sample has a private-network variant. Not used.
- **A durable ledger.** A table or a database instead of a temporary file.

---

## 📚 Sources

Microsoft Learn and samples, read in December 2026. Preview: recheck before you rely on a field.

- [What is an autopilot in Microsoft Foundry?](https://learn.microsoft.com/azure/foundry/agents/concepts/autopilot-overview)
- [Quickstart: Build your first autopilot](https://learn.microsoft.com/azure/foundry/agents/how-to/agent-365)
- [Microsoft Agent 365 integration with Foundry](https://learn.microsoft.com/azure/foundry/agents/concepts/agent-365-integration)
- [The agent's user account in Entra Agent ID](https://learn.microsoft.com/entra/agent-id/agent-users)
- [Hosted agent token service reference](https://learn.microsoft.com/azure/foundry/agents/concepts/hosted-agent-token-service)
- [foundry-samples: autopilot agent (Python)](https://github.com/microsoft-foundry/foundry-samples/tree/main/samples/python/foundry-autopilot-agent)
