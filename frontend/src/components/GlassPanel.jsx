export function GlassPanel({ as: Element = 'section', className = '', children, ...props }) {
  return <Element className={`glass-panel ${className}`.trim()} {...props}>{children}</Element>
}
