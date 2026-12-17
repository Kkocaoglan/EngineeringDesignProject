import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { useLanguage } from "../context/languageContextDef";
import { ApiError } from "../api/client";
import { validatePasswordStrength, validateUsernameInput } from "../utils/format";

export default function Register() {
  const [username, setUsername] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const { register, login } = useAuth();
  const { lang } = useLanguage();
  const en = lang === "en";
  const navigate = useNavigate();

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");

    const usernameError = validateUsernameInput(username, en);
    if (usernameError) {
      setError(usernameError);
      return;
    }

    const passwordError = validatePasswordStrength(password, en);
    if (passwordError) {
      setError(passwordError);
      return;
    }

    if (password !== confirmPassword) {
      setError(en ? "Passwords do not match." : "Şifreler birbiriyle eşleşmiyor.");
      return;
    }

    setLoading(true);

    try {
      // 1. Kayıt ol
      await register(email, password, username.trim() || undefined);
      // 2. Otomatik giriş yap ve markete yönlendir
      await login(email, password);
      navigate("/market");
    } catch (err) {
      if (err instanceof ApiError) {
        if (en && err.code === "USERNAME_TAKEN") {
          setError("This username is already taken.");
        } else if (en && err.code === "EMAIL_TAKEN") {
          setError("An account with this email already exists.");
        } else {
          setError(err.message);
        }
      } else {
        setError(
          en
            ? "An error occurred while signing up. Please try again."
            : "Kayıt olunurken bir hata oluştu. Lütfen tekrar deneyin."
        );
      }
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="login-page">
      <section className="login-card">
        <img
          src="/logo.png"
          alt={en ? "Virtual Portfolio logo" : "Sanal Portföy logosu"}
          className="login-logo-img"
        />

        <h1>{en ? "Create Account" : "Hesap Oluştur"}</h1>
        <p className="login-subtitle">
          {en ? "Join Virtual Portfolio and track the market." : "Sanal Portföy'e katıl ve piyasayı takip et."}
        </p>

        <form onSubmit={handleSubmit}>
          <label htmlFor="register-username">
            {en ? "Username (optional)" : "Kullanıcı Adı (isteğe bağlı)"}
          </label>
          <input
            id="register-username"
            type="text"
            autoComplete="username"
            placeholder={en ? "e.g. trader_01" : "ör. trader_01"}
            value={username}
            onChange={(event) => setUsername(event.target.value)}
            maxLength={32}
            disabled={loading}
          />

          <label htmlFor="register-email">{en ? "Email" : "E-posta"}</label>
          <input
            id="register-email"
            type="email"
            autoComplete="email"
            placeholder={en ? "you@example.com" : "ornek@mail.com"}
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            disabled={loading}
            required
          />

          <label htmlFor="register-password">{en ? "Password" : "Şifre"}</label>
          <input
            id="register-password"
            type="password"
            autoComplete="new-password"
            placeholder={en ? "At least 8 characters, 1 letter & 1 number" : "En az 8 karakter, 1 harf ve 1 rakam"}
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            minLength={8}
            disabled={loading}
            required
          />
          <p className="auth-field-hint" data-testid="password-strength-hint">
            {en
              ? "Must be at least 8 characters with at least one letter and one number."
              : "En az 8 karakter olmalı, en az bir harf ve bir rakam içermelidir."}
          </p>

          <label htmlFor="confirm-password">{en ? "Confirm Password" : "Şifre Tekrar"}</label>
          <input
            id="confirm-password"
            type="password"
            placeholder={en ? "Re-enter your password" : "Şifreni tekrar gir"}
            value={confirmPassword}
            onChange={(event) => setConfirmPassword(event.target.value)}
            disabled={loading}
            required
          />

          {error && (
            <p role="alert" className="order-error">
              {error}
            </p>
          )}

          <button type="submit" disabled={loading}>
            {loading ? (en ? "Signing up..." : "Kayıt olunuyor...") : en ? "Sign Up" : "Kayıt Ol"}
          </button>
        </form>

        <p className="login-footer">
          {en ? "Already have an account?" : "Zaten hesabın var mı?"}{" "}
          <Link to="/login">{en ? "Log In" : "Giriş Yap"}</Link>
        </p>

        <p className="login-warning">
          {en
            ? "Virtual balance — no real money or assets. Not investment advice."
            : "Sanal bakiye — gerçek para ve varlık yoktur. Yatırım tavsiyesi değildir."}
        </p>
      </section>
    </main>
  );
}
