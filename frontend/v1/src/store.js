import { configureStore } from "@reduxjs/toolkit";
import chatReducer from "./reducer.js";

export const store = configureStore({
  reducer: {
    chat: chatReducer,
  },
});
