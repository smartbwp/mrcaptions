"""Persistent multi-chat conversation history preserving session context across provider/model switches."""
import json
import os
import time
import uuid

from ..paths import USERDATA

CONV_PATH = os.path.join(USERDATA, "ai_conversations.json")


class ConversationManager:
    """Manages active & saved AI editing conversations without storing secrets."""

    def __init__(self, path=CONV_PATH):
        self.path = path
        self.sessions = {}
        self.active_id = ""
        self.load()

    def load(self):
        self.sessions = {}
        if os.path.isfile(self.path):
            try:
                with open(self.path, encoding="utf-8") as fh:
                    doc = json.load(fh)
                for s in doc.get("sessions") or []:
                    if s.get("id"):
                        self.sessions[s["id"]] = s
                self.active_id = doc.get("active_id") or ""
            except Exception:
                self.sessions = {}
        if not self.sessions:
            self.new_chat()
        elif self.active_id not in self.sessions:
            self.active_id = next(iter(self.sessions))

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        doc = {
            "active_id": self.active_id,
            "sessions": list(self.sessions.values()),
        }
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=2)

    def new_chat(self, title="New Edit Session", provider_id="", model=""):
        sid = uuid.uuid4().hex[:10]
        self.sessions[sid] = {
            "id": sid,
            "title": title,
            "provider_id": provider_id,
            "model": model,
            "created_at": time.time(),
            "messages": [],  # [{"role": "user"|"assistant", "content": str, "plan": dict|None, "meta": str}]
        }
        self.active_id = sid
        self.save()
        return self.sessions[sid]

    def active(self):
        if self.active_id not in self.sessions:
            return self.new_chat()
        return self.sessions[self.active_id]

    def set_provider_model(self, provider_id="", model=""):
        """Switch provider/model on active chat without losing any message history."""
        s = self.active()
        if provider_id:
            s["provider_id"] = provider_id
        if model:
            s["model"] = model
        self.save()

    def add_message(self, role: str, content: str, plan: dict = None, meta: str = ""):
        s = self.active()
        if role == "user" and not s["messages"] and content.strip():
            s["title"] = content.strip()[:38]
        s["messages"].append({
            "role": role,
            "content": content,
            "plan": plan,
            "meta": meta,
            "ts": time.time(),
        })
        self.save()

    def clear_active(self):
        s = self.active()
        s["messages"] = []
        s["title"] = "New Edit Session"
        self.save()

    def api_messages(self, max_turns=16):
        """Return compact OpenAI-style history list for model requests."""
        msgs = self.active().get("messages") or []
        trimmed = msgs[-max_turns:]
        out = []
        for m in trimmed:
            content = m.get("content") or ""
            if m.get("plan") and m["role"] == "assistant":
                content = f"{content}\n[Plan summary: {m['plan'].get('summary', '')}]"
            out.append({"role": m["role"], "content": content})
        return out
