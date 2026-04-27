import type { UseLiveRunEventsState, LiveAgentStatus } from '../../hooks/useLiveRunEvents'
import type { RecentRunSummary } from '../../utils/controlPlane'
import type { UiLanguage } from '../../utils/uiCopy'

interface AgentWorkgroupPanelProps {
    runId: string | null
    liveRun: UseLiveRunEventsState
    recentRuns: RecentRunSummary[]
    language: UiLanguage
    onSelectRun: (runId: string) => void
    onClose: () => void
}

function shortRunId(runId: string | null) {
    if (!runId) {
        return 'NO RUN'
    }
    return runId.replace(/^run-/, '').slice(-14).toUpperCase()
}

function shortPath(path: string | undefined) {
    if (!path) {
        return null
    }
    const parts = path.replace(/\\/g, '/').split('/').filter(Boolean)
    return parts.slice(-3).join('/')
}

function formatTokens(value: number, known: boolean, language: UiLanguage) {
    if (!known) {
        return language === 'zh' ? 'token 未知' : 'tokens unknown'
    }
    if (value >= 1000) {
        return `${(value / 1000).toFixed(1)}k`
    }
    return `${value}`
}

function formatEventTime(value: string | undefined) {
    if (!value) {
        return '--:--:--'
    }
    const date = new Date(value)
    if (Number.isNaN(date.getTime())) {
        return '--:--:--'
    }
    return date.toLocaleTimeString([], { hour12: false, hour: '2-digit', minute: '2-digit', second: '2-digit' })
}

function formatCommand(command: string[] | string | undefined) {
    if (!command) {
        return null
    }
    return Array.isArray(command) ? command.join(' ') : command
}

function eventMetaLine(event: { path?: string; command?: string[] | string; changed_files?: string[]; duration_ms?: number }) {
    const parts: string[] = []
    const command = formatCommand(event.command)
    if (event.path) {
        parts.push(shortPath(event.path) || event.path)
    }
    if (command) {
        parts.push(command)
    }
    if (event.changed_files?.length) {
        parts.push(`changed ${event.changed_files.length}`)
    }
    if (typeof event.duration_ms === 'number') {
        parts.push(`${event.duration_ms}ms`)
    }
    return parts.join(' / ')
}

function statusLabel(status: string, language: UiLanguage) {
    const labels: Record<string, { en: string; zh: string }> = {
        idle: { en: 'Idle', zh: '空闲' },
        loading: { en: 'Loading', zh: '加载中' },
        queued: { en: 'Queued', zh: '排队中' },
        running: { en: 'Running', zh: '执行中' },
        completed: { en: 'Completed', zh: '已完成' },
        failed: { en: 'Failed', zh: '失败' },
        empty: { en: 'Empty', zh: '无事件' },
    }
    return labels[status]?.[language] ?? status
}

function agentStatusLabel(status: LiveAgentStatus, language: UiLanguage) {
    const labels: Record<LiveAgentStatus, { en: string; zh: string }> = {
        queued: { en: 'queued', zh: '排队' },
        working: { en: 'working', zh: '工作中' },
        done: { en: 'done', zh: '完成' },
        failed: { en: 'failed', zh: '失败' },
        idle: { en: 'idle', zh: '空闲' },
    }
    return labels[status][language]
}

function eventLabel(event: string, language: UiLanguage) {
    const labels: Record<string, { en: string; zh: string }> = {
        dispatch_completed: { en: 'Dispatch prepared', zh: '调度已准备' },
        run_started: { en: 'Workflow started', zh: '流程已开始' },
        turn_started: { en: 'Agent started', zh: 'Agent 开始' },
        tool_action_started: { en: 'Tool started', zh: '工具开始' },
        tool_action_completed: { en: 'Tool completed', zh: '工具完成' },
        tool_action_failed: { en: 'Tool failed', zh: '工具失败' },
        turn_completed: { en: 'Agent completed', zh: 'Agent 完成' },
        run_completed: { en: 'Run completed', zh: '运行完成' },
        run_failed: { en: 'Run failed', zh: '运行失败' },
    }
    return labels[event]?.[language] ?? event
}

function eventTone(event: string) {
    if (event === 'run_failed' || event === 'tool_action_failed') {
        return 'blocked'
    }
    if (event === 'turn_started' || event === 'run_started' || event === 'tool_action_started') {
        return 'active'
    }
    if (event === 'turn_completed' || event === 'run_completed' || event === 'tool_action_completed') {
        return 'recent'
    }
    return 'idle'
}

