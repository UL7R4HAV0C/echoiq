'use client'
import { CallsTable } from '@/components/calls/CallsTable'

export default function HomePage() {
  return (
    <div className="max-w-4xl mx-auto px-4 py-8">
      <div className="flex items-center justify-between mb-6">
        <h1 className="text-2xl font-semibold text-slate-900">All Calls</h1>
      </div>
      <CallsTable />
    </div>
  )
}
