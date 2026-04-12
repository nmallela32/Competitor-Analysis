import { createSlice } from "@reduxjs/toolkit";

const initialState = {
  messages: [],
  sessionId: null,
};

const chatSlice = createSlice({
  name: "chat",
  initialState,
  reducers: {
    setMessages: (state, action) => {
      state.messages = action.payload;
    },
    addMessage: (state, action) => {
      state.messages.push(action.payload);
    },
    clearMessages: (state) => {
      state.messages = [];
    },
    setSessionId: (state, action) => {
      state.sessionId = action.payload;
    },
  },
});

export const { setMessages, addMessage, clearMessages, setSessionId } = chatSlice?.actions;
export default chatSlice.reducer;
