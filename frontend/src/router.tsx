import { createBrowserRouter, Navigate } from 'react-router'
import { AppLayout, RequireRole } from './components/Layout'
import { AuditPage } from './routes/admin/AuditPage'
import { UsersPage } from './routes/admin/UsersPage'
import { CriteriaSetEditorPage } from './routes/criteria/CriteriaSetEditorPage'
import { CriteriaSetsPage } from './routes/criteria/CriteriaSetsPage'
import { KbDetailPage } from './routes/kb/KbDetailPage'
import { KbListPage } from './routes/kb/KbListPage'
import { LoginPage } from './routes/LoginPage'
import { ErrorPage, NotFoundPage } from './routes/NotFoundPage'
import { PackageDetailPage } from './routes/packages/PackageDetailPage'
import { PackageFormPage } from './routes/packages/PackageFormPage'
import { PackagesPage } from './routes/packages/PackagesPage'
import { SummaryPage } from './routes/packages/SummaryPage'

export const router = createBrowserRouter([
  { path: '/login', element: <LoginPage /> },
  {
    element: <AppLayout />,
    errorElement: <ErrorPage />,
    children: [
      { index: true, element: <Navigate to="/packages" replace /> },
      { path: 'packages', element: <PackagesPage /> },
      { path: 'packages/new', element: <RequireRole roles={['ADMIN', 'CHUYEN_VIEN']}><PackageFormPage /></RequireRole> },
      { path: 'packages/:id', element: <PackageDetailPage /> },
      { path: 'packages/:id/edit', element: <RequireRole roles={['ADMIN', 'CHUYEN_VIEN']}><PackageFormPage /></RequireRole> },
      // pdf.js nặng (~1 MB) → tách chunk, chỉ tải khi vào màn duyệt
      { path: 'packages/:id/bidders/:bidderId', lazy: () => import('./routes/packages/BidderNotebookPage').then((m) => ({ Component: m.BidderNotebookPage })) },
      { path: 'packages/:id/bidders/:bidderId/review', lazy: () => import('./routes/packages/ReviewPage').then((m) => ({ Component: m.ReviewPage })) },
      { path: 'packages/:id/summary', element: <SummaryPage /> },
      { path: 'kb', element: <KbListPage /> },
      { path: 'kb/:id', element: <KbDetailPage /> },
      { path: 'criteria-sets', element: <CriteriaSetsPage /> },
      { path: 'criteria-sets/:id', element: <CriteriaSetEditorPage /> },
      { path: 'admin/users', element: <RequireRole roles={['ADMIN']}><UsersPage /></RequireRole> },
      { path: 'admin/audit', element: <RequireRole roles={['ADMIN']}><AuditPage /></RequireRole> },
      { path: '*', element: <NotFoundPage /> },
    ],
  },
])
