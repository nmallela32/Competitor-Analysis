// src/components/Chatbot.jsx
import React, { useState } from "react";
import { askOpenAI } from "../api";
import "../css/Chatbot.css";

export default function Chatbot() {
  const [open, setOpen] = useState(false);
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);

  async function sendMessage() {
    if (!input.trim() || loading) return;

    const newMsg = { role: "user", content: input };
    setMessages([...messages, newMsg]);
    setInput("");
    setLoading(true);

    try {
      const reply = await askOpenAI([...messages, newMsg]);
      setMessages((prev) => [...prev, { role: "assistant", content: reply }]);
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        { role: "assistant", content: "Sorry, I'm having trouble connecting right now. Please try again later." }
      ]);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="chatbot">
      {open && (
        <div className="chat-panel">
          <div className="chat-header">
            <span>AI Assistant</span>
            <button
              onClick={() => setOpen(false)}
              aria-label="Close chat"
              className="close-button"
            >
              &times;
            </button>
          </div>
          <div className="chat-messages">
            {messages.map((m, i) => (
              <div key={i} className={`message ${m.role}`}>
                {m.content}
              </div>
            ))}
          </div>
          <div className="chat-input-area">
            <input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="Type your message..."
              onKeyDown={(e) => e.key === 'Enter' && sendMessage()}
            />
            <button onClick={sendMessage} disabled={loading}>
              {loading ? "Sending..." : "Send"}
            </button>
          </div>
        </div>
      )}

      {!open && (
        <button
          className="chat-toggle"
          onClick={() => setOpen(true)}
          aria-expanded={open}
          aria-label="Chat with us"
        >
          <svg className="icon" viewBox="0 0 24 24" aria-hidden="true">
            <path d="M21 12a8.5 8.5 0 1 1-3.18-6.65" />
            <path d="M8.5 9.5A3.5 3.5 0 0 1 12 6a3.5 3.5 0 0 1 2.5 6" />
            <circle cx="12" cy="17.5" r="1.25" />
          </svg>
          <span className="label">Chat with us</span>
        </button>
      )}
    </div>
  );
}