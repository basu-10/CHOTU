# CHOTU

## Getting Started

Requirements: Windows, Python 3.10 or later (with "Add to PATH" ticked during install).

1. Clone or download and unzip the repository.
2. Double-click **setup.cmd** — this creates a local virtual environment and installs all dependencies. It only needs to be run once (or after pulling updates that change `requirements.txt`).
3. Double-click **start_CHOTU.cmd** to launch the app.

No other installation or configuration is needed to open the app. To connect a model, open the settings dialog inside the app and create a connection profile for your provider (LM Studio, Ollama, or OpenRouter).

---

CHOTU is a modular PySide6 desktop app for running multiple workflow-specific workspaces from one interface. Each workspace owns a fixed tool set, keeps its own chat history, and gives users a split view of conversation, readable execution steps, and detailed logs.

## What It Does

- Organizes work into separate workspaces, each designed for a different task or tool mix.
- Keeps multiple chats inside each workspace so long-running work stays grouped by context.
- Streams user-friendly execution steps while also preserving a more verbose log view for advanced users.
- Persists workspaces, chats, messages, profiles, and exported artifacts locally.
- Supports LM Studio, Ollama, and OpenRouter profiles with per-workspace profile assignment.
- Supports multiple named connection profiles, each configured independently.

## Interface Model

- Clicking the CHOTU title in the top bar opens a shell-level home page with product guidance.
- The top tab row switches between workspaces.
- The left column shows the active workspace summary, its fixed tools, and its chat session list.
- The center panel is the active conversation for the selected chat.
- The right panel is an inspector with two modes: readable steps and formatted log output.

## Conversation Features

- **Edit and resend**: click the edit button on any sent message to modify it inline. On save, messages from that point forward are discarded from the conversation and the edited message is sent as a fresh turn. The LLM receives a clean, restarted history with no indication of the rewind.
- **Retry**: resend a previous user message verbatim from the retry button on any user bubble.
- **Copy to workspace (fork)**: copy a conversation's history up to any point into another workspace, where it continues independently.
- **Copy message**: copy any message's text to the clipboard from the copy button on each bubble.

## Architecture

- app/core handles configuration, persistence, logging, notifications, and filesystem paths.
- app/agent handles prompts, models, tool wiring, LangGraph execution, and the async work queue.
- app/ui handles the main window, theme system, shared widgets, dialogs, notifications, and panel layout.

## Workspace Behavior

- A workspace is a durable task context with a name, color, profile assignment, and permanent tool list.
- Every workspace can contain many chat sessions.
- Chat sessions inherit the workspace tool set automatically.
- Tools are fixed per workspace and are chosen at workspace creation time.
- If a conversation needs a different tool set, copy it to another workspace instead of changing the current one.

## Connection Profiles

- Named profiles store provider type, API base URL, model names, and role assignments.
- Profiles can be assigned per workspace or set as the global active profile.
- Supported providers: LM Studio, Ollama, OpenRouter.
- Advanced mode allows separate model selection per role (agent, code, summarization, and their fallbacks).

## Persistence And Outputs

- SQLite stores workspaces, chat sessions, messages, connection profiles, and LangGraph checkpoints.
- Session folders store exported logs and any files produced by tools (text files, slide decks, images).
- Two database files: chat_history.db for the UI read-model, checkpoints.db for LangGraph state.
- The app keeps both machine-usable state and human-readable output for later review.

## Configuration

- Built-in defaults are stored in default_configs.yaml.
- User preferences are stored in SQLite alongside the rest of the app state.
- Connection profiles are managed from the in-app settings dialog.
- Theme choice, save location, tool settings, and other UI preferences persist in the database between runs.

## Tools

- web_search: DuckDuckGo full-text web search.
- wiki_search: Wikipedia article lookup.
- visit_url: Fetch and parse a web page.
- news_search: DuckDuckGo news search for time-sensitive topics.
- youtube_transcript: Find YouTube videos and retrieve their transcripts.
- arxiv_search: Search arXiv for scientific papers.
- save_text: Write research output to a local text file.
- create_slides_ppt: Build a themed PowerPoint slide deck from research findings.
- create_slides_images: Build PNG slide images from research findings.

## Dependencies

- PySide6 provides the desktop UI.
- LangChain and LangGraph power workflow execution and session checkpointing.
- OpenAI-compatible client libraries support LM Studio, Ollama, and OpenRouter.
- Supporting libraries handle search, scraping, YouTube transcripts, arXiv, document export, and image generation.

## Processing Queue

CHOTU serialises all agent runs through a single async FIFO work queue so the app remains responsive and correct even when multiple chats are submitting work at the same time.

- Only one workflow runs at a time. New queries from any session wait in the queue until the current run completes.
- Users can freely switch between chats while a run is in progress. Each session's accumulated steps are buffered so the inspector catches up instantly when the user returns.
- Sessions waiting in the queue show a queued indicator in the inspector and a spinning prefix in the sidebar session list.
- When a background session finishes, CHOTU shows a notification with the session name and clears its indicator automatically.
- The user message is written to the database immediately on submit so re-navigating to the session always shows an accurate chat history.
