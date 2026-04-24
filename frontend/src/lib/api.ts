import axios from 'axios'
import type {
  FullResponse, ListResponse, SummaryResponse,
  UploadResponse, PresignedUrlResponse,
} from './types'

const uploadApi = axios.create({
  baseURL: import.meta.env.VITE_UPLOAD_API_URL,
})

const resultsApi = axios.create({
  baseURL: import.meta.env.VITE_RESULTS_API_URL,
})


export async function uploadTranscript(alertId: string, transcriptJson: object): Promise<UploadResponse> {
  await uploadApi.post('/upload-transcription', { alert_id: alertId, ...transcriptJson })
  return { success: true, alert_id: alertId, s3_key: '', message: 'Transcript uploaded.' }
}

export async function uploadAudio(alertId: string, file: File): Promise<UploadResponse> {
  const { data: presigned } = await uploadApi.get<PresignedUrlResponse>('/presigned-url', {
    params: { alert_id: alertId, filename: file.name },
  })
  await axios.put(presigned.presigned_url, file, {
    headers: { 'Content-Type': presigned.content_type },
  })
  return { success: true, alert_id: alertId, s3_key: presigned.s3_key, message: 'Upload complete.' }
}

export async function getFullAnalysis(alertId: string): Promise<FullResponse> {
  const { data } = await resultsApi.get<FullResponse>(`/full/${alertId}`)
  return data
}

export async function getList(page = 1, pageSize = 25): Promise<ListResponse> {
  const { data } = await resultsApi.get<ListResponse>('/list', {
    params: { page, page_size: pageSize },
  })
  return data
}

export async function getSummary(): Promise<SummaryResponse> {
  const { data } = await resultsApi.get<SummaryResponse>('/summary')
  return data
}
