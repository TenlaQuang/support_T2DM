import { Suspense, lazy } from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { AuthProvider } from './context/AuthContext';
import { ProtectedRoute } from './components/ProtectedRoute';
import { LoginPage } from './pages/LoginPage';
import { RegisterPage } from './pages/RegisterPage';
import { DashboardPage } from './pages/DashboardPage';

const HealthTrackingPage = lazy(() =>
  import('./pages/HealthTrackingPage').then((m) => ({ default: m.HealthTrackingPage }))
);
const SettingsPage = lazy(() =>
  import('./pages/SettingsPage').then((m) => ({ default: m.SettingsPage }))
);
const AIConsultationPage = lazy(() =>
  import('./pages/AIConsultationPage').then((m) => ({ default: m.AIConsultationPage }))
);
const ExerciseMonitoringPage = lazy(() =>
  import('./pages/ExerciseMonitoringPage').then((m) => ({ default: m.ExerciseMonitoringPage }))
);
const NutritionDashboardPage = lazy(() =>
  import('./pages/nutrition/NutritionDashboardPage').then((m) => ({ default: m.NutritionDashboardPage }))
);
const NutritionProfilePage = lazy(() =>
  import('./pages/nutrition/NutritionProfilePage').then((m) => ({ default: m.NutritionProfilePage }))
);
const MealPlanGeneratorPage = lazy(() =>
  import('./pages/nutrition/MealPlanGeneratorPage').then((m) => ({ default: m.MealPlanGeneratorPage }))
);
const DailyMealPlanPage = lazy(() =>
  import('./pages/nutrition/DailyMealPlanPage').then((m) => ({ default: m.DailyMealPlanPage }))
);
const FoodDetailPage = lazy(() =>
  import('./pages/nutrition/FoodDetailPage').then((m) => ({ default: m.FoodDetailPage }))
);
const FoodDiaryPage = lazy(() =>
  import('./pages/nutrition/FoodDiaryPage').then((m) => ({ default: m.FoodDiaryPage }))
);
const NutritionProgressPage = lazy(() =>
  import('./pages/nutrition/NutritionProgressPage').then((m) => ({ default: m.NutritionProgressPage }))
);
const SafetyAlertPage = lazy(() =>
  import('./pages/nutrition/SafetyAlertPage').then((m) => ({ default: m.SafetyAlertPage }))
);
const AIExplanationPage = lazy(() =>
  import('./pages/nutrition/AIExplanationPage').then((m) => ({ default: m.AIExplanationPage }))
);

function RouteLoadingFallback() {
  return (
    <div
      style={{
        minHeight: '60vh',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        color: 'var(--dc-text-secondary)',
        fontSize: 15,
        fontWeight: 600,
      }}
    >
      Đang tải giao diện Diabetes Care...
    </div>
  );
}

export function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <Suspense fallback={<RouteLoadingFallback />}>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/register" element={<RegisterPage />} />

            <Route element={<ProtectedRoute />}>
              <Route path="/dashboard" element={<DashboardPage />} />

              {/* 9 Pages of Nutrition Recommendation Module */}
              <Route path="/nutrition" element={<NutritionDashboardPage />} />
              <Route path="/nutrition/profile" element={<NutritionProfilePage />} />
              <Route path="/nutrition/generate" element={<MealPlanGeneratorPage />} />
              <Route path="/nutrition/daily" element={<DailyMealPlanPage />} />
              <Route path="/nutrition/food/:foodId" element={<FoodDetailPage />} />
              <Route path="/nutrition/diary" element={<FoodDiaryPage />} />
              <Route path="/nutrition/progress" element={<NutritionProgressPage />} />
              <Route path="/nutrition/safety" element={<SafetyAlertPage />} />
              <Route path="/nutrition/explanation" element={<AIExplanationPage />} />

              {/* Other Global Shell Routes */}
              <Route path="/ai-consultation" element={<AIConsultationPage />} />
              <Route path="/exercise" element={<ExerciseMonitoringPage />} />
              <Route path="/health-tracking" element={<HealthTrackingPage />} />
              <Route path="/settings" element={<SettingsPage />} />
            </Route>

            <Route path="/" element={<Navigate to="/dashboard" replace />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </Suspense>
      </BrowserRouter>
    </AuthProvider>
  );
}

export default App;
