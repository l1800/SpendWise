import { useEffect, useMemo, useRef, useState } from 'react'
import AutoAwesomeRounded from '@mui/icons-material/AutoAwesomeRounded'
import CloseRounded from '@mui/icons-material/CloseRounded'
import SendRounded from '@mui/icons-material/SendRounded'
import SmartToyRounded from '@mui/icons-material/SmartToyRounded'
import type { KeyboardEvent } from 'react'

/*
  רכיב הצ'אט החכם — חלון צף בפינת המסך.
  שולח את השאלה לשרת בנתיב /assistant/ask,
  ומציג את התשובה הממוקדת. כשאין ודאות מלאה — מציג
  אפשרויות מדויקות לבחירה במקום לנחש.
*/

type ChatRole = 'user' | 'assistant'

type ChatMessage = {
  id: number
  role: ChatRole
  text: string
  /** סימון לתשובת מערכת שהיא בקשת הבהרה או שגיאה */
  tone?: 'normal' | 'clarify' | 'error'
}

type AssistantResponse = {
  kind: 'explain' | 'data' | 'clarify' | 'error'
  answer: string
  confidence: number
  suggestions: string[]
}

const WELCOME: ChatMessage = {
  id: 0,
  role: 'assistant',
  text:
    'שלום! אני העוזר החכם של שקלול.\n' +
    'אפשר לשאול אותי על מצב התקציב, על ההוצאות, על החיסכון — ' +
    'או לבקש הסבר על מושג במערכת.\n\n' +
    'למשל: "מה התקציב נטו שלי?", "כמה הוצאתי על מזון וסופר?", ' +
    '"מה זה ציון לחץ פיננסי?"',
}

const MAX_LENGTH = 500

/** שומר על טקסט בטוח להצגה — מטפל בשבירות שורה בלי HTML גולמי. */
const messageLines = (text: string) => text.split('\n')

/*
  סוג של שורת תשובה — לקביעת העיצוב:
  • heading  — שורה שמוקפת בכוכביות (**...**), כותרת התשובה
  • amount   — שורת נתון עם סכום או אחוזים, מודגשת מעט
  • bullet   — שורת רשימה, מוצגת עם נקודת תבליט
  • text     — טקסט רגיל
*/
type LineKind = 'heading' | 'amount' | 'bullet' | 'text'

const AMOUNT_RE = /\d[\d,]*\s*ש"ח|\d+%|\*\*.*\*\*/

function lineKind(line: string): LineKind {
  const trimmed = line.trim()
  if (!trimmed) return 'text'
  if (/^\*\*.*\*\*$/.test(trimmed)) return 'heading'
  if (trimmed.startsWith('•')) return 'bullet'
  if (AMOUNT_RE.test(trimmed)) return 'amount'
  return 'text'
}

/** מנקה כוכביות הדגשה ומחזיר טקסט נקי להצגה. */
const cleanLine = (line: string) => line.replace(/\*\*/g, '').replace(/^•\s*/, '')

