import { cn } from '@/lib/utils'

interface BadgeProps {
  children: React.ReactNode
  className?: string
  variant?: 'default' | 'blue' | 'red' | 'green' | 'amber' | 'purple' | 'gray'
}

const variantMap: Record<string, string> = {
  default: 'bg-slate-100 text-slate-600',
  blue:    'bg-brand-50 text-brand-600',
  red:     'bg-red-50 text-red-700',
  green:   'bg-green-50 text-green-700',
  amber:   'bg-amber-50 text-amber-700',
  purple:  'bg-purple-50 text-purple-700',
  gray:    'bg-gray-100 text-gray-600',
}

export function Badge({ children, className, variant = 'default' }: BadgeProps) {
  return (
    <span className={cn(
      'inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium',
      variantMap[variant],
      className,
    )}>
      {children}
    </span>
  )
}
