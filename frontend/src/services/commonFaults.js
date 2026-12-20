export function commonFaultQuery({ page = 1, search = '', category = '', lab = '', scope = '' } = {}) {
  const params = new URLSearchParams({ page: String(page), limit: '30' })
  if (search.trim()) params.set('search', search.trim())
  if (category) params.set('category', category)
  if (lab) params.set('lab_id', lab)
  if (scope) params.set('record_scope', scope)
  return params
}

// The title is a server-owned taxonomy label, never a complaint or device name.
export function commonFaultDraft(title) {
  return 'Help me investigate this reported condition: ' + title + '. What safe checks can I perform?'
}