export default function AgentWorkgroupPanel({
    runId,
    liveRun,
    recentRuns,
    language,
    onSelectRun,
    onClose,
}: AgentWorkgroupPanelProps) {
    const latestTerminal = [...liveRun.timeline].reverse().find((event) => event.event === 'run_completed')
    const transcriptPath = shortPath(latestTerminal?.transcript_file)
    const finalOutputPath = shortPath(latestTerminal?.final_output_file)
    const groupChatPath = shortPath(latestTerminal?.group_chat_file)

    return (
        <div className="overview-panel workgroup-panel">
            <div className="drawer-header">
                <div className="drawer-title-wrap">
                    <span className="drawer-kicker">{language === 'zh' ? 'Agent 工作群' : 'Agent Workgroup'}</span>
                    <strong className="drawer-title">{shortRunId(runId)}</strong>
                    <span className="drawer-subtitle">
                        {statusLabel(liveRun.status, language)} / {liveRun.connectionState}
                    </span>
                </div>
                <button type="button" className="drawer-close" onClick={onClose}>
                    {language === 'zh' ? '收起' : 'Hide'}
                </button>
            </div>

            <div className="overview-status-line">
                <span className={`connection-badge ${liveRun.connectionState === 'streaming' ? 'online' : 'syncing'}`}>
                    {liveRun.connectionState}
                </span>
                <span className={`status-pill state-${liveRun.status === 'failed' ? 'blocked' : liveRun.status === 'running' ? 'active' : 'idle'}`}>
                    {statusLabel(liveRun.status, language)}
                </span>
            </div>

            <div className="overview-sync-grid">
                <div className="overview-sync-card">
                    <span className="overview-sync-label">{language === 'zh' ? 'Token' : 'Tokens'}</span>
                    <strong className="overview-sync-headline">
                        {formatTokens(liveRun.totals.tokens, liveRun.totals.token_usage_known, language)}
                    </strong>
                    <span className="overview-sync-detail">
                        {liveRun.totals.turns} {language === 'zh' ? '轮交接' : 'turns'}
                    </span>
                </div>
                <div className="overview-sync-card">
                    <span className="overview-sync-label">{language === 'zh' ? 'Agents' : 'Agents'}</span>
                    <strong className="overview-sync-headline">{liveRun.agents.length}</strong>
                    <span className="overview-sync-detail">
                        {liveRun.timeline.length} {language === 'zh' ? '条事件' : 'events'}
                    </span>
                </div>
            </div>

            <div className="signal-section">
                <div className="signal-section-header">
                    <span>{language === 'zh' ? '选择运行' : 'Select Run'}</span>
                    <span>{recentRuns.length}</span>
                </div>
                <div className="workgroup-run-picker">
                    {recentRuns.length > 0 ? (
                        recentRuns.map((run) => (
                            <button
                                key={run.runId}
                                type="button"
                                className={`workgroup-run-chip ${run.runId === runId ? 'active' : ''}`}
                                onClick={() => onSelectRun(run.runId)}
                            >
                                {run.runLabel}
                            </button>
                        ))
                    ) : (
                        <div className="empty-state">{language === 'zh' ? '还没有可选择的运行。' : 'No runs available.'}</div>
                    )}
                </div>
            </div>

            <div className="signal-section">
                <div className="signal-section-header">
                    <span>{language === 'zh' ? '成员状态' : 'Agent Status'}</span>
                    <span>{liveRun.agents.length}</span>
                </div>
                {liveRun.agents.length > 0 ? (
                    liveRun.agents.map((agent) => (
                        <div className={`signal-row ${agent.status === 'failed' ? 'blocked' : agent.status === 'working' ? 'active' : 'idle'}`} key={agent.agentId}>
                            <div className="signal-main">
                                <span className="signal-primary">{agent.displayName}</span>
                                <span className="signal-secondary">
                                    {agent.agentId} / {agent.model || 'model pending'}
                                    {agent.codeToolProfile ? ` / ${agent.codeToolProfile}` : ''}
                                </span>
                            </div>
                            <div className="signal-metrics">
                                <span>{agentStatusLabel(agent.status, language)}</span>
                                <span>{formatTokens(agent.tokenUsage, agent.tokenUsageKnown, language)}</span>
                                <span>{formatEventTime(agent.lastEventAt || undefined)}</span>
                            </div>
                        </div>
                    ))
                ) : (
                    <div className="empty-state">{language === 'zh' ? '等待 agent 事件。' : 'Waiting for agent events.'}</div>
                )}
            </div>

            <div className="signal-section">
                <div className="signal-section-header">
                    <span>{language === 'zh' ? '群消息' : 'Timeline'}</span>
                    <span>{liveRun.timeline.length}</span>
                </div>
                <div className="workgroup-timeline">
                    {liveRun.timeline.length > 0 ? (
                        liveRun.timeline.map((event) => (
                            <div className={`workgroup-message ${eventTone(event.event)}`} key={event.event_id || `${event.run_id}:${event.sequence}`}>
                                <div className="workgroup-message-header">
                                    <span>{event.agent_id || eventLabel(event.event, language)}</span>
                                    <span>{formatEventTime(event.timestamp_utc)}</span>
                                </div>
                                <div className="workgroup-message-title">
                                    {eventLabel(event.event, language)}
                                    {event.tool_name ? ` / ${event.tool_name}${event.tool_status ? `:${event.tool_status}` : ''}` : ''}
                                    {typeof event.token_delta === 'number' ? ` / +${event.token_delta} tokens` : ''}
                                </div>
                                {eventMetaLine(event) ? <div className="workgroup-message-meta">{eventMetaLine(event)}</div> : null}
                                {event.output_preview ? (
                                    <p className="workgroup-output">{event.output_preview}</p>
                                ) : event.error ? (
                                    <p className="workgroup-output error">{event.error}</p>
                                ) : null}
                            </div>
                        ))
                    ) : (
                        <div className="empty-state">{language === 'zh' ? '打开运行后会显示实时事件。' : 'Live events will appear here.'}</div>
                    )}
                </div>
            </div>

            {(transcriptPath || finalOutputPath || groupChatPath) && (
                <div className="workgroup-artifacts">
                    {transcriptPath && <span>Transcript / {transcriptPath}</span>}
                    {finalOutputPath && <span>Output / {finalOutputPath}</span>}
                    {groupChatPath && <span>Group / {groupChatPath}</span>}
                </div>
            )}

            {liveRun.error && <div className="snapshot-error">{liveRun.error}</div>}
        </div>
    )
}
