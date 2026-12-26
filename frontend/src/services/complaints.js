import { requestJson } from './api.js'

export const getStaffSession = () => requestJson('/api/staff/session')
export const signInStaff = (body) => requestJson('/api/staff/session', { method: 'POST', body })
export const signOutStaff = () => requestJson('/api/staff/session', { method: 'DELETE' })
export const getComplaintLabs = (studentAccess) => requestJson('/api/complaints/labs', { studentAccess })
export const getComplaintComputers = (id, studentAccess) => requestJson(`/api/complaints/labs/${id}/computers`, { studentAccess })
export const getComplaints = (staff, filters) => {
  const query = new URLSearchParams(Object.entries(filters).filter(([, value]) => value))
  return requestJson(`/api/complaints${staff ? '/staff' : ''}?${query}`)
}
export const submitComplaint = (body, studentAccess) => requestJson('/api/complaints', { method: 'POST', body, studentAccess })
export const solveComplaint = (id) => requestJson(`/api/complaints/${id}/solve`, { method: 'POST' })
