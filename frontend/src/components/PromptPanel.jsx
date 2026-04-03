import { useState, useEffect } from "react";
import "./PromptPanel.css";

const API_BASE = "";

export default function PromptPanel({ onClose, onPromptsChange }) {
  const [prompts, setPrompts] = useState([]);
  const [name, setName] = useState("");
  const [content, setContent] = useState("");
  const [saving, setSaving] = useState(false);
  const [editingId, setEditingId] = useState(null);
  const [editName, setEditName] = useState("");
  const [editContent, setEditContent] = useState("");

  useEffect(() => { fetchPrompts(); }, []);

  async function fetchPrompts() {
    const res = await fetch(`${API_BASE}/api/prompts`);
    const data = await res.json();
    setPrompts(data);
    onPromptsChange?.(data);
  }

  async function createPrompt(e) {
    e.preventDefault();
    if (!name.trim() || !content.trim()) return;
    setSaving(true);
    await fetch(`${API_BASE}/api/prompts`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: name.trim(), content: content.trim() }),
    });
    setName("");
    setContent("");
    await fetchPrompts();
    setSaving(false);
  }

  async function saveEdit(id) {
    if (!editName.trim() || !editContent.trim()) return;
    await fetch(`${API_BASE}/api/prompts/${id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: editName.trim(), content: editContent.trim() }),
    });
    setEditingId(null);
    await fetchPrompts();
  }

  async function deletePrompt(id) {
    await fetch(`${API_BASE}/api/prompts/${id}`, { method: "DELETE" });
    const updated = prompts.filter((p) => p.id !== id);
    setPrompts(updated);
    onPromptsChange?.(updated);
  }

  function startEdit(prompt) {
    setEditingId(prompt.id);
    setEditName(prompt.name);
    setEditContent(prompt.content);
  }

  return (
    <div className="panel-overlay" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div className="panel">
        <div className="panel-header">
          <h2>Prompt Library</h2>
          <button className="panel-close" onClick={onClose}>✕</button>
        </div>

        <form className="panel-form" onSubmit={createPrompt}>
          <input
            className="panel-input"
            placeholder="Prompt name"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
          <textarea
            className="panel-textarea"
            placeholder="System prompt content…"
            value={content}
            onChange={(e) => setContent(e.target.value)}
            rows={4}
          />
          <div className="panel-form-row">
            <button
              className="panel-btn panel-btn--primary"
              type="submit"
              disabled={!name.trim() || !content.trim() || saving}
            >
              {saving ? "Saving…" : "Save Prompt"}
            </button>
          </div>
        </form>

        <div className="panel-list">
          {prompts.length === 0 && (
            <div className="panel-empty">No prompts yet.</div>
          )}
          {prompts.map((prompt) => (
            <div key={prompt.id} className="panel-item">
              {editingId === prompt.id ? (
                <>
                  <input
                    className="panel-input"
                    value={editName}
                    onChange={(e) => setEditName(e.target.value)}
                  />
                  <textarea
                    className="panel-textarea"
                    value={editContent}
                    onChange={(e) => setEditContent(e.target.value)}
                    rows={6}
                  />
                  <div className="panel-item-actions">
                    <button
                      className="panel-btn panel-btn--primary"
                      onClick={() => saveEdit(prompt.id)}
                      disabled={!editName.trim() || !editContent.trim()}
                    >
                      Save
                    </button>
                    <button
                      className="panel-btn"
                      onClick={() => setEditingId(null)}
                    >
                      Cancel
                    </button>
                  </div>
                </>
              ) : (
                <>
                  <div className="panel-item-header">
                    <span className="panel-item-name">{prompt.name}</span>
                    <div className="panel-item-actions">
                      <button className="panel-btn" onClick={() => startEdit(prompt)}>Edit</button>
                      <button className="panel-btn panel-btn--danger" onClick={() => deletePrompt(prompt.id)}>Delete</button>
                    </div>
                  </div>
                  <p className="panel-item-preview">{prompt.content}</p>
                </>
              )}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
