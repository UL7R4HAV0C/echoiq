import { Link, useLocation } from 'react-router-dom'

export function TopBar() {
  const { pathname } = useLocation()
  const isAnalysis = pathname.startsWith('/calls/')

  return (
    <header className="h-14 bg-white border-b border-slate-200 flex items-center px-6 sticky top-0 z-50">
      <div className="flex items-center gap-4">
        {isAnalysis && (
          <Link
            to="/"
            className="text-sm text-slate-400 hover:text-slate-700 transition-colors mr-1"
          >
            ← Back
          </Link>
        )}
        <Link to="/" className="font-bold text-xl tracking-tight text-slate-900">
          Echo<span className="text-brand-600">IQ</span>
        </Link>
      </div>
      {!isAnalysis && (
        <div className="ml-auto">
          <Link
            to="/upload"
            className="bg-brand-600 hover:bg-brand-700 text-white text-sm font-medium px-4 py-2 rounded-lg transition-colors"
          >
            Upload Call
          </Link>
        </div>
      )}
    </header>
  )
}
