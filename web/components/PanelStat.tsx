export const PANEL_INPUT_CLASS =
  'border dark:border-gray-600 rounded px-3 py-2 bg-white dark:bg-gray-800 dark:text-gray-100 focus:outline-none focus:ring-2 focus:ring-black dark:focus:ring-gray-400 w-full text-sm'

export function PanelStat({
  label,
  value,
  highlight,
}: {
  label: string
  value: string
  highlight?: boolean
}) {
  return (
    <div className="rounded-lg border dark:border-gray-700 p-3 flex flex-col gap-1">
      <span className="text-xs text-gray-500 dark:text-gray-400 uppercase tracking-wide">{label}</span>
      <span className={`text-base font-semibold ${highlight ? 'text-green-600 dark:text-green-400' : ''}`}>
        {value}
      </span>
    </div>
  )
}
