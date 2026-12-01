export const PUBLIC_DEMO_NOTICE = 'Public Demonstration — Explore LabNexus using fictional sample data. Real-device monitoring and permanent record modifications are disabled in this hosted version.'
export const LOCAL_MONITORING_NOTICE = 'Computer monitoring is local-only. Connect authorized monitoring agents in the local LabNexus installation.'

export function resolvePreviewMode(environment = {}) {
  const publicDemo = environment.VITE_PUBLIC_DEMO === 'true'
  const protectedPreview = environment.VITE_PROTECTED_PREVIEW === 'true'
  return { publicDemo, hostedPreview: publicDemo || protectedPreview }
}
