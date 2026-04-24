export type TabId = 'overview' | 'turns' | 'arc' | 'preprocessing' | 'bonus'

const TABS: { id: TabId; label: string }[] = [
  { id: 'overview',      label: 'Overview' },
  { id: 'preprocessing', label: 'Preprocessing' },
  { id: 'turns',         label: 'Turn-by-Turn' },
  { id: 'arc',           label: 'Emotional Arc' },
  { id: 'bonus',         label: 'Bonus' },
]

interface Props {
  active: TabId
  onChange: (tab: TabId) => void
}

export function TabBar({ active, onChange }: Props) {
  return (
    <div className="flex border-b border-slate-200 bg-white sticky top-14 z-40">
      {TABS.map(tab => (
        <button
          key={tab.id}
          onClick={() => onChange(tab.id)}
          className={[
            'px-5 py-3.5 text-sm font-medium border-b-2 transition-colors',
            active === tab.id
              ? 'border-brand-600 text-brand-600'
              : 'border-transparent text-slate-500 hover:text-slate-800 hover:border-slate-300',
          ].join(' ')}
        >
          {tab.label}
        </button>
      ))}
    </div>
  )
}
