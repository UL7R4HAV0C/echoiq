import { Routes, Route } from 'react-router-dom'
import { TopBar } from './components/TopBar'
import { HomePage } from './pages/HomePage'
import { UploadPage } from './pages/UploadPage'
import { CallAnalysisPage } from './pages/CallAnalysisPage'

export default function App() {
  return (
    <div className="min-h-screen bg-slate-50">
      <TopBar />
      <Routes>
        <Route path="/" element={<HomePage />} />
        <Route path="/upload" element={<UploadPage />} />
        <Route path="/calls/:alert_id" element={<CallAnalysisPage />} />
      </Routes>
    </div>
  )
}
