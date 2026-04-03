import { useState, useRef, useEffect } from "react";
import Chat from "./components/Chat";
import CronPanel from "./components/CronPanel";
import PromptPanel from "./components/PromptPanel";
import "./App.css";

export default function App() {
  const [showCrons, setShowCrons] = useState(false);
  const [showPrompts, setShowPrompts] = useState(false);
  const [prompts, setPrompts] = useState([]);
  const [tabs, setTabs] = useState([{ id: "1", label: "Agent 1", promptId: null }]);
  const [activeTabId, setActiveTabId] = useState("1");
  const [editingTabId, setEditingTabId] = useState(null);
  const [editingLabel, setEditingLabel] = useState("");
  const tabCounter = useRef(2);

  useEffect(() => {
    fetch("/api/prompts").then((r) => r.json()).then(setPrompts);
  }, []);

  function addTab() {
    const id = String(tabCounter.current++);
    setTabs((prev) => [...prev, { id, label: `Agent ${id}`, promptId: null }]);
    setActiveTabId(id);
  }

  function closeTab(id) {
    setTabs((prev) => {
      const next = prev.filter((t) => t.id !== id);
      if (id === activeTabId) {
        const idx = prev.findIndex((t) => t.id === id);
        setActiveTabId(next[Math.max(0, idx - 1)].id);
      }
      return next;
    });
  }

  function startRename(tab) {
    setEditingTabId(tab.id);
    setEditingLabel(tab.label);
  }

  function commitRename() {
    const label = editingLabel.trim();
    if (label) {
      setTabs((prev) =>
        prev.map((t) => (t.id === editingTabId ? { ...t, label } : t))
      );
    }
    setEditingTabId(null);
  }

  function setTabPromptId(tabId, promptId) {
    setTabs((prev) =>
      prev.map((t) => (t.id === tabId ? { ...t, promptId } : t))
    );
  }

  return (
    <div className="app">
      <header className="app-header">
        <span className="app-title">Personal Agent</span>
        <div className="app-header-actions">
          <button className="cron-toggle-btn" onClick={() => setShowPrompts(true)}>
            Prompts
          </button>
          <button className="cron-toggle-btn" onClick={() => setShowCrons(true)}>
            Scheduled Jobs
          </button>
        </div>
      </header>

      <div className="tab-bar">
        {tabs.map((tab) => (
          <div
            key={tab.id}
            className={`tab${tab.id === activeTabId ? " tab--active" : ""}`}
            onClick={() => setActiveTabId(tab.id)}
          >
            {editingTabId === tab.id ? (
              <input
                className="tab-rename-input"
                value={editingLabel}
                autoFocus
                onChange={(e) => setEditingLabel(e.target.value)}
                onBlur={commitRename}
                onKeyDown={(e) => {
                  if (e.key === "Enter") commitRename();
                  if (e.key === "Escape") setEditingTabId(null);
                }}
                onClick={(e) => e.stopPropagation()}
              />
            ) : (
              <span className="tab-label" onDoubleClick={() => startRename(tab)}>
                {tab.label}
              </span>
            )}
            {tabs.length > 1 && (
              <span
                className="tab-close"
                onClick={(e) => { e.stopPropagation(); closeTab(tab.id); }}
              >
                ×
              </span>
            )}
          </div>
        ))}
        <button className="tab-add" onClick={addTab}>+</button>
      </div>

      {tabs.map((tab) => (
        <div
          key={tab.id}
          className="tab-content"
          style={{ display: tab.id === activeTabId ? "flex" : "none" }}
        >
          <Chat
            prompts={prompts}
            activePromptId={tab.promptId}
            onPromptChange={(promptId) => setTabPromptId(tab.id, promptId)}
          />
        </div>
      ))}

      {showCrons && <CronPanel onClose={() => setShowCrons(false)} />}
      {showPrompts && (
        <PromptPanel
          onClose={() => setShowPrompts(false)}
          onPromptsChange={setPrompts}
        />
      )}
    </div>
  );
}
