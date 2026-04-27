import { FormEvent, KeyboardEvent, useEffect, useMemo, useRef, useState } from 'react'
import {
    dispatchPreparedWorkflow,
    fetchCompanies,
    fetchOperatorStatus,
    sendOperatorMessage,
} from '../../api/operator'
import type { CompanyInstanceSummary, OperatorChatResponse, OperatorStatus, OperatorWorkflow } from '../../api/operator'
import type { OpentowerOverview } from '../../hooks/useOpentowerSnapshot'

interface CompanyOperatorPanelProps {
    snapshot: OpentowerOverview | null
    language: 'zh' | 'en'
    onClose: () => void
    onOpenRun: (runId: string) => void
}

interface ChatMessage {
    id: string
    role: 'user' | 'operator' | 'system'
    text: string
    runId?: string | null
    timestamp: number
}

interface PendingDispatch {
    id: string
    sourceMessage: string
    dispatchRequest: Record<string, unknown>
    workflow: OperatorWorkflow | null
    summary: string
}

const OPERATOR_CHAT_STORAGE_PREFIX = 'opentower.operator.chat.'

function defaultCompany(snapshot: OpentowerOverview | null): CompanyInstanceSummary {
    return {
        company_id: snapshot?.company_id || 'repo-global',
        company_name: snapshot?.company.name || 'OpenTower',
        company_root: snapshot?.company_root || null,
        mode: snapshot?.mode || 'repo-global',
        lifecycle_state: 'active',
        selected_family: snapshot?.company.family || null,
    }
}

function compactRunId(runId: string | null | undefined) {
    if (!runId) {
        return 'NO RUN'
    }
    return runId.replace(/^run-/, '').slice(-14).toUpperCase()
}

function formatBudget(status: OperatorStatus | null) {
    if (!status) {
        return 'SYNC'
    }
    const tokens = status.budget.resources.find((row) => row.resource_type === 'tokens')
    if (!tokens || !tokens.limit) {
        return `${status.budget.blocking_count} BLOCK`
    }
    return `${Math.round((tokens.current_usage / tokens.limit) * 100)}% TOK`
}

function companyKey(company: CompanyInstanceSummary) {
    return company.company_root || company.company_id || 'repo-global'
}

function isCompanyInstance(company: CompanyInstanceSummary) {
    return Boolean(company.company_root) && company.mode !== 'repo-global' && company.company_id !== 'repo-global'
}

function selectableCompanies(companies: CompanyInstanceSummary[], fallbackCompany: CompanyInstanceSummary) {
    const rows = [fallbackCompany, ...companies]
        .filter(isCompanyInstance)
        .filter((row, index, all) => all.findIndex((item) => companyKey(item) === companyKey(row)) === index)
    return rows.length ? rows : [fallbackCompany]
}

function storageKey(company: CompanyInstanceSummary) {
    return `${OPERATOR_CHAT_STORAGE_PREFIX}${companyKey(company)}`
}

function loadStoredMessages(company: CompanyInstanceSummary): ChatMessage[] {
    try {
        const raw = window.localStorage.getItem(storageKey(company))
        if (!raw) {
            return []
        }
        const parsed = JSON.parse(raw)
        if (!Array.isArray(parsed)) {
            return []
        }
        return parsed
            .filter((row) => row && typeof row === 'object' && typeof row.text === 'string')
            .slice(-40)
            .map((row) => ({
                id: String(row.id || `stored-${Date.now()}`),
                role: row.role === 'user' || row.role === 'operator' || row.role === 'system' ? row.role : 'system',
                text: String(row.text),
                runId: row.runId ? String(row.runId) : null,
                timestamp: Number(row.timestamp || Date.now()),
            }))
    } catch {
        return []
    }
}

function storeMessages(company: CompanyInstanceSummary, messages: ChatMessage[]) {
    try {
        window.localStorage.setItem(storageKey(company), JSON.stringify(messages.slice(-40)))
    } catch {
        // localStorage can be unavailable in restricted browser contexts.
    }
}

