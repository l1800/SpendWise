// שכבת התקשורת היחידה עם ה-API — כל קריאה עוברת מכאן.
// `ApiError` נושאת את קוד הסטטוס כדי שהמסך יוכל להבדיל בין "אין הרשאה"
// ל"השרת נפל" ולהגיב בהתאם.

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message)
    this.name = 'ApiError'
  }
}

export async function requestJson<T>(path: string, options?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(path, {
      credentials: 'include',
      ...options,
      headers: { 'Content-Type': 'application/json', ...options?.headers },
    })
  } catch {
    throw new ApiError(0, 'לא ניתן להגיע לשרת. בדקו את החיבור ונסו שוב.')
  }
  if (!response.ok) {
    let message = `הבקשה נכשלה (${response.status})`
    try {
      const body = (await response.json()) as { error?: string; message?: string }
      message = body.error ?? body.message ?? message
    } catch { /* גוף לא-JSON — נשארים עם ההודעה הכללית */ }
    throw new ApiError(response.status, message)
  }
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}
