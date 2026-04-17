import { useState } from "react";
import "../css/SignInPage.css";

export default function SignInPage() {
    const [step, setStep] = useState(1);
    const [userId, setUserId] = useState("");
    const [password, setPassword] = useState("");

    const handleContinue = (e) => {
        e.preventDefault();
        if (userId.trim()) {
            setStep(2);
        }
    };

    const handleEdit = () => {
        setStep(1);
        setPassword("");
    };

    const handleSignIn = (e) => {
        e.preventDefault();
        // Handle login API here
        console.log("User:", userId, "Password:", password);
    };

    return (
        <div className="login-container">
            <div className="login-card">
                <h1 className="login-title">Sign in</h1>
                <br />
                <span className="login-subtitle">
                    New customer?
                    <button type="submit" className="login-account">Create new account.</button>
                </span>
                <br />
                <br />
                {step === 1 && (
                    <div>
                        <label className="login-label">User ID or Verizon mobile number</label>
                        <div>
                            <input
                                type="text"
                                className="login-input"
                                value={userId}
                                onChange={(e) => setUserId(e.target.value)}
                                required
                            />
                            <div className="login-helper">
                                If you're a Home customer, enter your user ID.
                            </div>
                        </div>
                        <br />
                        <br />
                        <button type="submit" className="login-link">
                            Forgot user ID or password
                        </button>
                        <button
                            type="submit"
                            className="login-button"
                            disabled={!userId.trim()}
                            onClick={handleContinue}
                        >
                            Continue
                        </button>
                    </div>
                )}

                {step === 2 && (
                    <div>
                        <div className="login-helper">You entered <br />
                            <span className="login-userid">{userId}</span>
                        </div>
                        <button type="button" className="login-edit" onClick={handleEdit}>
                            Edit
                        </button>
                        <br />
                        <br />
                        <div>
                            <label className="login-label">Password</label>
                            <input
                                type="password"
                                className="login-input"
                                value={password}
                                onChange={(e) => setPassword(e.target.value)}
                                required
                            />
                        </div>

                        <div className="login-options">
                            <div className="forgot-password">
                                <span className="remember-label">
                                    <input type="checkbox" className="remember-userid" />
                                    <label style={{ fontSize: "0.925rem" }}>Remember user ID</label>
                                </span>
                            </div>
                            <div className="forgot-password">
                                <button type="submit" className="login-link">
                                    Forgot password
                                </button>
                            </div>
                        </div>

                        <button
                            type="submit"
                            className="login-button"
                            disabled={!password.trim()}
                            onClick={handleSignIn}
                        >
                            Sign in
                        </button>
                    </div>
                )}

            </div>
        </div>
    );
}