export default function CompanyOperatorPanel({
    snapshot,
    language,
    onClose,
    onOpenRun,
}: CompanyOperatorPanelProps) {
    const fallbackCompany = useMemo(() => defaultCompany(snapshot), [snapshot])
    const [companies, setCompanies] = useState<CompanyInstanceSummary[]>([])
    const [selectedCompany, setSelectedCompany] = useState<CompanyInstanceSummary>(fallbackCompany)
    const [status, setStatus] = useState<OperatorStatus | null>(null)
    const [messages, setMessages] = useState<ChatMessage[]>([])
    const [draft, setDraft] = useState('')
    const [pendingDispatch, setPendingDispatch] = useState<PendingDispatch | null>(null)
    const [contextOpen, setContextOpen] = useState(false)
    const [companiesLoaded, setCompaniesLoaded] = useState(false)
    const [loading, setLoading] = useState(false)
    const [error, setError] = useState<string | null>(null)
    const scrollRef = useRef<HTMLDivElement>(null)
    const textareaRef = useRef<HTMLTextAreaElement>(null)
    const skipNextStoreRef = useRef(false)

    useEffect(() => {
        setSelectedCompany((current) => {
            if (isCompanyInstance(current)) {
                return current
            }
            return isCompanyInstance(fallbackCompany) ? fallbackCompany : current
        })
    }, [fallbackCompany])

    useEffect(() => {
        skipNextStoreRef.current = true
        setMessages(loadStoredMessages(selectedCompany))
        setContextOpen(false)
        setPendingDispatch(null)
    }, [selectedCompany.company_id, selectedCompany.company_root])

    useEffect(() => {
        if (skipNextStoreRef.current) {
            skipNextStoreRef.current = false
            return
        }
        storeMessages(selectedCompany, messages)
    }, [messages, selectedCompany])

    useEffect(() => {
        let cancelled = false
        async function loadCompanies() {
            setCompaniesLoaded(false)
            try {
                const rows = await fetchCompanies({ instancesOnly: true })
                if (!cancelled) {
                    setCompanies(rows.length ? rows : [fallbackCompany])
                    setSelectedCompany((current) => {
                        if (isCompanyInstance(current)) {
                            return current
                        }
                        const fallbackMatch = rows.find((row) => companyKey(row) === companyKey(fallbackCompany))
                        return fallbackMatch ?? rows[0] ?? fallbackCompany
                    })
                }
            } catch (err) {
                if (!cancelled) {
                    setError(err instanceof Error ? err.message : 'companies load failed')
                    setCompanies([fallbackCompany])
                }
            } finally {
                if (!cancelled) {
                    setCompaniesLoaded(true)
                }
            }
        }
        void loadCompanies()
        return () => {
            cancelled = true
        }
    }, [fallbackCompany])

    useEffect(() => {
        if (!companiesLoaded && !isCompanyInstance(selectedCompany)) {
            return
        }
        let cancelled = false
        async function loadStatus() {
            setLoading(true)
            setError(null)
            try {
                const payload = await fetchOperatorStatus(selectedCompany.company_root, selectedCompany.company_id)
                if (!cancelled) {
                    setStatus(payload)
                }
            } catch (err) {
                if (!cancelled) {
                    setError(err instanceof Error ? err.message : 'operator status failed')
                }
            } finally {
                if (!cancelled) {
                    setLoading(false)
                }
            }
        }
        void loadStatus()
        return () => {
            cancelled = true
        }
    }, [companiesLoaded, selectedCompany.company_id, selectedCompany.company_root])

    useEffect(() => {
        scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: 'smooth' })
    }, [messages])

    useEffect(() => {
        if (!pendingDispatch) {
            return
        }
        function handleConfirmKey(event: globalThis.KeyboardEvent) {
            if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey) {
                return
            }
            if (event.key === '1') {
                event.preventDefault()
                void allowPendingDispatch()
            }
            if (event.key === '2') {
                event.preventDefault()
                rejectPendingDispatch()
            }
            if (event.key === '3') {
                event.preventDefault()
                changePendingDispatch()
            }
        }
        window.addEventListener('keydown', handleConfirmKey)
        return () => window.removeEventListener('keydown', handleConfirmKey)
    }, [pendingDispatch, loading])

    const operatorName = language === 'zh' ? '公司总管' : 'Company Operator'
    const placeholder = language === 'zh'
        ? '下任务、问进度、查 agent 状态…'
        : 'Ask for progress, assign work, inspect agents…'
    const latestRun = status?.recent_runs[0]
    const companyOptions = selectableCompanies(companies, fallbackCompany)

    async function submit(event?: FormEvent) {
        event?.preventDefault()
        await sendCurrentDraft()
    }

    async function sendCurrentDraft() {
        const message = draft.trim()
        if (!message || loading) {
            return
        }
        setDraft('')
        setMessages((current) => [
            ...current,
            {
                id: `user-${Date.now()}`,
                role: 'user',
                text: message,
                timestamp: Date.now(),
            },
        ])
        setLoading(true)
        setError(null)
        try {
            const response = await sendOperatorMessage({
                message,
                companyRoot: selectedCompany.company_root,
                companyId: selectedCompany.company_id,
            })
            const runId = response.dispatch_response?.run_id ?? null
            const nextPending = extractPendingDispatch(response, message)
            setStatus(response.status)
            setPendingDispatch(nextPending)
            setMessages((current) => [
                ...current,
                {
                    id: `operator-${Date.now()}`,
                    role: 'operator',
                    text: buildOperatorMessage(response, language),
                    runId,
                    timestamp: Date.now(),
                },
            ])
        } catch (err) {
            const text = err instanceof Error ? err.message : 'operator chat failed'
            setError(text)
            setMessages((current) => [
                ...current,
                {
                    id: `system-${Date.now()}`,
                    role: 'system',
                    text,
                    timestamp: Date.now(),
                },
            ])
        } finally {
            setLoading(false)
        }
    }

    async function allowPendingDispatch() {
        if (!pendingDispatch || loading) {
            return
        }
        setLoading(true)
        setError(null)
        try {
            const response = await dispatchPreparedWorkflow(pendingDispatch.dispatchRequest)
            const runId = typeof response.run_id === 'string' ? response.run_id : null
            setPendingDispatch(null)
            setMessages((current) => [
                ...current,
                {
                    id: `system-${Date.now()}`,
                    role: 'system',
                    text: runId
                        ? `${language === 'zh' ? '已允许执行' : 'Execution allowed'}：${dispatchTargetLabel(pendingDispatch)}，run_id=${runId}`
                        : `${language === 'zh' ? '已允许执行' : 'Execution allowed'}：${dispatchTargetLabel(pendingDispatch)}`,
                    runId,
                    timestamp: Date.now(),
                },
            ])
            try {
                const nextStatus = await fetchOperatorStatus(selectedCompany.company_root, selectedCompany.company_id)
                setStatus(nextStatus)
            } catch {
                // Status refresh failure should not hide a successful dispatch.
            }
        } catch (err) {
            const text = err instanceof Error ? err.message : 'dispatch failed'
            setError(text)
            setMessages((current) => [
                ...current,
                {
                    id: `system-${Date.now()}`,
                    role: 'system',
                    text,
                    timestamp: Date.now(),
                },
            ])
        } finally {
            setLoading(false)
        }
    }

    function rejectPendingDispatch() {
        if (!pendingDispatch) {
            return
        }
        const rejected = pendingDispatch
        setPendingDispatch(null)
        setMessages((current) => [
            ...current,
            {
                id: `system-${Date.now()}`,
                role: 'system',
                text: `${language === 'zh' ? '已拒绝执行' : 'Execution rejected'}：${dispatchTargetLabel(rejected)}`,
                timestamp: Date.now(),
            },
        ])
    }

    function changePendingDispatch() {
        if (!pendingDispatch) {
            return
        }
        const changing = pendingDispatch
        setPendingDispatch(null)
        setDraft(changing.sourceMessage)
        window.setTimeout(() => textareaRef.current?.focus(), 0)
        setMessages((current) => [
            ...current,
            {
                id: `system-${Date.now()}`,
                role: 'system',
                text: language === 'zh' ? '已放回输入框，请修改后重新发送。' : 'Moved back to the composer. Edit and send again.',
                timestamp: Date.now(),
            },
        ])
    }

    function handleDraftKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
        if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) {
            return
        }
        event.preventDefault()
        void sendCurrentDraft()
    }

    return (
        <div className="operator-panel">
            <div className="drawer-header">
                <div className="drawer-title-wrap">
                    <span className="drawer-kicker">{language === 'zh' ? '公司入口' : 'Company Bridge'}</span>
                    <strong className="drawer-title">{operatorName}</strong>
                    <span className="drawer-subtitle">{selectedCompany.company_name}</span>
                </div>
                <button type="button" className="drawer-close" onClick={onClose}>
                    {language === 'zh' ? '隐藏' : 'Hide'}
                </button>
            </div>

            <div className="operator-hero">
                <div>
                    <span className="operator-eyebrow">{status?.operator.agent_id ?? 'company-operator'}</span>
                    <strong>{language === 'zh' ? '统一下令 / 监控 / 请示' : 'Command / Monitor / Escalate'}</strong>
                </div>
                <span className={`operator-pulse ${loading ? 'busy' : 'ready'}`} />
            </div>

            <div className="operator-toolbar">
                <button
                    type="button"
                    className={contextOpen ? 'active' : ''}
                    onClick={() => setContextOpen((open) => !open)}
                >
                    {language === 'zh' ? `上文 ${messages.length}` : `Context ${messages.length}`}
                </button>
                <span>{language === 'zh' ? 'Enter 发送 · Shift+Enter 换行' : 'Enter sends · Shift+Enter newline'}</span>
            </div>

            {contextOpen && (
                <div className="operator-context">
                    <div className="operator-context-header">
                        <span>{language === 'zh' ? '当前公司上文' : 'Company Context'}</span>
                        <button type="button" onClick={() => setMessages([])}>
                            {language === 'zh' ? '清空本地' : 'Clear Local'}
                        </button>
                    </div>
                    {messages.length > 0 ? (
                        messages.slice(-8).map((message) => (
                            <div className={`operator-context-row ${message.role}`} key={`ctx-${message.id}`}>
                                <strong>{message.role === 'user' ? (language === 'zh' ? '你' : 'You') : operatorName}</strong>
                                <span>{message.text}</span>
                            </div>
                        ))
                    ) : (
                        <div className="operator-empty compact">
                            {language === 'zh' ? '这个公司的本地对话上文为空。' : 'No local context for this company yet.'}
                        </div>
                    )}
                </div>
            )}

            <label className="operator-field">
                <span>{language === 'zh' ? '切换公司' : 'Company'}</span>
                <select
                    value={selectedCompany.company_root || selectedCompany.company_id}
                    onChange={(event) => {
                        const next = companyOptions.find((row) => companyKey(row) === event.target.value)
                        if (next) {
                            setSelectedCompany(next)
                        }
                    }}
                >
                    {[selectedCompany, ...companyOptions]
                        .filter((row, index, all) => all.findIndex((item) => companyKey(item) === companyKey(row)) === index)
                        .map((company) => (
                            <option key={companyKey(company)} value={companyKey(company)}>
                                {company.company_name}
                            </option>
                        ))}
                </select>
            </label>

            <div className="operator-status-grid">
                <div>
                    <span>{language === 'zh' ? '最近运行' : 'Latest Run'}</span>
                    <strong>{compactRunId(latestRun?.run_id)}</strong>
                </div>
                <div>
                    <span>{language === 'zh' ? 'Agent' : 'Agents'}</span>
                    <strong>{status?.agents.length ?? 0}</strong>
                </div>
                <div>
                    <span>{language === 'zh' ? '预算' : 'Budget'}</span>
                    <strong>{formatBudget(status)}</strong>
                </div>
            </div>

            <div className="operator-chat" ref={scrollRef}>
                {messages.length === 0 ? (
                    <div className="operator-empty">
                        {language === 'zh'
                            ? '你可以直接说：让游戏公司做一个像素勇者 MVP，自动拆阶段并下发。'
                            : 'Try: build a Pixel Hero MVP, split phases, and dispatch it.'}
                    </div>
                ) : (
                    messages.map((message) => (
                        <div className={`operator-message ${message.role}`} key={message.id}>
                            <span>{message.role === 'user' ? (language === 'zh' ? '你' : 'You') : operatorName}</span>
                            <p>{message.text}</p>
                            {message.runId && (
                                <button type="button" onClick={() => onOpenRun(message.runId as string)}>
                                    {language === 'zh' ? '查看工作群' : 'Open Workgroup'} · {compactRunId(message.runId)}
                                </button>
                            )}
                        </div>
                    ))
                )}
            </div>

            {error && <div className="operator-error">{error}</div>}

            <form className="operator-compose" onSubmit={submit}>
                <textarea
                    ref={textareaRef}
                    value={draft}
                    onChange={(event) => setDraft(event.target.value)}
                    onKeyDown={handleDraftKeyDown}
                    placeholder={placeholder}
                    rows={3}
                />
                <div className="operator-compose-actions">
                    <span className="operator-compose-hint">
                        {language === 'zh' ? '自然语言由 LLM 总管理解；执行会弹窗确认。' : 'Natural language routes through the LLM; execution asks for confirmation.'}
                    </span>
                    <button type="submit" disabled={loading || !draft.trim()}>
                        {loading ? (language === 'zh' ? '处理中' : 'Working') : (language === 'zh' ? '发送' : 'Send')}
                    </button>
                </div>
            </form>

            {pendingDispatch && (
                <div className="operator-confirm-backdrop" role="presentation">
                    <div className="operator-confirm-dialog" role="dialog" aria-modal="true" aria-labelledby="operator-confirm-title">
                        <div className="operator-confirm-header">
                            <span>{language === 'zh' ? '需要指示' : 'Decision Required'}</span>
                            <strong id="operator-confirm-title">{language === 'zh' ? '允许执行？' : 'Allow Execution?'}</strong>
                        </div>
                        <div className="operator-confirm-body">
                            <div>
                                <span>{language === 'zh' ? '目标' : 'Target'}</span>
                                <strong>{dispatchTargetLabel(pendingDispatch)}</strong>
                            </div>
                            <p>{pendingDispatch.summary}</p>
                        </div>
                        <div className="operator-confirm-actions">
                            <button type="button" className="primary" onClick={() => void allowPendingDispatch()} disabled={loading}>
                                <kbd>1</kbd>{language === 'zh' ? '允许' : 'Allow'}
                            </button>
                            <button type="button" onClick={rejectPendingDispatch} disabled={loading}>
                                <kbd>2</kbd>{language === 'zh' ? '拒绝' : 'Reject'}
                            </button>
                            <button type="button" onClick={changePendingDispatch} disabled={loading}>
                                <kbd>3</kbd>{language === 'zh' ? '更改' : 'Change'}
                            </button>
                        </div>
                    </div>
                </div>
            )}
        </div>
    )
}

