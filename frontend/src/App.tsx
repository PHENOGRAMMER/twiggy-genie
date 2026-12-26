import { useCallback, useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import {
  ArrowUpRight,
  Check,
  CheckCircle2,
  ChefHat,
  ChevronDown,
  Clock,
  CircleAlert,
  Leaf,
  LoaderCircle,
  LogOut,
  MapPin,
  MessageSquare,
  Moon,
  Minus,
  Plus,
  Send,
  ShieldCheck,
  ShoppingBag,
  ShoppingCart,
  Sparkles,
  Sun,
  Trash2,
  Utensils,
  X,
} from 'lucide-react'
import './App.css'

type Diet = 'veg' | 'jain' | 'eggetarian' | 'nonveg'
type AuthMode = 'demo' | 'login' | 'signup'
type Address = {
  id: string
  label: string
  address_line: string
  city: string
  state: string
  postal_code: string
  is_default: boolean
}
type UserProfile = {
  id: string
  email: string | null
  is_evaluation_user: boolean
  is_active: boolean
  profile: { diet: Diet; city: string; budget: number; allergens: string[] }
  addresses: Address[]
}
type CartItem = {
  cart_item_id: string
  dish_id: string
  name: string
  veg_type: string
  jain_friendly: boolean
  spice_level: number | null
  allergens: string[]
  quantity: number
  unit_price_paise: number
  unit_price: string
  line_total_paise: number
  line_total: string
}
type Cart = {
  cart_id: string
  status: string
  version: number
  restaurant: { id: string; name: string; city: string; cuisine: string } | null
  items: CartItem[]
  item_count: number
  subtotal_paise: number
  subtotal: string
  budget_paise: number
  budget: string
  currency: string
}
type CartResponse = { cart: Cart | null; message?: string }
type ToolActivity = {
  tool_name: string
  tool_call_id: string
  status: 'running' | 'completed' | 'failed'
  success?: boolean
}
type ChatMessage = {
  id: string
  role: 'user' | 'assistant'
  content: string
  tools?: ToolActivity[]
  streaming?: boolean
}
type AgentResponse = {
  conversation_id: string
  client_message_id: string
  turn_index: number
  reply: string
  status: string
  pending_confirmation: boolean
}
type ApiErrorPayload = { detail?: string | { message?: string; code?: string } }

type RequestOptions = {
  method?: string
  token?: string | null
  body?: unknown
}

const CITIES = ['Mumbai', 'Pune', 'Bengaluru', 'Delhi', 'Hyderabad', 'Chennai']
const DIETS: { value: Diet; label: string }[] = [
  { value: 'veg', label: 'Vegetarian' },
  { value: 'jain', label: 'Jain' },
  { value: 'eggetarian', label: 'Eggetarian' },
  { value: 'nonveg', label: 'Non-vegetarian' },
]
const ALLERGENS = [
  { value: 'dairy', label: 'Dairy' },
  { value: 'egg', label: 'Egg' },
  { value: 'gluten', label: 'Gluten' },
  { value: 'peanut', label: 'Peanut' },
  { value: 'shellfish', label: 'Shellfish' },
  { value: 'soy', label: 'Soy' },
  { value: 'tree_nut', label: 'Tree nuts' },
]
const TOKEN_KEY = 'twiggy_genie_token'
const CONVERSATION_KEY = 'twiggy_genie_conversation'
const THEME_KEY = 'twiggy_genie_theme'

async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const headers = new Headers()
  if (options.body !== undefined) headers.set('Content-Type', 'application/json')
  if (options.token) headers.set('Authorization', `Bearer ${options.token}`)

  const response = await fetch(path, {
    method: options.method ?? 'GET',
    headers,
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  })

  if (response.status === 204) return undefined as T

  const data = await response.json().catch(() => ({})) as T & ApiErrorPayload
  if (!response.ok) {
    const detail = data && 'detail' in data ? data.detail : undefined
    const message = typeof detail === 'string'
      ? detail
      : detail && typeof detail === 'object' && 'message' in detail
        ? detail.message
        : `Request failed (${response.status})`
    throw new Error(message || `Request failed (${response.status})`)
  }
  return data as T
}

function formatPaise(value: number): string {
  return new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    maximumFractionDigits: value % 100 === 0 ? 0 : 2,
  }).format(value / 100)
}

function toolLabel(name: string): string {
  const labels: Record<string, string> = {
    search_restaurants: 'Searching restaurants',
    get_menu: 'Checking restaurant menu',
    add_to_cart: 'Adding items to your cart',
    view_cart: 'Checking your cart',
    preview_order: 'Preparing checkout preview',
    place_order: 'Processing confirmed order',
    track_order: 'Checking order status',
    cancel_order: 'Processing cancellation',
  }
  return labels[name] ?? name.replaceAll('_', ' ')
}

function parseSseBlock(block: string): { event: string; data: string } | null {
  let event = 'message'
  const dataLines: string[] = []
  for (const line of block.split('\n')) {
    if (line.startsWith('event:')) event = line.slice(6).trim()
    else if (line.startsWith('data:')) dataLines.push(line.slice(5).trimStart())
  }
  if (dataLines.length === 0) return null
  return { event, data: dataLines.join('\n') }
}

