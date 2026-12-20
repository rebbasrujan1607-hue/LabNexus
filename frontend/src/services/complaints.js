import { requestJson } from './api.js'

export const getStaffSession = () => requestJson('/api/staff/session')
export const signInStaff = (body) => requestJson('/api/staff/session', { method: 'POST', body })
export const signOutStaff = () => requestJson('/api/staff/session', { method: 'DELETE' })
export const getComplaintLabs = () => requestJson('/api/complaints/labs')
export const getComplaintComputers = (id) => requestJson(`/api/complaints/labs/${id}/computers`)
export const getComplaints = (staff, filters) => {
  const query = new URLSearchParams(Object.entries(filters).filter(([, value]) => value))
  return requestJson(`/api/complaints${staff ? '/staff' : ''}?${query}`)
}
export const submitComplaint = (body) => requestJson('/api/complaints', { method: 'POST', body })
export const solveComplaint = (id) => requestJson(`/api/complaints/${id}/solve`, { method: 'POST' })