function buildOperatorMessage(response: OperatorChatResponse, language: 'zh' | 'en') {
    const workflow = response.selected_workflow
    const questions = response.intake.clarifying_questions
    const parts = [
        response.reply,
        workflow
            ? `${language === 'zh' ? '选择 workflow' : 'Selected workflow'}: ${workflow.department} / ${workflow.skill_id}`
            : null,
        response.brain?.routing_rationale
            ? `${language === 'zh' ? '选择理由' : 'Routing rationale'}: ${response.brain.routing_rationale}`
            : null,
        response.brain?.fallback_reason
            ? `${language === 'zh' ? '诊断' : 'Diagnostic'}: ${response.brain.fallback_reason}`
            : null,
        questions.length
            ? `${language === 'zh' ? '需要确认' : 'Needs confirmation'}: ${questions.join(' / ')}`
            : null,
    ].filter(Boolean)
    return parts.join('\n')
}

function extractPendingDispatch(response: OperatorChatResponse, sourceMessage: string): PendingDispatch | null {
    const result = response.action_results?.find((row) => {
        return row.type === 'dispatch_workflow'
            && row.status === 'pending_confirmation'
            && isRecord(row.dispatch_request)
    })
    if (!result || !isRecord(result.dispatch_request)) {
        return null
    }
    return {
        id: `pending-${Date.now()}`,
        sourceMessage,
        dispatchRequest: result.dispatch_request,
        workflow: isOperatorWorkflow(result.selected_workflow) ? result.selected_workflow : response.selected_workflow,
        summary: compactDispatchSummary(String(result.dispatch_request.objective || sourceMessage)),
    }
}

function isRecord(value: unknown): value is Record<string, unknown> {
    return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}

function isOperatorWorkflow(value: unknown): value is OperatorWorkflow {
    return isRecord(value)
        && typeof value.department === 'string'
        && typeof value.skill_id === 'string'
}

function dispatchTargetLabel(pending: PendingDispatch) {
    const department = pending.workflow?.department || String(pending.dispatchRequest.department || '-')
    const skillId = pending.workflow?.skill_id || String(pending.dispatchRequest.skill_id || '-')
    return `${department}/${skillId}`
}

function compactDispatchSummary(text: string) {
    const normalized = text
        .replace(/^Operator intake objective:\s*/i, '')
        .replace(/\nScope policy:[\s\S]*$/i, '')
        .trim()
    return normalized.length > 220 ? `${normalized.slice(0, 220)}…` : normalized
}
