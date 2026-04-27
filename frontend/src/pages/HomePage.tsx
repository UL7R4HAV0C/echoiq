import { CallsTable } from '@/components/calls/CallsTable'

export function HomePage() {
  return (
    <main className="max-w-6xl mx-auto px-6 py-8">
      <div className="mb-8">
        <h1 className="text-2xl font-semibold text-slate-900">Call Intelligence</h1>
        <p className="text-sm text-slate-400 mt-1">All recorded calls with emotion and dialect analysis</p>
      </div>
      <CallsTable />
    </main>
  )
}
