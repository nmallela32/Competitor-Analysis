import React, { useState, useRef, useEffect } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { v4 as uuidv4 } from "uuid";
import micIcon from "../Assests/mic.png";
import sendIcon from "../Assests/send-arrow.png";
import downArrow from "../Assests/down-arrow.png";
import userEdit from "../Assests/user-edit.png";
import chatLogo from "../Assests/chat.png";
import collapseIcon from "../Assests/collapse.png";
import PromptEditor from "./PromptEditor";
import { quickQuestions } from "../MockData/MockData";

import TopDeals from "../Common/TopDeals";
import verizonLogo from "../Assests/verizon.png";
import attLogo from "../Assests/at&t.png";
import tmobileLogo from "../Assests/t-mobile.png";
import { useDispatch, useSelector } from "react-redux";
import { addMessage, clearMessages, setSessionId } from "../reducer.js";
import "../css/ChatPage.css";

const Chat = () => {
  const navigate = useNavigate();
  const location = useLocation();
  const dispatch = useDispatch();
  const { messages, sessionId } = useSelector((state) => state?.chat);

  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [showQuestions, setShowQuestions] = useState(true);
  const [isRecording, setIsRecording] = useState(false);
  const [showPopup, setShowPopup] = useState(false);
  const [isCollapsed, setIsCollapsed] = useState(false);

  const messageListRef = useRef(null);
  const recognitionRef = useRef(null);

  useEffect(() => {
    const initializeSession = async () => {
      try {
        const params = new URLSearchParams(location.search);
        const urlSession = params.get("sessionId");
        let currentSession = sessionId;

        if (!currentSession && !urlSession) {
          currentSession = uuidv4();
        } else if (urlSession && !currentSession) {
          currentSession = urlSession;
        }

        try {
          const response = await fetch(`/api/sessions/${currentSession}`, {
            method: 'GET',
            headers: {
              'Accept': 'application/json',
              'Content-Type': 'application/json'
            }
          });
          if (response.ok) {
            const sessionData = await response.json();
            if (!sessionData || !sessionData.id) {
              throw new Error('Invalid session data');
            }
            const messagesResponse = await fetch(`/api/sessions/${currentSession}/messages`, {
              method: 'GET',
              headers: {
                'Accept': 'application/json',
                'Content-Type': 'application/json'
              }
            });
            if (messagesResponse.ok) {
              const messages = await messagesResponse.json();
              messages.forEach(msg => dispatch(addMessage(msg)));
            }
          } else {
            throw new Error('Session not found');
          }
        } catch (error) {
          const response = await fetch('/api/sessions', {
            method: 'POST',
            headers: {
              'Accept': 'application/json',
              'Content-Type': 'application/json'
            },
            body: JSON.stringify({
              id: currentSession,
              title: `Chat Session ${currentSession.slice(0, 8)}`,
              timeout_minutes: 60,
              metadata: {
                created_at: new Date().toISOString(),
                user_id: 'anonymous'
              }
            })
          });

          if (!response.ok) {
            throw new Error('Failed to create session');
          }
        }

        dispatch(setSessionId(currentSession));
        if (currentSession !== urlSession) {
          params.set("sessionId", currentSession);
          navigate({ search: params.toString() }, { replace: true });
        }

      } catch (error) {
        console.error('Session initialization error:', error);
        handleNewChat();
      }
    };

    initializeSession();
  }, [location.pathname]);

  useEffect(() => {
    let sessionCheckInterval;

    const checkSession = async () => {
      if (sessionId) {
        try {
          const response = await fetch(`/api/sessions/${sessionId}`);
          if (!response.ok) {
            console.log('Session expired, creating new one');
            handleNewChat();
          }
        } catch (error) {
          console.error('Session check error:', error);
        }
      }
    };

    sessionCheckInterval = setInterval(checkSession, 60000);
    checkSession();

    return () => {
      if (sessionCheckInterval) {
        clearInterval(sessionCheckInterval);
      }
    };
  }, [sessionId]);

  useEffect(() => {
    if (messageListRef.current) {
      messageListRef.current.scrollTop = messageListRef.current.scrollHeight;
    }
  }, [messages]);

  const handleNewChat = async () => {
    try {
      if (sessionId) {
        try {
          await fetch(`/api/sessions/${sessionId}`, {
            method: 'DELETE'
          });
        } catch (error) {
          console.error('Error deleting old session:', error);
        }
      }

      const newSession = uuidv4();
      const response = await fetch('/api/sessions', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json'
        },
        body: JSON.stringify({
          id: newSession,
          title: `Chat Session ${newSession.slice(0, 8)}`,
          timeout_minutes: 60,
          metadata: {
            created_at: new Date().toISOString(),
            user_id: 'anonymous'
          }
        })
      });

      if (!response.ok) {
        throw new Error('Failed to create new session');
      }

      dispatch(clearMessages());
      dispatch(setSessionId(newSession));
      const params = new URLSearchParams(location.search);
      params.set("sessionId", newSession);
      navigate({ search: params.toString() }, { replace: true });

    } catch (error) {
      console.error('Error creating new chat:', error);
    }
  };

  useEffect(() => {
    if (!("webkitSpeechRecognition" in window)) return;
    const recognition = new window.webkitSpeechRecognition();
    recognition.continuous = false;
    recognition.interimResults = true;
    recognition.lang = "en-US";
    recognition.onresult = (e) => {
      let text = "";
      for (let i = e.resultIndex; i < e.results.length; i++) {
        text += e.results[i][0].transcript;
      }
      setInput(text);
    };
    recognition.onerror = recognition.onend = () => setIsRecording(false);
    recognitionRef.current = recognition;
  }, []);

  const toggleRecording = () => {
    const recognition = recognitionRef.current;
    if (!recognition) return alert("Voice recognition not supported.");
    isRecording ? recognition.stop() : recognition.start();
    if (!isRecording) setInput("");
    setIsRecording(!isRecording);
  };

  // === FIXED VERSION ===
  const sendMessage = async (text = input.trim()) => {
    if (!text || loading || !sessionId) return;

    // Show the user's message immediately
    const userMessage = { type: "user", content: text };
    dispatch(addMessage(userMessage));
    setInput("");

    // Then trigger the API call
    setLoading(true);
    try {
      const response = await fetch(`/api/sessions/${sessionId}/prompt`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ question: text, structured: true }),
      });

      if (!response.ok) {
        throw new Error('Failed to get response from assistant');
      }

      const data = await response.json();
      const answer = data.answer;
      const { narration, data: answerData, details } = answer || {};

      const assistantMessage = {
        type: "assistant",
        content: narration || "No response available",
        metadata: {
          data: answerData || [],
          details: details || []
        }
      };
      dispatch(addMessage(assistantMessage));
    } catch (err) {
      console.error("Error:", err);
      const errorMessage = {
        type: "assistant",
        content: "Sorry, something went wrong while fetching the response."
      };
      dispatch(addMessage(errorMessage));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="qa-page-container">
      <div className={`qa-grid-layout ${isCollapsed ? "collapsed" : ""}`}>
        <div className={`left-column ${isCollapsed ? "collapsed" : ""}`}>
          <TopDeals />
        </div>

        <div className="right-column">
          <img
            src={collapseIcon}
            title="Collapse"
            alt="Toggle Sidebar"
            className={isCollapsed ? "flipped" : ""}
            onClick={() => setIsCollapsed(!isCollapsed)}
            style={{ width: "20px", height: "20px" }}
          />
          <div className="icon-group">
            <img
              src={userEdit}
              alt="Edit User"
              title="User Edit"
              className="user-edit-icon"
              onClick={() => setShowPopup(true)}
            />
            <img
              src={chatLogo}
              alt="New Chat"
              title="New Chat"
              className="new-chat-icon"
              onClick={handleNewChat}
            />
          </div>

          <div className="quick-questions-container">
            <div
              className="quick-questions-header"
              onClick={() => setShowQuestions(!showQuestions)}
            >
              <h3>Quick Questions</h3>
              <span className={`arrow ${showQuestions ? "open" : ""}`}>
                <img src={downArrow} alt="toggle" />
              </span>
            </div>
            {showQuestions && (
              <div className="quick-questions-grid">
                {quickQuestions.map((q, i) => (
                  <button key={i} onClick={() => sendMessage(q)}>
                    {q}
                  </button>
                ))}
              </div>
            )}
          </div>

          <div
            className={`chat-section ${messages.length === 0 ? "collapsed" : ""
              }`}
          >
            <div className="message-list" ref={messageListRef}>
              {messages.length === 0 ? (
                <div className="chat-placeholder">
                  <p>Hey! Ask me anything or choose a quick question...</p>
                </div>
              ) : (
                messages.map((msg, i) => (
                  <div key={i} className={`message-bubble ${msg.type}`}>
                    {msg.type === "user" ? (
                      <p>{msg.content}</p>
                    ) : (
                      <>
                        <p>{msg.content}</p>
                        {msg.metadata && msg.metadata.data && (
                          <ul>
                            {msg.metadata.data.map((item, idx) => (
                              <li key={idx}>{item}</li>
                            ))}
                          </ul>
                        )}
                        {msg.metadata && msg.metadata.details && msg.metadata.details.length > 0 && (
                          <div className="details-section">
                            <div className="table-wrapper">
                              <div className="table-legend">
                                <span><span className="legend-dot device"></span> Device</span>
                                <span><span className="legend-dot deal"></span> Deal</span>
                                <span><span className="legend-dot plan"></span> Plan</span>
                              </div>
                              <table className="details-table">
                                <thead>
                                  <tr>
                                    <th style={{ width: "40px" }}></th>
                                    <th>Name</th>
                                    <th>Price</th>
                                    <th>Location</th>
                                    <th>Features</th>
                                    <th>Conditions</th>
                                  </tr>
                                </thead>
                                <tbody>
                                  {msg.metadata.details.map((d, idx) => (
                                    <tr key={idx} className={`type-${d.type || "unknown"}`}>
                                      <td className="carrier-cell">
                                        {d.carrier && (
                                          <img
                                            src={
                                              d.carrier.toLowerCase().includes("verizon")
                                                ? verizonLogo
                                                : d.carrier.toLowerCase().includes("at&t") ||
                                                  d.carrier.toLowerCase().includes("att")
                                                  ? attLogo
                                                  : d.carrier
                                                    .toLowerCase()
                                                    .includes("t-mobile") ||
                                                    d.carrier.toLowerCase().includes("tmobile")
                                                    ? tmobileLogo
                                                    : null
                                            }
                                            alt={d.carrier}
                                            className="chat-carrier-logo"
                                          />
                                        )}
                                      </td>
                                      <td>{d.name || "-"}</td>
                                      <td>{d.price || "-"}</td>
                                      <td>{d.location || "-"}</td>
                                      <td>
                                        {Array.isArray(d.features)
                                          ? d.features.join(", ") || "-"
                                          : "-"}
                                      </td>
                                      <td>
                                        {Array.isArray(d.conditions)
                                          ? d.conditions.join(", ") || "-"
                                          : "-"}
                                      </td>
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            </div>
                          </div>
                        )}
                      </>
                    )}
                  </div>
                ))
              )}
            </div>
            {loading && (
              <div className="loader-overlay">
                <div className="loader"></div>
                <p>Fetching results...</p>
              </div>
            )}
            <form
              className="chat-input-bar"
              onSubmit={(e) => {
                e.preventDefault();
                sendMessage();
              }}
            >
              <button
                type="button"
                className={`mic-button ${isRecording ? "recording" : ""}`}
                onClick={toggleRecording}
                title={isRecording ? "Stop Recording" : "Start Recording"}
              >
                <img src={micIcon} alt="Mic" className="mic-icon" />
              </button>

              <input
                value={input}
                onChange={(e) => setInput(e.target.value)}
                placeholder="Ask Anything"
              />

              <button
                type="submit"
                className="send-button"
                disabled={loading || !input.trim()}
              >
                <img src={sendIcon} alt="Send" className="send-icon" />
              </button>
            </form>
          </div>
        </div>
      </div>

      {showPopup && (
        <div className="user-popup-overlay">
          <PromptEditor setShowPopup={setShowPopup} />
        </div>
      )}
    </div>
  );
};

export default Chat;