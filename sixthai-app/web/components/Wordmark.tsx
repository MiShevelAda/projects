export function Wordmark({ tone = 'light', className = '' }: { tone?: 'light' | 'dark'; className?: string }) {
  return (
    <span
      className={`inline-flex items-baseline text-[15px] font-semibold uppercase tracking-[0.28em] ${
        tone === 'dark' ? 'text-white' : 'text-night'
      } ${className}`}
      aria-label="SixthAI"
    >
      <span aria-hidden="true">Sixth</span>
      <span aria-hidden="true" className={tone === 'dark' ? 'text-coral' : 'text-coral-deep'}>
        AI
      </span>
    </span>
  );
}
