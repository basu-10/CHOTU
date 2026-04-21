# CHOTU UI — Layout Overview

## Top-level window structure

```
┌─────────────────────────────────────────────────────────────────────────────┐
│  [WorkspaceTabBar]  — horizontal tabs, one per workspace + "+" to add new   │
├────────────┬───────────────────────────────┬───────────────────────────────┤
│  Sidebar   │        Chat Panel             │     Inspector Panel           │
│  (left)    │        (center)               │     (right)                   │
│            │                               │                               │
│ [history]  │  conversation bubbles         │  [Steps] / [Log] tabs         │
│ [tools]    │  (user + assistant)           │  per-run step cards           │
│            │  ─────────────                │  + log view                   │
│            │  [chat input composer]        │                               │
└────────────┴───────────────────────────────┴───────────────────────────────┘
```

The three panels are in a `QSplitter`. The workspace tab bar sits above all three.

---

## Sidebar (left panel)

File: `app/ui/widgets/sidebar.py`

- Top: workspace summary card (name, colour, tool badges)
- Middle: scrollable session/chat history list (`QListWidget`)
  - Each item is a session title; clicking switches the center panel to that session
- Bottom: fixed tool shortcut buttons (workspace-level tools)

---

## Chat Panel (center)

File: `app/ui/widgets/chat_panel.py`

- Top: chat header bar (workspace name, current session title, action buttons)
- Middle: scrollable bubble list (`AutoTextBrowser` or custom bubble widgets)
  - User bubbles: right-aligned, distinct background
  - Assistant bubbles: left-aligned, with optional metadata footer (model, tokens, latency)
  - Each assistant bubble has a "fork" button to branch the conversation
- Bottom: composer frame
  - `QTextEdit` for user input (`chat_input`)
  - Send button
  - Model/profile status label below the input

---

## Inspector Panel (right panel)

File: `app/ui/widgets/steps_panel.py`

Two modes toggled by a tab bar at the top of the panel:

### Steps mode
- Shows one card per agent step in the current run
- Step types: `thinking`, `tool_call`, `tool_result`, `answer`
- Each card has a coloured left border and a label
- Cards are `StepWidget` instances laid out in a `QVBoxLayout` inside a `QScrollArea`

### Log mode
- Plain `QTextEdit` (read-only, HTML)
- Run header block at the start of every run:
  - Timestamp
  - Profile name + provider label (OpenRouter / LM Studio / Ollama / Advanced / Env Variables)
  - Per-role model names (Agent, Agent Fallback, Code Gen, etc.)
  - Query text
- Then per-step entries with `[THINKING]`, `[TOOL_CALL]`, `[TOOL_RESULT]` labels

---

## Home Page

File: `app/ui/widgets/home_page.py`

Shown in the center panel when no session is active. Contains:
- Large title / hero section
- Tool cards (one per available tool, brief description)
- "New Chat" prompt area

---

## Modals

### New/Edit Profile dialog — `ProfileEditDialog`

File: `app/ui/widgets/dialogs.py`

- Title: "New Profile" or "Edit Profile"
- Name field (text input)
- **Mode tabs**: `Basic` | `Advanced`
  - **Basic tab** contains **Provider tabs**: `LM Studio` | `OpenRouter` | `Ollama`
    - LM Studio: API Base URL, Agent Model, Agent Fallback, Code Gen Model, Code Gen Fallback, Summarization Model, Summarization Fallback
    - OpenRouter: API Key (password field), same model fields
    - Ollama: API Base URL + same model fields
  - **Advanced tab**: per-role configuration
    - Shared OpenRouter API Key field at the top
    - Column headers: Role | Provider | API Base URL | Model
    - One row per role: Agent, Agent Fallback, Code Gen, Code Gen Fallback, Summarization, Summarization Fallback
    - Each row is a `_RoleConfigWidget` (provider combo + optional api_base + model text)
- Save / Cancel buttons

New profiles pre-populate:
- LM Studio: `http://localhost:1234/v1`, model `lfm2.5-1.2b`
- Ollama: `http://localhost:11434/v1`, model `llama3.2`
- OpenRouter: agent model `openai/gpt-4o-mini`

---

### Tool Settings dialog — `ToolSettingsDialog`

File: `app/ui/widgets/dialogs.py`

- Title: "Tool Settings"
- Description hint at the top
- `QTabWidget` with one tab per tool type:
  - **Slides**: min/max slides spinboxes, image dimensions (W×H), LLM role dropdown
    - The "LLM role" dropdown picks which role from the active profile structures the slides (Agent, Agent Fallback, Code Gen, Code Gen Fallback, Summarization, Summarization Fallback, or default)
  - **Web / News**: default results + max results limit (DuckDuckGo)
  - **arXiv**: default + max results
  - **YouTube**: default + max videos, "manual transcripts only" checkbox
- Save / Cancel buttons

---

### Connection Profiles dialog — `ConnectionProfilesDialog`

File: `app/ui/widgets/dialogs.py`

- Title: "Connection Profiles"
- Left: list of all saved profiles
  - Active profile marked with a checkmark / accent style
  - Buttons: New, Edit, Delete, Set Active
- Right: profile detail view (read-only summary of settings)
- General settings section at the bottom (theme toggle, etc.)

---

### New Workspace dialog — `NewWorkspaceDialog`

File: `app/ui/widgets/dialogs.py`

- Workspace name input
- Colour picker (swatches)
- Tool selector (checkboxes for each available tool)
- Profile assignment dropdown (pick from saved profiles)
- Create / Cancel buttons

---

### Fork dialog — `ForkDialog`

File: `app/ui/widgets/dialogs.py`

- Lets the user fork the current conversation into another workspace
- Shows target workspace selector
- Shows the message cutoff point (which message the fork starts from)

---

## Workspace Tab Bar

File: `app/ui/widgets/workspace_tab_bar.py`

- Horizontal bar of styled `QPushButton` tabs, one per workspace
- "+" button at the end to create a new workspace
- Active tab highlighted with accent colour
- Right-click context menu: Rename, Change Colour, Delete

---

## Notification / Toast system

File: `app/ui/widgets/notification_manager.py`, `notification_toast.py`

- Non-blocking toast notifications slide in from the bottom-right
- Severity levels: INFO, WARNING, ERROR
- Auto-dismiss after a few seconds; can be dismissed manually
