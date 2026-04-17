// src/App.js
import React from 'react';
import { BrowserRouter as Router, Routes, Route, NavLink } from 'react-router-dom';

import ComparePage from './Pages/ComparePage';
import DealsPage from './Pages/DealsPage';
import InSightsPage from './Pages/InSightsPage';
import SignInPage from './Pages/SignInPage';
import './App.css';
import infiniteLogo from './Assests/infinite-logo.png';
import Chat from './Pages/Chat';

export default function App() {

  return (
    <>
      <Router>
        <div className="app-container">
          <header className="main-header">
            <nav className="main-nav">
              <div className="nav-left">
                <img src={infiniteLogo} alt="Infinite" className="carrier-logo verizon" />
                <NavLink to="/">Insights</NavLink>
                <NavLink to="/chat">Chat</NavLink>
                <NavLink to="/device&deals">Device&Deals</NavLink>
                <NavLink to="/plans">Plans</NavLink>
              </div>
            </nav>
          </header>

          <main className="main-content">
            <Routes>
              <Route path="/" element={<InSightsPage />} />
              <Route path="/chat" element={<Chat />} />
              <Route path="/device&deals" element={<DealsPage />} />
              <Route path="/plans" element={<ComparePage />} />
              <Route path="/signin" element={<SignInPage />} />
            </Routes>
          </main>

          {/* <Chatbot /> */}
        </div>
      </Router>
    </>
  );
}
