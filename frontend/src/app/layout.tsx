import type { Metadata } from 'next'
import { Geist } from 'next/font/google'
import Link from 'next/link'
import './globals.css'

const geist = Geist({ subsets: ['latin'] })

export const metadata: Metadata = {
  title: 'EchoIQ — Customer Emotion & Dialect Intelligence',
  description: 'Collections call analysis powered by Gemini + Claude',
}

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className={geist.className}>
        <nav className="h-14 bg-white border-b border-slate-200 flex items-center px-6 gap-4 sticky top-0 z-50">
          <Link href="/" className="flex items-center gap-2 font-semibold text-slate-900 hover:text-blue-600 transition-colors">
            <span className="w-2 h-2 rounded-full bg-blue-600 inline-block" />
            EchoIQ
          </Link>
          <span className="text-slate-300">|</span>
          <span className="text-sm text-slate-500">Customer Emotion & Dialect Intelligence</span>
          <div className="ml-auto">
            <Link
              href="/upload"
              className="bg-blue-600 text-white text-sm px-4 py-1.5 rounded-md hover:bg-blue-700 transition-colors"
            >
              + New Upload
            </Link>
          </div>
        </nav>
        <main className="bg-slate-50 min-h-screen">{children}</main>
      </body>
    </html>
  )
}
