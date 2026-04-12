import React, { useState, useEffect } from "react";
import "../css/PromptEditor.css";
import closeIcon from "../Assests/close-icon.png";
import { api } from '../api';
import { getDealsCall, getDevicesCall } from "../api";

export default function PromptEditor({setShowPopup}) {
  const [prompt, setPrompt] = useState("");
  const [tempPrompt, setTempPrompt] = useState("");
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState("");
  const [successMessage, setSuccessMessage] = useState("");
  const [sessionId, setSessionId] = useState(localStorage.getItem('sessionId'));

  // Fetch current prompt when component mounts
  useEffect(() => {
    fetchCurrentPrompt();
  }, []);

  // Handle reset button click
  const handleReset = async () => {
    try {
      setIsLoading(true);
      setError("");
      
      // Clear current prompt state first
      setPrompt("");
      setTempPrompt("");
      
      // Fetch the baseline prompt with reset flag
      const response = await api.get(`/api/qa-prompt?session_id=${sessionId}&reset=true`);
      
      if (response && response.prompt) {
        setPrompt(response.prompt);
        setTempPrompt(response.prompt);
        setSuccessMessage("System prompt has been reset to baseline!");
        setTimeout(() => setSuccessMessage(""), 3000);
      } else {
        throw new Error("Failed to get baseline prompt");
      }
    } catch (err) {
      console.error(err);
      setError("Failed to reset prompt: " + err.message);
      // Refetch current prompt on error
      fetchCurrentPrompt();
    } finally {
      setIsLoading(false);
    }
  };

  // Fetch current prompt from backend
  const fetchCurrentPrompt = async () => {
    try {
      setIsLoading(true);
      const endpoint = sessionId 
        ? `/api/qa-prompt?session_id=${sessionId}`
        : '/api/qa-prompt';
      const response = await api.get(endpoint);
      
      if (response && response.prompt) {
        setPrompt(response.prompt);
        setTempPrompt(response.prompt);
        setError("");
      } else {
        throw new Error("No prompt returned from server");
      }
    } catch (err) {
      console.error(err);
      setError("Failed to fetch current prompt: " + err.message);
    } finally {
      setIsLoading(false);
    }
  };

  // Update prompt via API
  const handleUpdate = async () => {
    try {
      setIsLoading(true);
      setError("");
      
      // Validate required variables
      const requiredVars = ["{context}", "{chat_history}", "{question}"];
      const missingVars = requiredVars.filter(v => !tempPrompt.includes(v));
      
      if (missingVars.length > 0) {
        setError(`Missing required variables: ${missingVars.join(", ")}`);
        return;
      }

      const endpoint = sessionId ? `/api/qa-prompt?session_id=${sessionId}` : '/api/qa-prompt';
      const response = await api.put(endpoint, { prompt: tempPrompt });
      
      // Check if the response has an error detail
      if (response.detail) {
        throw new Error(response.detail);
      }

      setPrompt(tempPrompt);
      setSuccessMessage("Prompt updated successfully!");
      setTimeout(() => setSuccessMessage(""), 3000);
    } catch (err) {
      console.error('Update error:', err);
      // Extract the error detail if available, otherwise use the error message
      const errorMessage = err.detail || err.message;
      setError("Failed to update prompt: " + errorMessage);
    } finally {
      setIsLoading(false);
    }
  };

  // Cancel changes
  const handleCancel = () => {
    setTempPrompt(prompt);
    setError("");
  };

  // Detect if user changed text
  const isChanged = tempPrompt.trim() !== prompt.trim();

  if (isLoading && !tempPrompt) {
    return (
      <div className="prompt-editor-container loading">
        Loading...
      </div>
    );
  }

  return (
    <div className="prompt-editor-container">
      <div className="prompt-header">
        <h2>QA System Prompt</h2>
        <button className="prompt-close" onClick={() => setShowPopup(false)}> 
          <img src={closeIcon} alt="close"/>
        </button>
      </div>

      {error && <div className="error-message">{error}</div>}
      {successMessage && <div className="success-message">{successMessage}</div>}

      <div className="prompt-info">
        <p>This prompt template guides the AI in answering user queries. Required variables:</p>
        <ul>
          <li><code>{"{context}"}</code> - Retrieved context from the database</li>
          <li><code>{"{chat_history}"}</code> - Previous conversation history</li>
          <li><code>{"{question}"}</code> - Current user question</li>
        </ul>
      </div>

      <textarea
        className="prompt-textarea"
        value={tempPrompt}
        onChange={(e) => setTempPrompt(e.target.value)}
        placeholder="Enter the prompt template..."
      />

      <div className="prompt-actions">
        <button
          className="update-btn"
          onClick={handleUpdate}
          disabled={!isChanged || isLoading}
        >
          {isLoading ? "Updating..." : "Update"}
        </button>
        <button
          className="cancel-btn"
          onClick={handleCancel}
          disabled={!isChanged}
        >
          Cancel
        </button>
        {sessionId && (
          <button
            className="reset-btn"
            onClick={handleReset}
            disabled={isLoading}
          >
            Reset to Baseline
          </button>
        )}
      </div>
    </div>
  );
}
