import { lazy, Suspense } from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import HomePage from './pages/HomePage';
import PlaygroundSetupPage from './pages/PlaygroundSetupPage';
import RunResultPage from './pages/RunResultPage';
import RegistryPage from './pages/RegistryPage';

const BenchmarksPage = lazy(() => import('./pages/BenchmarksPage'));

function PageFallback() {
  return (
    <div className="min-h-screen bg-[#090d16] text-slate-400 flex items-center justify-center text-xs font-mono">
      Loading view…
    </div>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <Suspense fallback={<PageFallback />}>
        <Routes>
          <Route path="/" element={<HomePage />} />
          <Route path="/playground" element={<PlaygroundSetupPage />} />
          <Route path="/playground/runs/:runId" element={<RunResultPage />} />
          <Route path="/registry" element={<RegistryPage />} />
          <Route path="/benchmarks" element={<BenchmarksPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </Suspense>
    </BrowserRouter>
  );
}
