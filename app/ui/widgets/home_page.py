"""
Home page widget for the CHOTU.

Shown when the user clicks the CHOTU label in the top bar.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget,
)


class HomePage(QWidget):
    """Scrollable product home page for the app shell."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 18, 18, 18)
        root.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        root.addWidget(scroll)

        container = QWidget()
        content = QVBoxLayout(container)
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(14)

        hero = QFrame()
        hero.setObjectName("home_hero")
        hero_layout = QHBoxLayout(hero)
        hero_layout.setContentsMargins(22, 22, 22, 22)
        hero_layout.setSpacing(24)

        text_col = QVBoxLayout()
        text_col.setSpacing(8)

        badge = QLabel("CHOTU")
        badge.setObjectName("section_label")
        text_col.addWidget(badge)

        title = QLabel("One app, many workflow-specific workspaces")
        title.setObjectName("home_title")
        title.setWordWrap(True)
        text_col.addWidget(title)

        subtitle = QLabel(
            "Create separate workspaces for different tasks, keep their tool sets fixed, "
            "and manage multiple chats inside each one without mixing context."
        )
        subtitle.setObjectName("home_subtitle")
        subtitle.setWordWrap(True)
        text_col.addWidget(subtitle)
        text_col.addStretch(1)
        hero_layout.addLayout(text_col, 1)

        _poster_path = Path(__file__).parents[3] / "assets" / "CHOTU_POSTER_transparent_bg.png"
        if _poster_path.exists():
            poster_label = QLabel()
            poster_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pixmap = QPixmap(str(_poster_path)).scaledToHeight(
                180, Qt.TransformationMode.SmoothTransformation
            )
            poster_label.setPixmap(pixmap)
            hero_layout.addWidget(poster_label)

        content.addWidget(hero)

        first_row = QHBoxLayout()
        first_row.setSpacing(14)

        first_row.addWidget(self._build_card(
            "What You Can Do",
            [
                "Run different workflows in separate workspaces without mixing context.",
                "Combine search, reading, saving, and export tools inside a single chat run.",
                "Inspect execution as readable steps or detailed logs.",
                "Keep multiple chat sessions inside each workspace for ongoing projects.",
            ],
        ))
        first_row.addWidget(self._build_card(
            "Sample Multi-Tool Queries",
            [
                "Research EV demand in India, compare recent web findings with Wikipedia context, and save the summary.",
                "Find the latest discussion on solar panel recycling, visit the best source links, then create slides.",
                "Look up battery storage policy changes, cross-check them with reference pages, and write a concise report.",
                "Investigate electricity use in data centers, gather sources, and save a structured note for follow-up.",
            ],
        ))
        content.addLayout(first_row)

        row = QHBoxLayout()
        row.setSpacing(14)

        row.addWidget(self._build_card(
            "How It Works",
            [
                "The top tab row switches between workspaces.",
                "Each workspace owns a fixed set of tools.",
                "Each workspace can contain multiple chat sessions.",
                "The right inspector shows readable steps or a detailed log.",
            ],
        ))
        row.addWidget(self._build_card(
            "Why Workspaces",
            [
                "Keep different tasks isolated from each other.",
                "Prevent tool drift inside ongoing chat threads.",
                "Fork a conversation to another workspace when it needs different tools.",
                "Use colors and names to make workflows easy to scan.",
            ],
        ))
        content.addLayout(row)

        content.addWidget(self._build_card(
            "Best Use Cases",
            [
                "Keep one workspace for research, one for reporting, and another for slide or asset generation.",
                "Use separate workspaces for client domains, internal experiments, or topic clusters.",
                "Fork a promising conversation into a different workspace when it needs another tool set.",
            ],
        ))

        content.addWidget(self._build_card(
            "Getting Started",
            [
                "Pick or create a workspace in the top bar.",
                "Use the left panel to open or create a chat session.",
                "Review the fixed workspace tools before you start.",
                "Send a message and watch the run details in the inspector.",
            ],
        ))

        content.addWidget(self._build_card(
            "Tips",
            [
                "Use workspace settings for rename and color changes.",
                "Click a tool pill in the sidebar only when you want its details.",
                "Use the CHOTU title any time you want to return to this overview.",
            ],
        ))

        content.addStretch(1)
        scroll.setWidget(container)

    def _build_card(self, title: str, lines: list[str]) -> QFrame:
        card = QFrame()
        card.setObjectName("home_card")
        card.setMinimumWidth(280)

        layout = QVBoxLayout(card)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(8)

        heading = QLabel(title)
        heading.setObjectName("home_card_title")
        layout.addWidget(heading)

        for line in lines:
            label = QLabel(f"• {line}")
            label.setWordWrap(True)
            label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            label.setObjectName("home_card_body")
            layout.addWidget(label)

        layout.addStretch(1)
        return card