function ThemeToggle({ isDarkMode, onToggle }: { isDarkMode: boolean; onToggle: () => void }) {
  const label = isDarkMode ? 'Switch to light mode' : 'Switch to night mode'
  return (
    <button className="theme-toggle" type="button" onClick={onToggle} aria-label={label} title={label}>
      {isDarkMode ? <Sun size={16} /> : <Moon size={16} />}
      <span>{isDarkMode ? 'Day mode' : 'Night mode'}</span>
    </button>
  )
}

function AuthScreen({ onAuthenticated, isDarkMode, onToggleTheme }: {
  onAuthenticated: (token: string) => void
  isDarkMode: boolean
  onToggleTheme: () => void
}) {
  const [mode, setMode] = useState<AuthMode>('demo')
  const [diet, setDiet] = useState<Diet>('veg')
  const [city, setCity] = useState('Mumbai')
  const [budget, setBudget] = useState('1200')
  const [allergens, setAllergens] = useState<string[]>([])
  const [fullName, setFullName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [addressLine, setAddressLine] = useState('')
  const [stateName, setStateName] = useState('Maharashtra')
  const [postalCode, setPostalCode] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const toggleAllergen = (value: string) => {
    setAllergens((current) => current.includes(value)
      ? current.filter((item) => item !== value)
      : [...current, value])
  }

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      const profilePayload = {
        diet,
        allergens,
        city,
        budget: Number(budget),
      }
      let result: { token: string }
      if (mode === 'demo') {
        result = await apiRequest<{ token: string }>('/api/eval/token', {
          method: 'POST',
          body: profilePayload,
        })
      } else if (mode === 'login') {
        result = await apiRequest<{ token: string }>('/api/auth/login', {
          method: 'POST',
          body: { email, password },
        })
      } else {
        if (password.length < 12) throw new Error('Password must contain at least 12 characters.')
        if (addressLine.trim() && (!stateName.trim() || !postalCode.trim())) {
          throw new Error('Complete the state and PIN code to save your delivery address.')
        }
        const address = addressLine.trim()
          ? {
              label: 'Home',
              address_line: addressLine.trim(),
              city,
              state: stateName.trim(),
              postal_code: postalCode.trim(),
            }
          : undefined
        result = await apiRequest<{ token: string }>('/api/auth/signup', {
          method: 'POST',
          body: { ...profilePayload, email, password, ...(address ? { address } : {}) },
        })
      }
      if (mode === 'signup' && fullName.trim()) {
        localStorage.setItem('twiggy_genie_display_name', fullName.trim())
      }
      onAuthenticated(result.token)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to start your session.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className={`auth-page ${isDarkMode ? 'theme-dark' : ''}`}>
      <section className="auth-story">
        <div className="auth-brand"><span className="brand-mark"><Sparkles size={19} /></span><span>twiggy<span className="brand-light">genie</span></span></div>
        <div className="auth-story-copy">
          <span className="eyebrow"><span className="eyebrow-dot" /> FOOD, MADE PERSONAL</span>
          <h1>Your cravings.<br /><em>Understood.</em></h1>
          <p>Meet the food-ordering assistant that listens to your preferences, checks every menu, and keeps you in control.</p>
          <div className="story-points">
            <div><span className="story-icon"><Leaf size={17} /></span><span><strong>Your food rules, respected</strong><small>Diet and allergen-aware discovery</small></span></div>
            <div><span className="story-icon"><ShieldCheck size={17} /></span><span><strong>You stay in control</strong><small>Nothing gets ordered without confirmation</small></span></div>
            <div><span className="story-icon"><ShoppingBag size={17} /></span><span><strong>One simple conversation</strong><small>Discover, decide, and checkout with Genie</small></span></div>
          </div>
        </div>
        <div className="story-foot">A smarter way to order, powered by MCP.</div>
      </section>

      <section className="auth-form-wrap">
        <div className="auth-form-card">
          <div className="auth-theme-row"><ThemeToggle isDarkMode={isDarkMode} onToggle={onToggleTheme} /></div>
          <div className="mobile-brand"><span className="brand-mark"><Sparkles size={18} /></span><strong>twiggy<span>genie</span></strong></div>
          <div className="auth-heading">
            <span className="eyebrow">LET'S GET YOU SET UP</span>
            <h2>{mode === 'login' ? 'Welcome back' : mode === 'signup' ? 'Create your account' : 'Build your food profile'}</h2>
            <p>{mode === 'login' ? 'Sign in to pick up where you left off.' : 'A few details help Genie find food that fits you.'}</p>
          </div>
          <div className="auth-tabs" role="tablist" aria-label="Account options">
            <button type="button" className={mode === 'demo' ? 'active' : ''} onClick={() => setMode('demo')}>Try the demo</button>
            <button type="button" className={mode === 'login' ? 'active' : ''} onClick={() => setMode('login')}>Sign in</button>
            <button type="button" className={mode === 'signup' ? 'active' : ''} onClick={() => setMode('signup')}>Sign up</button>
          </div>
          <form onSubmit={submit} className="auth-form">
            {mode !== 'login' ? (
              <>
                <div className="field-row">
                  <label className="field"><span>Diet preference</span><select value={diet} onChange={(event) => setDiet(event.target.value as Diet)}>{DIETS.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}</select></label>
                  <label className="field"><span>Delivery city</span><select value={city} onChange={(event) => setCity(event.target.value)}>{CITIES.map((name) => <option key={name}>{name}</option>)}</select></label>
                </div>
                <label className="field"><span>Typical order budget * <small>₹</small></span><input type="number" min="1" max="100000" required value={budget} onChange={(event) => setBudget(event.target.value)} /></label>
                <fieldset className="allergen-fieldset">
                  <legend>Food allergies <small>Choose all that apply</small></legend>
                  <div className="allergen-options">{ALLERGENS.map((item) => <label key={item.value} className={`allergen-option ${allergens.includes(item.value) ? 'selected' : ''}`}><input type="checkbox" checked={allergens.includes(item.value)} onChange={() => toggleAllergen(item.value)} /><span className="fake-check">{allergens.includes(item.value) && <Check size={12} />}</span>{item.label}</label>)}</div>
                </fieldset>
                {mode === 'signup' && (
                  <>
                    <label className="field"><span>Full name *</span><input type="text" autoComplete="name" minLength={2} maxLength={80} required value={fullName} onChange={(event) => setFullName(event.target.value)} placeholder="Your full name" /></label>
                    <label className="field"><span>Email address *</span><input type="email" autoComplete="email" required value={email} onChange={(event) => setEmail(event.target.value)} placeholder="you@example.com" /></label>
                    <label className="field"><span>Password * <small>At least 12 characters</small></span><input type="password" autoComplete="new-password" minLength={12} required value={password} onChange={(event) => setPassword(event.target.value)} placeholder="Create a strong password" /></label>
                    <div className="optional-address"><span className="optional-title">Delivery address <small>Optional now, required before checkout</small></span>
                      <label className="field"><span>Address line</span><input value={addressLine} onChange={(event) => setAddressLine(event.target.value)} placeholder="Flat, building, street, area" /></label>
                      <div className="field-row"><label className="field"><span>State</span><input value={stateName} onChange={(event) => setStateName(event.target.value)} /></label><label className="field"><span>PIN code</span><input value={postalCode} onChange={(event) => setPostalCode(event.target.value)} inputMode="numeric" /></label></div>
                    </div>
                  </>
                )}
              </>
            ) : (
              <>
                <label className="field"><span>Email address</span><input type="email" autoComplete="email" required value={email} onChange={(event) => setEmail(event.target.value)} placeholder="you@example.com" /></label>
                <label className="field"><span>Password</span><input type="password" autoComplete="current-password" required value={password} onChange={(event) => setPassword(event.target.value)} placeholder="Your password" /></label>
              </>
            )}
            {error && <div className="form-error"><CircleAlert size={16} />{error}</div>}
            <button className="primary-button auth-submit" type="submit" disabled={busy}>
              {busy ? <LoaderCircle className="spin" size={17} /> : <>{mode === 'login' ? 'Sign in' : mode === 'signup' ? 'Create account' : 'Start with this profile'}<ArrowUpRight size={17} /></>}
            </button>
          </form>
          <p className="auth-legal">By continuing, you agree to use Genie as your ordering assistant. Your order is never placed without your explicit confirmation.</p>
        </div>
      </section>
    </main>
  )
}

