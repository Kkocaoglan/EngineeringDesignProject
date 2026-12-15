import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AuthProvider } from "./context/AuthContext";
import { LanguageProvider } from "./context/LanguageContext";
import { Navbar } from "./components/Navbar";
import { LiveNotifications } from "./components/LiveNotifications";
import { ProtectedRoute } from "./components/ProtectedRoute";
import Landing from "./pages/Landing";
import Login from "./pages/Login";
import Register from "./pages/Register";
import Market from "./pages/Market";
import Portfolio from "./pages/Portfolio";
import History from "./pages/History";

export default function App() {
  return (
    <BrowserRouter>
      <LanguageProvider>
        <AuthProvider>
          <div style={{ minHeight: "100vh", display: "flex", flexDirection: "column", background: "#0b1120", color: "#f8fafc" }}>
            <Navbar />
            <LiveNotifications />
            <main style={{ flex: 1 }}>
              <Routes>
                {/* Karşılama sayfası (giriş yapılmışsa /market'e yönlendirir) */}
                <Route path="/" element={<Landing />} />

                {/* Korumalı Sayfalar (Oturum açılmadıysa /login'e yönlendirir) */}
                <Route element={<ProtectedRoute />}>
                  <Route path="/market" element={<Market />} />
                  <Route path="/portfolio" element={<Portfolio />} />
                  <Route path="/history" element={<History />} />
                </Route>

                {/* Açık Rotalar */}
                <Route path="/login" element={<Login />} />
                <Route path="/register" element={<Register />} />

                {/* Bilinmeyen adresler */}
                <Route path="*" element={<Navigate to="/" replace />} />
              </Routes>
            </main>
          </div>
        </AuthProvider>
      </LanguageProvider>
    </BrowserRouter>
  );
}