import { useState, useRef, useEffect } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import "./Chat.css";

const API_BASE = "";

export default function Chat({ prompts = [], activePromptId = null, onPromptChange }) {
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [searchStatus, setSearchStatus] = useState(null); // e.g. "Searching: <query>"
  const [conversationId, setConversationId] = useState(null);
  const bottomRef = useRef(null);
  const textareaRef = useRef(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  async function sendMessage(e) {
    e.preventDefault();
    const text = input.trim();
    if (!text || streaming) return;

    setInput("");
    setStreaming(true);

    // Append user message immediately
    setMessages((prev) => [...prev, { role: "user", content: text }]);

    // Placeholder for the assistant response (will be filled by stream)
    setMessages((prev) => [...prev, { role: "assistant", content: "" }]);

    try {
      const activePrompt = prompts.find((p) => p.id === activePromptId);
      const res = await fetch(`${API_BASE}/api/chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          message: text,
          conversation_id: conversationId,
          system_prompt: activePrompt?.content ?? null,
        }),
      });

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop(); // keep incomplete line

        for (const line of lines) {
          if (!line.startsWith("data: ")) continue;
          const data = JSON.parse(line.slice(6));

          if (data.type === "conv_id") {
            setConversationId(data.conversation_id);
          } else if (data.type === "tool_call") {
            const args = JSON.parse(data.args);
            const toolLabels = {
              web_search: `Searching: ${args.query}`,
              get_asset_prices: `Fetching prices: ${(args.tickers || []).join(", ")}`,
              search_asset_news: `Searching news: ${args.asset_name}`,
              save_knowledge: "Saving to knowledge base…",
              send_email_report: "Sending email report…",
              get_watchlist: "Reading watchlist…",
              query_knowledge: "Querying knowledge base…",
              update_watchlist: "Updating watchlist…",
            };
            setSearchStatus(toolLabels[data.tool] || `Running: ${data.tool}`);
          } else if (data.type === "text") {
            setSearchStatus(null);
            setMessages((prev) => {
              const updated = [...prev];
              updated[updated.length - 1] = {
                role: "assistant",
                content: updated[updated.length - 1].content + data.content,
              };
              return updated;
            });
          }
        }
      }
    } catch (err) {
      setMessages((prev) => {
        const updated = [...prev];
        updated[updated.length - 1] = {
          role: "assistant",
          content: "Error: failed to reach the backend.",
          error: true,
        };
        return updated;
      });
    } finally {
      setStreaming(false);
      setSearchStatus(null);
      textareaRef.current?.focus();
    }
  }

  function handleKeyDown(e) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendMessage(e);
    }
  }

  async function newConversation() {
    if (conversationId) {
      await fetch(`${API_BASE}/api/chat/${conversationId}`, { method: "DELETE" });
    }
    setConversationId(null);
    setMessages([]);
  }

  return (
    <div className="chat">
      <div className="chat-toolbar">
        <button className="new-chat-btn" onClick={newConversation} disabled={streaming}>
          + New chat
        </button>
        {prompts.length > 0 && (
          <select
            className="prompt-select"
            value={activePromptId ?? ""}
            onChange={(e) => onPromptChange?.(e.target.value || null)}
          >
            <option value="">Default prompt</option>
            {prompts.map((p) => (
              <option key={p.id} value={p.id}>{p.name}</option>
            ))}
          </select>
        )}
      </div>

      <div className="messages">
        {messages.length === 0 && (
          <div className="empty-state">Send a message to get started.</div>
        )}
        {messages.map((msg, i) => (
          <div key={i} className={`message message--${msg.role}${msg.error ? " message--error" : ""}`}>
            <span className="message-label">{msg.role === "user" ? "You" : "Agent"}</span>
            <div className="message-content">
              {msg.role === "assistant"
                ? <ReactMarkdown remarkPlugins={[remarkGfm]}>{msg.content}</ReactMarkdown>
                : msg.content}
              {streaming && i === messages.length - 1 && msg.role === "assistant" && (
                <span className="cursor" />
              )}
            </div>
          </div>
        ))}
        {searchStatus && (
          <div className="search-status">
            <span className="search-spinner" /> {searchStatus}
          </div>
        )}
        <div ref={bottomRef} />
      </div>

      <form className="input-bar" onSubmit={sendMessage}>
        <textarea
          ref={textareaRef}
          className="input-textarea"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={handleKeyDown}
          placeholder="Message the agent… (Enter to send, Shift+Enter for newline)"
          rows={1}
          disabled={streaming}
        />
        <button className="send-btn" type="submit" disabled={!input.trim() || streaming}>
          Send
        </button>
      </form>
    </div>
  );
}
