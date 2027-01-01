import { useState, lazy, Suspense } from 'react';
import { BrowserRouter as Router, Routes, Route, useLocation } from 'react-router-dom';
import { AppProvider, useAppSlice } from './lib/AppContext';
import { AuthProvider, useAuth } from './lib/AuthContext';
import { Layout } from './components/Layout';
import { SplashScreen } from './components/SplashScreen';
import { AutoUpdater } from './components/AutoUpdater';
import { BirdOnboardingTour } from './components/BirdOnboardingTour';

const PaywallScreen = lazy(() => import('./components/PaywallScreen').then(m => ({ default: m.PaywallScreen })));
const PublicBirdShowcase = lazy(() => import('./pages/PublicBirdShowcase').then(m => ({ default: m.PublicBirdShowcase })));


// Login carregado sob demanda com prefetch imediato no início da aplicação
const loginPromise = import('./pages/Login');
const Login = lazy(() => loginPromise.then(m => ({ default: m.Login })));

function AppContent() {
  const location = useLocation();
  const { isReady, isInitialSyncDone } = useAppSlice('isReady', 'isInitialSyncDone');
  const { user, loading: authLoading, isExpired, isAdmin } = useAuth();

  // ── Estado de upgrade ──
  const [showUpgradeFromPopup, setShowUpgradeFromPopup] = useState(false);

  // ── Rota Pública de Compartilhamento (Visualização da Ave / Vitrine externa sem exigir login) ──
  if (location.pathname.startsWith('/p/')) {
    return (
      <Suspense fallback={<SplashScreen isLoading />}>
        <Routes>
          <Route path="/p/ave/:id" element={<PublicBirdShowcase />} />
          <Route path="/p/vitrine/:id" element={<PublicBirdShowcase />} />
        </Routes>
      </Suspense>
    );
  }

  // ── Estado do tour guiado inicial é controlado por BirdOnboardingTour ──

  // Se não estiver autenticado e a checagem inicial já concluiu, exibe a tela de login imediatamente
  if (!user && !authLoading) {
    return (
      <Suspense fallback={<SplashScreen isLoading={true} />}>
        <Login />
      </Suspense>
    );
  }

  // Se o período de testes ou assinatura expirou (e não for conta de admin), exibe a tela de bloqueio total
  if (user && isReady && isExpired && !isAdmin) {
    return (
      <Suspense fallback={<SplashScreen isLoading />}>
        <PaywallScreen />
      </Suspense>
    );
  }

  const isAppLoading = authLoading || !isReady || !isInitialSyncDone;

  return (
    <>
      {/* 🌟 SPLASH SCREEN ANIMADA: Fundo escuro com logo diminuindo e transição lisa ao carregar/logar */}
      <SplashScreen isLoading={isAppLoading} />

      {/* Renderiza o App apenas quando autenticado e com banco pronto */}
      {user && isReady && isInitialSyncDone && (
        <>
          {!isAdmin && <BirdOnboardingTour userId={user.id} />}

          {/* App Routes com resposta síncrona instantânea (0ms sem desmontagem de telas) */}
          <Routes>
            <Route
              path="/"
              element={
                <Layout
                  showUpgradeModal={showUpgradeFromPopup}
                  onUpgradeModalClose={() => setShowUpgradeFromPopup(false)}
                  isTrialPopupOpen={false}
                />
              }
            >
              <Route index element={null} />
              <Route path="birds" element={null} />
              <Route path="vitrine" element={null} />
              <Route path="sales" element={null} />
              <Route path="vendas" element={null} />
              <Route path="settings" element={null} />
              <Route path="*" element={null} />
            </Route>
          </Routes>
        </>
      )}
    </>
  );
}

function App() {
  return (
    <Router>
      <AutoUpdater />
      <AuthProvider>
        <AppProvider>
          <AppContent />
        </AppProvider>
      </AuthProvider>
    </Router>
  );
}

export default App;
