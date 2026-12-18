import { createRoot } from 'react-dom/client';
import { BrowserRouter, Route, Routes } from 'react-router-dom';
import { AuthProvider } from './auth/AuthContext';
import RequireAuth from './auth/RequireAuth';
import Layout from './components/Layout';
import Admin from './pages/Admin';
import AlertRules from './pages/AlertRules';
import Notifications from './pages/Notifications';
import AlertTriggers from './pages/AlertTriggers';
import Callback from './pages/Callback';
import Copilot from './pages/Copilot';
import Dashboard from './pages/Dashboard';
import Health from './pages/Health';
import Login from './pages/Login';
import MarketData from './pages/MarketData';
import Portfolio from './pages/Portfolio';
import Radar from './pages/Radar';
import Replay from './pages/Replay';
import Screener from './pages/Screener';
import SharedView from './pages/SharedView';
import StrategyLab from './pages/StrategyLab';
import Watchlists from './pages/Watchlists';
import './index.css';

createRoot(document.getElementById('root')!).render(
  <BrowserRouter>
    <AuthProvider>
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route path="/callback" element={<Callback />} />
        {/* Public read-only shares: the signed token is the authorization. */}
        <Route path="/share/:token" element={<SharedView />} />
        <Route element={<RequireAuth />}>
          <Route element={<Layout />}>
            <Route index element={<Dashboard />} />
            <Route path="/market-data" element={<MarketData />} />
            <Route path="/screener" element={<Screener />} />
            <Route path="/radar" element={<Radar />} />
            <Route path="/replay" element={<Replay />} />
            <Route path="/strategy-lab" element={<StrategyLab />} />
            <Route path="/copilot" element={<Copilot />} />
            <Route path="/watchlists" element={<Watchlists />} />
            <Route path="/portfolio" element={<Portfolio />} />
            <Route path="/alert-rules" element={<AlertRules />} />
            <Route path="/notifications" element={<Notifications />} />
            <Route path="/triggers" element={<AlertTriggers />} />
            <Route path="/admin" element={<Admin />} />
            <Route path="/health" element={<Health />} />
          </Route>
        </Route>
      </Routes>
    </AuthProvider>
  </BrowserRouter>,
);