function AssistantChat() {
  const [isOpen, setIsOpen] = useState(false)
  const [hasUnread, setHasUnread] = useState(false)
  const [messages, setMessages] = useState<ChatMessage[]>([WELCOME])
  const [input, setInput] = useState('')
  const [isSending, setIsSending] = useState(false)
  const [suggestions, setSuggestions] = useState<string[]>([])
  const nextId = useRef(1)
  const scrollAnchor = useRef<HTMLDivElement | null>(null)
  const inputRef = useRef<HTMLTextAreaElement | null>(null)

  useEffect(() => {
    scrollAnchor.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [messages, isSending])

  useEffect(() => {
    if (isOpen) {
      setHasUnread(false)
      window.setTimeout(() => inputRef.current?.focus(), 180)
    }
  }, [isOpen])

  // סגירה במקש Escape — התנהגות צפויה לחלון דו־שיח
  useEffect(() => {
    if (!isOpen) return
    const onKey = (event: globalThis.KeyboardEvent) => {
      if (event.key === 'Escape') setIsOpen(false)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [isOpen])

  const pushMessage = (message: Omit<ChatMessage, 'id'>) => {
    setMessages((current) => [...current, { ...message, id: nextId.current++ }])
  }

  const sendQuestion = async (raw: string) => {
    const question = raw.trim()
    if (!question || isSending) return

    pushMessage({ role: 'user', text: question })
    setInput('')
    setSuggestions([])
    setIsSending(true)

    try {
      const response = await fetch('/assistant/ask', {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message: question.slice(0, MAX_LENGTH) }),
      })

      if (!response.ok) {
        const failure: AssistantResponse = {
          kind: 'error',
          answer: 'לא הצלחתי לקבל תשובה מהמערכת. אפשר לנסות שוב בעוד רגע.',
          confidence: 0,
          suggestions: [],
        }
        pushMessage({ role: 'assistant', text: failure.answer, tone: 'error' })
        return
      }

      const data = (await response.json()) as Partial<AssistantResponse>
      const answer = (data.answer || '').trim() || 'לא נמצאה תשובה לשאלה הזו. אפשר לנסח שוב?'
      const tone = data.kind === 'clarify' ? 'clarify' : data.kind === 'error' ? 'error' : 'normal'

      pushMessage({ role: 'assistant', text: answer, tone })
      setSuggestions(Array.isArray(data.suggestions) ? data.suggestions.slice(0, 4) : [])
      if (!isOpen) setHasUnread(true)
    } catch {
      pushMessage({
        role: 'assistant',
        text: 'אירעה תקלה בתקשורת עם השרת. כדאי לבדוק את החיבור ולנסות שוב.',
        tone: 'error',
      })
    } finally {
      setIsSending(false)
    }
  }

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault()
      void sendQuestion(input)
    }
  }

  const renderedMessages = useMemo(
    () =>
      messages.map((message) => ({
        ...message,
        lines: messageLines(message.text).map((line) => ({
          raw: line,
          kind: lineKind(line),
          text: cleanLine(line),
        })),
      })),
    [messages],
  )

  return (
    <>
      <button
        type="button"
        className={`assistant-launcher${isOpen ? ' open' : ''}`}
        onClick={() => setIsOpen((open) => !open)}
        aria-label={isOpen ? 'סגירת העוזר החכם' : 'פתיחת העוזר החכם'}
        aria-expanded={isOpen}
      >
        <span className="assistant-launcher-halo" aria-hidden="true" />
        {isOpen ? <CloseRounded /> : <AutoAwesomeRounded />}
        {!isOpen && hasUnread && <i className="assistant-launcher-dot" />}
      </button>

      {isOpen && (
        <section className="assistant-panel" dir="rtl" role="dialog" aria-label="העוזר החכם">
          <header className="assistant-head">
            <span className="assistant-badge">
              <SmartToyRounded />
            </span>
            <div className="assistant-head-copy">
              <strong>העוזר החכם</strong>
              <small>
                <i className="assistant-status" aria-hidden="true" />
                מסביר, מנתח ומכוון — הכול על כלכלת הבית
              </small>
            </div>
            <button
              type="button"
              className="icon-button"
              onClick={() => setIsOpen(false)}
              aria-label="סגירה"
            >
              <CloseRounded />
            </button>
          </header>

          <div className="assistant-body">
            {renderedMessages.map((message) => (
              <article
                key={message.id}
                className={`assistant-bubble ${message.role}${message.tone && message.tone !== 'normal' ? ` ${message.tone}` : ''}`}
              >
                {message.lines.map((line, index) =>
                  line.kind === 'text' ? (
                    <p key={index} className="bubble-text">{line.text || ' '}</p>
                  ) : (
                    <p key={index} className={`bubble-line bubble-${line.kind}`}>
                      {line.kind === 'bullet' && <i className="bubble-bullet" aria-hidden="true" />}
                      <span>{line.text}</span>
                    </p>
                  ),
                )}
              </article>
            ))}

            {isSending && (
              <article className="assistant-bubble assistant typing" aria-live="polite">
                <span /><span /><span />
                <em>רגע, בודקת את הנתונים…</em>
              </article>
            )}

            {!isSending && suggestions.length > 0 && (
              <div className="assistant-suggestions">
                <small>אפשר גם לשאול:</small>
                <div>
                  {suggestions.map((suggestion) => (
                    <button
                      key={suggestion}
                      type="button"
                      onClick={() => void sendQuestion(suggestion)}
                    >
                      {suggestion}
                    </button>
                  ))}
                </div>
              </div>
            )}

            <div ref={scrollAnchor} />
          </div>

          <form
            className="assistant-composer"
            onSubmit={(event) => {
              event.preventDefault()
              void sendQuestion(input)
            }}
          >
            <textarea
              ref={inputRef}
              value={input}
              onChange={(event) => setInput(event.target.value.slice(0, MAX_LENGTH))}
              onKeyDown={handleKeyDown}
              placeholder="שאלו אותי משהו על התקציב, ההוצאות או החיסכון…"
              rows={1}
              disabled={isSending}
            />
            <button
              type="submit"
              className="assistant-send"
              disabled={isSending || !input.trim()}
              aria-label="שליחה"
            >
              <SendRounded />
            </button>
          </form>
        </section>
      )}
    </>
  )
}

export default AssistantChat