function ToolTimeline({ tools }: { tools: ToolActivity[] }) {
  if (!tools.length) return null
  return (
    <div className="tool-timeline">
      <div className="tool-timeline-heading"><span className="tool-pulse" /> GENIE ACTIVITY <span className="tool-count">{tools.length}</span></div>
      {tools.map((tool) => (
        <div className="tool-row" key={tool.tool_call_id}>
          <span className={`tool-state ${tool.status}`}>
            {tool.status === 'running' ? <LoaderCircle size={13} className="spin" /> : tool.status === 'completed' && tool.success !== false ? <CheckCircle2 size={13} /> : <CircleAlert size={13} />}
          </span>
          <span>{toolLabel(tool.tool_name)}</span>
          <small>{tool.status === 'running' ? 'Running' : tool.success === false ? 'Needs attention' : 'Done'}</small>
        </div>
      ))}
    </div>
  )
}

function formatMessageContent(text: string): string {
  return text
    .replace(/^#{1,6}\s+/gm, '')
    .replace(/\*\*(.*?)\*\*/g, '$1')
    .replace(/__(.*?)__/g, '$1')
    .replace(/^\s*[-*]\s+/gm, '• ')
    .replace(/\*([^*]+)\*/g, '$1')
    .replace(/`([^`]+)`/g, '$1')
}

function App() {
  const [token, setToken] = useState<string | null>(() => sessionStorage.getItem(TOKEN_KEY))
  const [isDarkMode, setIsDarkMode] = useState(() => localStorage.getItem(THEME_KEY) === 'dark')
  const [profile, setProfile] = useState<UserProfile | null>(null)
  const [cartData, setCartData] = useState<CartResponse | null>(null)
  const [sessionLoading, setSessionLoading] = useState(Boolean(sessionStorage.getItem(TOKEN_KEY)))
  const [sessionError, setSessionError] = useState('')
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [conversationId, setConversationId] = useState<string | null>(() => sessionStorage.getItem(CONVERSATION_KEY))
  const [draft, setDraft] = useState('')
  const [isSending, setIsSending] = useState(false)
  const [pendingConfirmation, setPendingConfirmation] = useState(false)
  const [confirmationStatus, setConfirmationStatus] = useState('')
  const [cartBusy, setCartBusy] = useState(false)
  const [addressLine, setAddressLine] = useState('')
  const [addressState, setAddressState] = useState('Maharashtra')
  const [postalCode, setPostalCode] = useState('')
  const [orders, setOrders] = useState<Array<{ id: string; restaurant_id: string; status: string; total_rupees: number; created_at: string | null }>>([])
  const [showOrders, setShowOrders] = useState(false)
  const [ordersBusy, setOrdersBusy] = useState(false)
  const [addressBusy, setAddressBusy] = useState(false)
  const [addressError, setAddressError] = useState('')
  const [toast, setToast] = useState('')
  const messageEndRef = useRef<HTMLDivElement | null>(null)
  const textareaRef = useRef<HTMLTextAreaElement | null>(null)

  const toggleTheme = () => {
    setIsDarkMode((current) => {
      const next = !current
      localStorage.setItem(THEME_KEY, next ? 'dark' : 'light')
      return next
    })
  }

  const refreshCart = useCallback(async () => {
    if (!token) return
    try {
      const data = await apiRequest<CartResponse>('/api/cart', { token })
      setCartData(data)
    } catch (err) {
      setSessionError(err instanceof Error ? err.message : 'Could not refresh cart.')
    }
  }, [token])

  useEffect(() => {
    if (!token) return
    let active = true
    apiRequest<UserProfile>('/api/me', { token })
      .then((data) => {
        if (active) setProfile(data)
      })
      .catch((err: unknown) => {
        if (!active) return
        sessionStorage.removeItem(TOKEN_KEY)
        sessionStorage.removeItem(CONVERSATION_KEY)
        setToken(null)
        setProfile(null)
        setCartData(null)
        setSessionError(err instanceof Error ? err.message : 'Your session has expired. Please sign in again.')
      })
      .finally(() => {
        if (active) setSessionLoading(false)
      })
    return () => { active = false }
  }, [token])

  useEffect(() => {
    if (!token) return

    let active = true

    apiRequest<CartResponse>('/api/cart', { token })
      .then((data) => {
        if (active) setCartData(data)
      })
      .catch((err: unknown) => {
        if (active) {
          setSessionError(
            err instanceof Error ? err.message : 'Could not refresh cart.'
          )
        }
      })

    return () => {
      active = false
    }
  }, [token])

  useEffect(() => {
    messageEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [messages])

  useEffect(() => {
    if (!toast) return
    const timeout = window.setTimeout(() => setToast(''), 3000)
    return () => window.clearTimeout(timeout)
  }, [toast])

  const authenticate = (nextToken: string) => {
    sessionStorage.setItem(TOKEN_KEY, nextToken)
    sessionStorage.removeItem(CONVERSATION_KEY)
    setConversationId(null)
    setMessages([])
    setPendingConfirmation(false)
    setToken(nextToken)
  }

  const logout = () => {
    const activeToken = token
    setSessionError('')
    if (activeToken) {
      void apiRequest<void>('/api/auth/logout', {
        method: 'POST',
        token: activeToken,
      }).catch((err: unknown) => {
        setSessionError(err instanceof Error
          ? `Signed out locally, but server sign-out failed: ${err.message}`
          : 'Signed out locally, but server sign-out failed.')
      })
    }
    sessionStorage.removeItem(TOKEN_KEY)
    sessionStorage.removeItem(CONVERSATION_KEY)
    setToken(null)
    setProfile(null)
    setCartData(null)
    setMessages([])
    setConversationId(null)
    setPendingConfirmation(false)
  }

  const updateTool = (messageId: string, event: Record<string, unknown>, status: ToolActivity['status']) => {
    const name = String(event.tool_name ?? 'unknown')
    const callId = String(event.tool_call_id ?? `${name}-${Date.now()}`)
    setMessages((current) => current.map((message) => {
      if (message.id !== messageId) return message
      const tools = [...(message.tools ?? [])]
      const existing = tools.findIndex((tool) => tool.tool_call_id === callId)
      const next: ToolActivity = {
        tool_name: name,
        tool_call_id: callId,
        status,
        success: typeof event.success === 'boolean' ? event.success : undefined,
      }
      if (existing >= 0) tools[existing] = next
      else tools.push(next)
      return { ...message, tools }
    }))
  }

  const sendMessage = async (override?: string) => {
    const messageText = (override ?? draft).trim()
    if (!messageText || !token || isSending) return
    const clientMessageId = crypto.randomUUID()
    const userMessageId = `user-${clientMessageId}`
    const assistantMessageId = `assistant-${clientMessageId}`
    setDraft('')
    setIsSending(true)
    setMessages((current) => [
      ...current,
      { id: userMessageId, role: 'user', content: messageText },
      { id: assistantMessageId, role: 'assistant', content: '', tools: [], streaming: true },
    ])
    setSessionError('')

    try {
      const response = await fetch('/api/agent/chat/stream', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
          Accept: 'text/event-stream',
        },
        body: JSON.stringify({
          conversation_id: conversationId,
          client_message_id: clientMessageId,
          message: messageText,
        }),
      })
      if (!response.ok) {
        const problem = await response.json().catch(() => ({})) as ApiErrorPayload
        const detail = problem.detail
        throw new Error(typeof detail === 'string' ? detail : `Chat request failed (${response.status}).`)
      }
      if (!response.body) throw new Error('The server did not provide a response stream.')

      const reader = response.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''
      let receivedFinal = false
      const handleBlock = (block: string) => {
        const parsed = parseSseBlock(block)
        if (!parsed) return
        let data: Record<string, unknown>
        try { data = JSON.parse(parsed.data) as Record<string, unknown> } catch { return }
        if (parsed.event === 'tool_started') {
          updateTool(assistantMessageId, data, 'running')
        } else if (parsed.event === 'tool_completed') {
          updateTool(assistantMessageId, data, data.success === false ? 'failed' : 'completed')
          const toolName = String(data.tool_name ?? '')
          if (['add_to_cart', 'view_cart', 'place_order', 'cancel_order'].includes(toolName)) void refreshCart()
        } else if (parsed.event === 'assistant_final') {
          receivedFinal = true
          const result = data as unknown as AgentResponse
          if (result.conversation_id) {
            sessionStorage.setItem(CONVERSATION_KEY, result.conversation_id)
            setConversationId(result.conversation_id)
          }
          setPendingConfirmation(Boolean(result.pending_confirmation))
          setConfirmationStatus(result.status ?? '')
          setMessages((current) => current.map((message) => message.id === assistantMessageId
            ? { ...message, content: result.reply ?? '', streaming: false }
            : message))
          if (result.status === 'order_placed') setToast('Your order has been placed successfully.')
          if (result.status === 'confirmation_declined') setToast('Checkout declined. No order was placed.')
        } else if (parsed.event === 'stream_error') {
          throw new Error(String(data.detail ?? 'The assistant stream failed.'))
        }
      }

      while (true) {
        const { value, done } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n')
        let boundary = buffer.indexOf('\n\n')
        while (boundary >= 0) {
          const block = buffer.slice(0, boundary)
          buffer = buffer.slice(boundary + 2)
          handleBlock(block)
          boundary = buffer.indexOf('\n\n')
        }
      }
      buffer += decoder.decode().replace(/\r\n/g, '\n')
      if (buffer.trim()) handleBlock(buffer)
      if (!receivedFinal) throw new Error('The stream ended before Genie returned a final response.')
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Something went wrong while chatting.'
      setMessages((current) => current.map((item) => item.id === assistantMessageId
        ? { ...item, content: message, streaming: false }
        : item))
      setSessionError(message)
    } finally {
      setIsSending(false)
      await refreshCart()
    }
  }

  const handleComposerKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault()
      void sendMessage()
    }
  }

  const changeQuantity = async (dishId: string, quantity: number) => {
    if (!token || quantity < 1) return
    setCartBusy(true)
    try {
      await apiRequest(`/api/cart/items/${encodeURIComponent(dishId)}`, {
        method: 'PATCH', token, body: { quantity },
      })
      await refreshCart()
    } catch (err) {
      setToast(err instanceof Error ? err.message : 'Could not update quantity.')
    } finally {
      setCartBusy(false)
    }
  }

  const removeItem = async (dishId: string) => {
    if (!token) return
    setCartBusy(true)
    try {
      await apiRequest(`/api/cart/items/${encodeURIComponent(dishId)}`, { method: 'DELETE', token })
      await refreshCart()
    } catch (err) {
      setToast(err instanceof Error ? err.message : 'Could not remove item.')
    } finally {
      setCartBusy(false)
    }
  }

  const clearCart = async () => {
    if (!token || !window.confirm('Clear all items from your cart?')) return
    setCartBusy(true)
    try {
      await apiRequest('/api/cart', { method: 'DELETE', token })
      await refreshCart()
      setToast('Your cart is now empty.')
    } catch (err) {
      setToast(err instanceof Error ? err.message : 'Could not clear cart.')
    } finally {
      setCartBusy(false)
    }
  }

  const setDefaultAddress = async (addressId: string) => {
    if (!token) return
    setAddressBusy(true)
    setAddressError('')
    try {
      await apiRequest(`/api/me/addresses/${addressId}/default`, { method: 'PATCH', token })
      const updated = await apiRequest<UserProfile>('/api/me', { token })
      setProfile(updated)
      setToast('Default delivery address updated.')
    } catch (err) {
      setAddressError(err instanceof Error ? err.message : 'Could not update default address.')
    } finally {
      setAddressBusy(false)
    }
  }

  const addAddress = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!token || !profile) return
    setAddressBusy(true)
    setAddressError('')
    try {
      await apiRequest('/api/me/addresses', {
        method: 'POST', token,
        body: {
          label: 'Home',
          address_line: addressLine,
          city: profile.profile.city,
          state: addressState,
          postal_code: postalCode,
        },
      })
      const updated = await apiRequest<UserProfile>('/api/me', { token })
      setProfile(updated)
      setAddressLine('')
      setPostalCode('')
      setToast('Delivery address saved.')
    } catch (err) {
      setAddressError(err instanceof Error ? err.message : 'Could not save address.')
    } finally {
      setAddressBusy(false)
    }
  }

  if (!token || !profile) {
    if (sessionLoading) {
      return <main className="loading-page"><span className="brand-mark"><Sparkles size={20} /></span><LoaderCircle className="spin" size={22} /><p>Preparing your Genie workspace…</p></main>
    }
    return <><AuthScreen onAuthenticated={authenticate} isDarkMode={isDarkMode} onToggleTheme={toggleTheme} />{sessionError && <div className="auth-session-error">{sessionError}</div>}</>
  }

  const cart = cartData?.cart ?? null
  const isHighValuePending = confirmationStatus === 'awaiting_additional_confirmation'
  const savedDisplayName = typeof window !== 'undefined' ? localStorage.getItem('twiggy_genie_display_name')?.trim() : ''
  const greetingName = savedDisplayName || profile.email?.split('@')[0] || 'Food lover'
  const subtotal = cart?.subtotal_paise ?? 0
  const budget = cart?.budget_paise ?? profile.profile.budget * 100
  const budgetPercent = budget > 0 ? Math.min(100, (subtotal / budget) * 100) : 0

  return (
    <main className={`app-shell ${isDarkMode ? 'theme-dark' : ''}`}>
      <aside className="left-sidebar">
        <div className="app-brand"><span className="brand-mark"><Sparkles size={18} /></span><span>twiggy<span>genie</span></span></div>
        <button className="new-chat-button" onClick={() => { setConversationId(null); sessionStorage.removeItem(CONVERSATION_KEY); setMessages([]); setPendingConfirmation(false); setConfirmationStatus('') }}><span>＋</span> New conversation</button>
        <div className="sidebar-section-label">WORKSPACE</div>
        <button className={`sidebar-link ${!showOrders ? 'active' : ''}`} onClick={() => setShowOrders(false)}><MessageSquare size={17} /><span>Genie chat</span>{!showOrders && <span className="nav-indicator" />}</button>
        <button className="sidebar-link" onClick={() => void refreshCart()}><ShoppingCart size={17} /><span>Your cart</span>{cart?.item_count ? <b>{cart.item_count}</b> : null}</button>
        <button
          className={`sidebar-link ${showOrders ? 'active' : ''}`}
          onClick={async () => {
            setShowOrders(true)
            if (token) {
              setOrdersBusy(true)
              try {
                const data = await apiRequest<{ orders: typeof orders }>('/api/orders', { token })
                setOrders(data.orders)
              } finally {
                setOrdersBusy(false)
              }
            }
          }}
        >
          <Clock size={17} /><span>Order history</span>{orders.length > 0 ? <b>{orders.length}</b> : null}
          {showOrders && <span className="nav-indicator" />}
        </button>
        <div className="sidebar-section-label preferences-label">YOUR PREFERENCES</div>
        <div className="preference-card">
          <div className="preference-icon"><Leaf size={16} /></div>
          <div><strong>{DIETS.find((item) => item.value === profile.profile.diet)?.label ?? profile.profile.diet}</strong><small>Diet preference</small></div>
        </div>
        <div className="preference-card">
          <div className="preference-icon"><MapPin size={16} /></div>
          <div><strong>{profile.profile.city}</strong><small>Delivery city</small></div>
        </div>
        <div className="preference-card">
          <div className="preference-icon"><ShieldCheck size={16} /></div>
          <div><strong>{profile.profile.allergens.length ? `${profile.profile.allergens.length} restrictions` : 'No allergens listed'}</strong><small>Allergen profile</small></div>
        </div>
        <div className="sidebar-spacer" />
        <div className="sidebar-footer">
          <div className="avatar">{greetingName.slice(0, 1).toUpperCase()}</div>
          <div className="user-meta"><strong>{greetingName}</strong><small>{profile.is_evaluation_user ? 'Demo profile' : 'Personal account'}</small></div>
          <button className="icon-button logout-button" title="Sign out" onClick={logout}><LogOut size={17} /></button>
        </div>
      </aside>

      <section className="chat-workspace">
        <header className="topbar">
          <div><div className="topbar-title">Genie assistant <span className="online-dot" /></div><div className="topbar-subtitle">Your personal food concierge</div></div>
          <div className="topbar-right"><ThemeToggle isDarkMode={isDarkMode} onToggle={toggleTheme} /><span className="secure-pill"><ShieldCheck size={14} /> Secure ordering</span><button className="mobile-cart-button" onClick={() => void refreshCart()}><ShoppingCart size={17} />{cart?.item_count ? <b>{cart.item_count}</b> : null}</button></div>
        </header>

        <div className={`conversation-area ${!showOrders && messages.length === 0 ? 'empty-conversation' : ''}`}>
          {showOrders ? (
            <div style={{ maxWidth: '720px', width: '100%', margin: '0 auto', padding: '24px 16px', display: 'grid', gap: '16px', color: 'var(--text)' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <div>
                  <h2 style={{ margin: 0, fontSize: '20px' }}>Order history</h2>
                  <p style={{ margin: '4px 0 0', fontSize: '13px', color: 'var(--muted)' }}>Your recent orders and their current status</p>
                </div>
                <button className="secondary-button" onClick={() => setShowOrders(false)}>Back to chat</button>
              </div>
              {ordersBusy ? (
                <p style={{ color: 'var(--muted)' }}>Loading orders…</p>
              ) : orders.length === 0 ? (
                <p style={{ color: 'var(--muted)' }}>No orders placed yet.</p>
              ) : (
                <div style={{ display: 'grid', gap: '12px' }}>
                  {orders.map((o) => (
                    <div key={o.id} style={{ padding: '16px', borderRadius: '12px', border: '1px solid var(--border)', background: 'var(--surface)', display: 'grid', gap: '8px' }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                        <strong style={{ fontSize: '16px' }}>₹{o.total_rupees.toFixed(2)}</strong>
                        <span style={{ fontSize: '12px', fontWeight: 600, padding: '4px 10px', borderRadius: '999px', background: 'var(--accent-soft)', color: 'var(--accent)' }}>{o.status}</span>
                      </div>
                      <div style={{ fontSize: '13px', color: 'var(--muted)', display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: '8px' }}>
                        <span>Order ID: {o.id}</span>
                        {o.created_at && <span>{new Date(o.created_at).toLocaleString()}</span>}
                      </div>
                      <div>
                        <button
                          className="secondary-button"
                          onClick={() => {
                            setShowOrders(false)
                            void sendMessage(`Track my order ${o.id}`)
                          }}
                        >
                          Track in Genie
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          ) : messages.length === 0 ? (
            <div className="welcome-state">
              <div className="welcome-orbit"><span className="orbit-ring ring-one" /><span className="orbit-ring ring-two" /><span className="welcome-spark"><Sparkles size={27} /></span><span className="orbit-dot dot-one" /><span className="orbit-dot dot-two" /></div>
              <span className="eyebrow welcome-eyebrow">YOUR FOOD, YOUR WAY</span>
              <h1>Hey {greetingName === 'Food lover' ? 'there' : greetingName},<br /><em>what sounds good?</em></h1>
              <p>Tell me what you're craving. I'll find options that fit your taste, budget, and food preferences.</p>
              <div className="suggestion-grid">
                <button onClick={() => void sendMessage(`Find a delicious ${profile.profile.diet === 'veg' || profile.profile.diet === 'jain' ? 'vegetarian' : ''} meal in ${profile.profile.city} under ₹300.`)}><span className="suggestion-icon warm"><Utensils size={17} /></span><span><strong>Find something tasty</strong><small>Explore nearby meals</small></span><ArrowUpRight size={15} /></button>
                <button onClick={() => void sendMessage('Show me a few popular dishes that match my food preferences.')}><span className="suggestion-icon green"><Leaf size={17} /></span><span><strong>Match my preferences</strong><small>Diet and allergen aware</small></span><ArrowUpRight size={15} /></button>
                <button onClick={() => void sendMessage('Suggest a dessert under ₹150.')}><span className="suggestion-icon lilac"><Sparkles size={17} /></span><span><strong>Something sweet</strong><small>Find a little treat</small></span><ArrowUpRight size={15} /></button>
                <button onClick={() => void sendMessage('Please review my cart and prepare an order preview. Do not place the order yet.')}><span className="suggestion-icon blue"><ShoppingBag size={17} /></span><span><strong>Review my cart</strong><small>Get ready for checkout</small></span><ArrowUpRight size={15} /></button>
              </div>
            </div>
          ) : (
            <div className="message-list">
              {messages.map((message) => (
                <article className={`message-row ${message.role}`} key={message.id}>
                  {message.role === 'assistant' && <div className="message-avatar"><Sparkles size={15} /></div>}
                  <div className="message-content-wrap">
                    <div className="message-author">{message.role === 'assistant' ? 'Twiggy Genie' : 'You'} <span>{message.role === 'assistant' ? 'AI FOOD ASSISTANT' : 'YOU'}</span></div>
                    {message.content && <div className={`message-bubble ${message.role}`}>{message.role === 'assistant' ? formatMessageContent(message.content) : message.content}</div>}
                    {message.role === 'assistant' && <ToolTimeline tools={message.tools ?? []} />}
                    {message.streaming && <div className="thinking-line"><span /><span /><span /> <small>Genie is working through your request</small></div>}
                  </div>
                  {message.role === 'user' && <div className="user-message-avatar">{greetingName.slice(0, 1).toUpperCase()}</div>}
                </article>
              ))}
              <div ref={messageEndRef} />
            </div>
          )}
        </div>

        {pendingConfirmation && (
          <div className="confirmation-bar">
            <div className="confirmation-icon"><ShieldCheck size={19} /></div>
            <div className="confirmation-copy"><strong>{isHighValuePending ? 'One more confirmation needed' : 'Ready when you are'}</strong><span>{isHighValuePending ? 'This order is above ₹2,000. A separate confirmation is required.' : 'Review the order preview in chat before confirming.'}</span></div>
            <button className="confirm-button" disabled={isSending} onClick={() => void sendMessage('YES')}>{isHighValuePending ? 'Confirm again' : 'Confirm order'} <Check size={15} /></button>
            <button className="decline-button" disabled={isSending} onClick={() => void sendMessage('NO')}>Decline</button>
          </div>
        )}

        <div className="composer-wrap">
          {sessionError && <div className="inline-error"><CircleAlert size={14} />{sessionError}</div>}
          <div className="composer-box">
            <textarea
              ref={textareaRef}
              rows={1}
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              onKeyDown={handleComposerKeyDown}
              placeholder="Tell Genie what you're craving…"
              disabled={isSending}
              aria-label="Message Twiggy Genie"
            />
            <div className="composer-bottom"><span><Sparkles size={13} /> Genie respects your dietary and allergen settings</span><button className="send-button" onClick={() => void sendMessage()} disabled={!draft.trim() || isSending} aria-label="Send message">{isSending ? <LoaderCircle className="spin" size={17} /> : <Send size={17} />}</button></div>
          </div>
          <p className="composer-disclaimer">Genie can make mistakes. Always review your cart and order preview before confirming.</p>
        </div>
      </section>

      <aside className="cart-sidebar">
        <div className="cart-header"><div><span className="eyebrow">YOUR ORDER</span><h2>Cart <span>{cart?.item_count ?? 0}</span></h2></div><button className="icon-button refresh-button" onClick={() => void refreshCart()} title="Refresh cart"><ChevronDown size={17} /></button></div>
        {cart?.restaurant && <div className="restaurant-chip"><span className="restaurant-chip-icon"><ChefHat size={16} /></span><span><strong>{cart.restaurant.name}</strong><small>{cart.restaurant.cuisine} · {cart.restaurant.city}</small></span><span className="open-indicator">●</span></div>}
        <div className="cart-items-area">
          {!cart || cart.items.length === 0 ? (
            <div className="empty-cart"><div className="empty-cart-icon"><ShoppingBag size={23} /></div><strong>Your cart is waiting</strong><p>Ask Genie to find something delicious. Items you add will show up here.</p><button onClick={() => { textareaRef.current?.focus(); setDraft('Find a meal that matches my preferences.') }}>Explore food <ArrowUpRight size={15} /></button></div>
          ) : (
            <div className="cart-items-list">
              {cart.items.map((item) => (
                <div className="cart-item" key={item.dish_id}>
                  <div className="dish-mark"><Utensils size={15} /></div>
                  <div className="dish-info"><strong>{item.name}</strong><small>{formatPaise(item.unit_price_paise)} each</small>{item.allergens.length > 0 && <span className="dish-allergens">Contains {item.allergens.map((value) => value.replace('_', ' ')).join(', ')}</span>}</div>
                  <div className="dish-actions"><strong>{formatPaise(item.line_total_paise)}</strong><div className="quantity-control"><button title="Decrease quantity" disabled={cartBusy || item.quantity <= 1} onClick={() => void changeQuantity(item.dish_id, item.quantity - 1)}><Minus size={12} /></button><span>{item.quantity}</span><button title="Increase quantity" disabled={cartBusy || item.quantity >= 99} onClick={() => void changeQuantity(item.dish_id, item.quantity + 1)}><Plus size={12} /></button></div></div>
                  <button className="remove-item" title="Remove item" disabled={cartBusy} onClick={() => void removeItem(item.dish_id)}><X size={13} /></button>
                </div>
              ))}
              <button className="clear-cart-button" onClick={() => void clearCart()} disabled={cartBusy}><Trash2 size={13} /> Clear cart</button>
            </div>
          )}
        </div>

        {cart && cart.items.length > 0 && (
          <div className="cart-summary">
            <div className="budget-summary"><div><span>Budget usage</span><strong>{Math.round(budgetPercent)}%</strong></div><div className="budget-track"><span style={{ width: `${budgetPercent}%` }} /></div><small>{formatPaise(subtotal)} of {formatPaise(budget)} budget</small></div>
            <div className="subtotal-line"><span>Subtotal</span><strong>{formatPaise(subtotal)}</strong></div>
            <p className="cart-total-note">Delivery fees and final total are calculated in the checkout preview.</p>
            <button className="checkout-button" disabled={isSending || pendingConfirmation} onClick={() => void sendMessage('Please review my cart and prepare an order preview. Do not place the order yet.')}><ShieldCheck size={17} /> Review checkout with Genie <ArrowUpRight size={16} /></button>
            <p className="checkout-safety"><ShieldCheck size={13} /> No order is placed without your confirmation.</p>
          </div>
        )}

        <details className="address-card">
          <summary>
            <MapPin size={15} />
            <span>
              <strong>{profile.addresses.length === 0 ? 'Add delivery address' : 'Delivery addresses'}</strong>
              <small>{profile.addresses.length === 0 ? 'Needed before an order can be delivered' : `${profile.addresses.length} saved`}</small>
            </span>
            <ChevronDown size={15} />
          </summary>
          {profile.addresses.length > 0 && (
            <div className="saved-addresses" style={{ display: 'grid', gap: '8px', marginBottom: '12px' }}>
              {profile.addresses.map((addr) => (
                <div key={addr.id} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '8px', fontSize: '12px', padding: '8px', borderRadius: '8px', border: '1px solid var(--border)' }}>
                  <span>{addr.address_line}, {addr.city} {addr.postal_code}</span>
                  {addr.is_default ? (
                    <span style={{ fontWeight: 600, color: 'var(--accent)' }}>Default</span>
                  ) : (
                    <button type="button" className="secondary-button" disabled={addressBusy} onClick={() => setDefaultAddress(addr.id)} style={{ padding: '4px 8px', fontSize: '11px' }}>Set default</button>
                  )}
                </div>
              ))}
            </div>
          )}
          <form onSubmit={addAddress} className="address-form">
            <label>Address line<input required minLength={5} maxLength={1000} value={addressLine} onChange={(event) => setAddressLine(event.target.value)} placeholder="Flat, building, street, area" /></label>
            <div className="field-row"><label>State<input required minLength={2} maxLength={64} value={addressState} onChange={(event) => setAddressState(event.target.value)} /></label><label>PIN code<input required minLength={4} maxLength={12} value={postalCode} onChange={(event) => setPostalCode(event.target.value)} /></label></div>
            {addressError && <div className="form-error compact"><CircleAlert size={14} />{addressError}</div>}
            <button className="secondary-button" type="submit" disabled={addressBusy}>{addressBusy ? <LoaderCircle size={14} className="spin" /> : <Check size={14} />} Save address</button>
          </form>
        </details>
        <div className="cart-footer-note"><ShieldCheck size={15} /><span>Your preferences and order safeguards are enforced by the backend.</span></div>
      </aside>
      {toast && <div className="toast"><CheckCircle2 size={16} />{toast}<button onClick={() => setToast('')}><X size={14} /></button></div>}
    </main>
  )
}

export default App
