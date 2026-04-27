import type { OpentowerAgentEntry, OpentowerCompanyPayload } from '../hooks/useOpentowerOrg'
import type { OpentowerDepartment, OpentowerOverview, OpentowerRun, OpentowerScorecard } from '../hooks/useOpentowerSnapshot'
import type { DepartmentBand } from './departmentScene'
import { findDepartmentBandForFloor } from './departmentScene'
import { getFloorName, getFloorShortName } from './floorConfig'

export type ConnectionState = 'syncing' | 'online' | 'degraded' | 'empty'
export type DepartmentState = 'active' | 'warning' | 'blocked' | 'idle'
export type AgentTone = 'active' | 'priority' | 'recent' | 'owner' | 'blocked' | 'idle'

export interface AgentVisualState {
    agentId: string
    tone: AgentTone
    toneLabel: string
    owner: boolean
    isTopPerformer: boolean
    isRecent: boolean
    workflowCount: number
    departmentId: string | null
    departmentLabel: string
    recentRunId: string | null
    recentRunLabel: string
    recentPhaseLabel: string
    recentReviewLabel: string
    recentAgeLabel: string
}

export interface RecentRunSummary {
    runId: string
    runLabel: string
    departmentId: string
    departmentLabel: string
    phaseLabel: string
    reviewLabel: string
    agentCount: number
    agentIds: string[]
    ageLabel: string
    updatedAtMs: number
    tone: DepartmentState
}

export interface TopAgentSummary {
    agentId: string
    departmentLabel: string
    departmentId: string | null
    tone: AgentTone
    toneLabel: string
    matchedRunCount: number
    workflowCount: number
    throughputLabel: string
    qualityLabel: string
    recentRunLabel: string
    recentReviewLabel: string
    recentAgeLabel: string
    owner: boolean
}

export interface DepartmentSummary {
    departmentId: string
    departmentLabel: string
    departmentName: string
    shortCode: string
    owner: string
    floorRange: [number, number]
    status: DepartmentState
    statusLabel: string
    statusReason: string
    agentCount: number
    workflowCount: number
    artifactCount: number
    incidentCount: number
    hotAgentCount: number
    topAgentCount: number
    activeAgentCount: number
    recentRunCount: number
    latestRunId: string | null
    latestRunLabel: string
    latestPhaseLabel: string
    latestReviewLabel: string
    latestActivityLabel: string
    topAgentIds: string[]
}

export interface FloorVisualState {
    floor: number
    shortCode: string
    label: string
    state: DepartmentState
    stateLabel: string
    stateReason: string
    departmentId: string | null
    hotAgentCount: number
}

export interface CurrentFloorReadout {
    floor: number
    sectorCode: string
    sectorName: string
    status: DepartmentState
    statusLabel: string
    statusReason: string
    owner: string | null
    agents: number
    workflows: number
    hotAgents: number
    topAgents: number
    artifacts: number
    incidents: number
    latestRunLabel: string
    latestPhaseLabel: string
    latestReviewLabel: string
    latestActivityLabel: string
}

export interface ControlPlaneViewModel {
    connectionState: ConnectionState
    connectionLabel: string
    syncHeadline: string
    syncDetail: string
    snapshotHeadline: string
    snapshotDetail: string
    hotDepartmentCount: number
    blockedCount: number
    departmentsById: Record<string, DepartmentSummary>
    floorsByNumber: Record<number, FloorVisualState>
    agentStatesById: Record<string, AgentVisualState>
    recentRuns: RecentRunSummary[]
    topAgents: TopAgentSummary[]
    currentFloor: CurrentFloorReadout
}

interface BuildControlPlaneInput {
    totalFloors: number
    currentFloor: number
    departmentBands: DepartmentBand[]
    company: OpentowerCompanyPayload | null
    agents: OpentowerAgentEntry[]
    snapshot: OpentowerOverview | null
    loading: boolean
    refreshing: boolean
    error: string | null
    lastSyncedAt: number | null
}

const ACTIVE_RUN_STATES = new Set(['queued', 'running', 'in_progress', 'active'])
const BLOCKED_RUN_STATES = new Set(['blocked', 'failed', 'error', 'cancelled'])
const WARNING_REVIEW_STATES = new Set(['changes_requested', 'rejected', 'pending', 'needs_review', 'escalated'])
const RECENT_RUN_WINDOW_MS = 36 * 60 * 60 * 1000

const utcDateFormatter = new Intl.DateTimeFormat('en-US', {
    month: 'short',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
    timeZone: 'UTC',
})

function parseUtc(iso: string | null | undefined) {
    if (!iso) {
        return null
    }
    const date = new Date(iso)
    return Number.isNaN(date.getTime()) ? null : date
}

function formatToken(value: string | null | undefined, fallback: string) {
    if (!value) {
        return fallback
    }
    return value.replace(/[_-]+/g, ' ').trim().toUpperCase() || fallback
}

function formatRunLabel(runId: string | null | undefined) {
    if (!runId) {
        return 'IDLE'
    }
    return runId.replace(/^run-/, '').slice(-14).toUpperCase()
}

function formatRelativeTime(timestamp: string | number | Date | null | undefined, referenceMs: number) {
    if (!timestamp) {
        return 'NO SIGNAL'
    }
    const ms = typeof timestamp === 'number'
        ? timestamp
        : timestamp instanceof Date
            ? timestamp.getTime()
            : parseUtc(timestamp)?.getTime()
    if (ms === undefined || ms === null || Number.isNaN(ms)) {
        return 'NO SIGNAL'
    }
    const diff = Math.max(referenceMs - ms, 0)
    if (diff < 60_000) {
        return 'LIVE'
    }
    if (diff < 60 * 60_000) {
        return `${Math.max(1, Math.round(diff / 60_000))}M AGO`
    }
    if (diff < 24 * 60 * 60_000) {
        return `${Math.max(1, Math.round(diff / (60 * 60_000)))}H AGO`
    }
    return `${Math.max(1, Math.round(diff / (24 * 60 * 60_000)))}D AGO`
}

function formatUtcLabel(iso: string | null | undefined) {
    const date = parseUtc(iso)
    if (!date) {
        return 'UTC PENDING'
    }
    return `${utcDateFormatter.format(date)} UTC`
}

function departmentStateLabel(state: DepartmentState) {
    if (state === 'active') {
        return 'HOT'
    }
    if (state === 'warning') {
        return 'REVIEW'
    }
    if (state === 'blocked') {
        return 'BLOCKED'
    }
    return 'IDLE'
}

function agentToneLabel(tone: AgentTone) {
    if (tone === 'active') {
        return 'ACTIVE'
    }
    if (tone === 'priority') {
        return 'TOP'
    }
    if (tone === 'recent') {
        return 'RECENT'
    }
    if (tone === 'owner') {
        return 'LEAD'
    }
    if (tone === 'blocked') {
        return 'BLOCKED'
    }
    return 'IDLE'
}

function departmentLabelForRun(run: OpentowerRun, band: DepartmentBand | null) {
    if (run.department_name) {
        return run.department_name.toUpperCase()
    }
    if (band?.departmentName) {
        return band.departmentName.toUpperCase()
    }
    return run.department.toUpperCase()
}

function resolveRunTone(run: OpentowerRun): DepartmentState {
    if (run.incident_count > 0 || BLOCKED_RUN_STATES.has(run.completion_state)) {
        return 'blocked'
    }
    if (ACTIVE_RUN_STATES.has(run.completion_state)) {
        return 'active'
    }
    if (WARNING_REVIEW_STATES.has(run.review_status)) {
        return 'warning'
    }
    return 'idle'
}

function buildRecentRunSummary(run: OpentowerRun, band: DepartmentBand | null, referenceMs: number): RecentRunSummary {
    const updatedAtMs = parseUtc(run.updated_at_utc || run.created_at_utc)?.getTime() ?? referenceMs
    return {
        runId: run.run_id,
        runLabel: formatRunLabel(run.run_id),
        departmentId: run.department,
        departmentLabel: departmentLabelForRun(run, band),
        phaseLabel: formatToken(run.phase, 'IDLE'),
        reviewLabel: formatToken(run.review_status, 'UNREVIEWED'),
        agentCount: run.agent_ids.length,
        agentIds: run.agent_ids,
        ageLabel: formatRelativeTime(run.updated_at_utc || run.created_at_utc, referenceMs),
        updatedAtMs,
        tone: resolveRunTone(run),
    }
}

function buildTopAgentSummary(
    scorecard: OpentowerScorecard,
    agent: OpentowerAgentEntry | null,
    state: AgentVisualState | null,
    band: DepartmentBand | null,
): TopAgentSummary {
    return {
        agentId: scorecard.scope_id,
        departmentLabel: band?.departmentLabel || state?.departmentLabel || 'UNASSIGNED',
        departmentId: band?.departmentId || state?.departmentId || null,
        tone: state?.tone || 'idle',
        toneLabel: state?.toneLabel || 'IDLE',
        matchedRunCount: scorecard.matched_run_count,
        workflowCount: agent?.workflow_count ?? 0,
        throughputLabel: scorecard.throughput.toFixed(0),
        qualityLabel: `${Math.round(scorecard.quality_pass_rate * 100)}%`,
        recentRunLabel: state?.recentRunLabel || 'IDLE',
        recentReviewLabel: state?.recentReviewLabel || 'UNREVIEWED',
        recentAgeLabel: state?.recentAgeLabel || 'NO SIGNAL',
        owner: state?.owner || false,
    }
}

function resolveDepartmentStatus(
    department: OpentowerDepartment | null,
    latestRun: RecentRunSummary | null,
    referenceMs: number,
): Pick<DepartmentSummary, 'status' | 'statusLabel' | 'statusReason' | 'latestActivityLabel'> {
    if ((department?.incident_count ?? 0) > 0 || latestRun?.tone === 'blocked') {
        const incidents = department?.incident_count ?? 0
        return {
            status: 'blocked',
            statusLabel: departmentStateLabel('blocked'),
            statusReason: incidents > 0 ? `${incidents} INCIDENT${incidents > 1 ? 'S' : ''} OPEN` : 'RUN BLOCKED',
            latestActivityLabel: latestRun ? `${latestRun.phaseLabel} / ${latestRun.reviewLabel}` : 'WAITING FOR RECOVERY',
        }
    }

    if (latestRun?.tone === 'warning') {
        return {
            status: 'warning',
            statusLabel: departmentStateLabel('warning'),
            statusReason: `REVIEW ${latestRun.reviewLabel}`,
            latestActivityLabel: `${latestRun.phaseLabel} / ${latestRun.ageLabel}`,
        }
    }

    if ((department?.active_run_count ?? 0) > 0) {
        return {
            status: 'active',
            statusLabel: departmentStateLabel('active'),
            statusReason: `${department?.active_run_count ?? 0} ACTIVE LOOP${department?.active_run_count === 1 ? '' : 'S'}`,
            latestActivityLabel: latestRun ? `${latestRun.phaseLabel} / ${latestRun.reviewLabel}` : 'LIVE EXECUTION',
        }
    }

    if (latestRun && referenceMs - latestRun.updatedAtMs <= RECENT_RUN_WINDOW_MS) {
        return {
            status: 'active',
            statusLabel: departmentStateLabel('active'),
            statusReason: `${latestRun.runLabel} ${latestRun.ageLabel}`,
            latestActivityLabel: `${latestRun.phaseLabel} / ${latestRun.reviewLabel}`,
        }
    }

    if ((department?.run_count ?? 0) > 0 && latestRun) {
        return {
            status: 'idle',
            statusLabel: departmentStateLabel('idle'),
            statusReason: `LAST CLEARED ${latestRun.ageLabel}`,
            latestActivityLabel: `${latestRun.phaseLabel} / ${latestRun.reviewLabel}`,
        }
    }

    return {
        status: 'idle',
        statusLabel: departmentStateLabel('idle'),
        statusReason: 'NO MATERIALIZED RUN YET',
        latestActivityLabel: 'STANDBY GRID',
    }
}

function referenceTimestamp(snapshot: OpentowerOverview | null, lastSyncedAt: number | null) {
    return parseUtc(snapshot?.generated_at_utc)?.getTime() ?? lastSyncedAt ?? Date.now()
}

export function buildControlPlaneModel({
    totalFloors,
    currentFloor,
    departmentBands,
    company,
    agents,
    snapshot,
    loading,
    refreshing,
    error,
    lastSyncedAt,
}: BuildControlPlaneInput): ControlPlaneViewModel {
    const referenceMs = referenceTimestamp(snapshot, lastSyncedAt)
    const bandByDepartmentId = new Map(departmentBands.map((band) => [band.departmentId, band]))
    const snapshotDepartmentById = new Map((snapshot?.departments ?? []).map((department) => [department.department_id, department]))
    const orgDepartmentById = new Map((company?.departments ?? []).map((department) => [department.department_id, department]))
    const recentRuns = (snapshot?.latest_runs ?? []).slice(0, 6).map((run) => {
        const band = bandByDepartmentId.get(run.department) ?? null
        return buildRecentRunSummary(run, band, referenceMs)
    })
    const recentRunSummaryByDepartmentId = new Map<string, RecentRunSummary>()
    for (const run of recentRuns) {
        if (!recentRunSummaryByDepartmentId.has(run.departmentId)) {
            recentRunSummaryByDepartmentId.set(run.departmentId, run)
        }
    }

    const topAgentIds = new Set(snapshot?.performance.top_agents.map((row) => row.scope_id) ?? [])
    const recentRunByAgentId = new Map<string, RecentRunSummary>()
    for (const run of recentRuns) {
        for (const agentId of run.agentIds) {
            if (!recentRunByAgentId.has(agentId)) {
                recentRunByAgentId.set(agentId, run)
            }
        }
    }

    const agentStatesById: Record<string, AgentVisualState> = {}
    for (const agent of agents) {
        const departmentId = agent.owner_departments[0] || agent.departments[0] || null
        const band = departmentId ? bandByDepartmentId.get(departmentId) ?? null : null
        const recentRun = recentRunByAgentId.get(agent.agent_id) ?? null
        const owner = agent.owner_departments.length > 0
        const isTopPerformer = topAgentIds.has(agent.agent_id)
        const isRecent = Boolean(recentRun)

        let tone: AgentTone = 'idle'
        if (recentRun?.tone === 'blocked') {
            tone = 'blocked'
        } else if (recentRun?.tone === 'active') {
            tone = 'active'
        } else if (isRecent) {
            tone = 'recent'
        } else if (isTopPerformer) {
            tone = 'priority'
        } else if (owner) {
            tone = 'owner'
        }

        agentStatesById[agent.agent_id] = {
            agentId: agent.agent_id,
            tone,
            toneLabel: agentToneLabel(tone),
            owner,
            isTopPerformer,
            isRecent,
            workflowCount: agent.workflow_count,
            departmentId,
            departmentLabel: band?.departmentLabel || departmentId?.toUpperCase() || 'UNASSIGNED',
            recentRunId: recentRun?.runId || null,
            recentRunLabel: recentRun?.runLabel || 'IDLE',
            recentPhaseLabel: recentRun?.phaseLabel || 'STANDBY',
            recentReviewLabel: recentRun?.reviewLabel || 'UNREVIEWED',
            recentAgeLabel: recentRun?.ageLabel || 'NO SIGNAL',
        }
    }

    const departmentsById: Record<string, DepartmentSummary> = {}
    for (const band of departmentBands) {
        const snapshotDepartment = snapshotDepartmentById.get(band.departmentId) ?? null
        const orgDepartment = orgDepartmentById.get(band.departmentId) ?? null
        const latestRun = recentRunSummaryByDepartmentId.get(band.departmentId) ?? null
        const scopedAgents = agents.filter((agent) => agent.departments.includes(band.departmentId) || agent.owner_departments.includes(band.departmentId))
        const scopedAgentStates = scopedAgents
            .map((agent) => agentStatesById[agent.agent_id])
            .filter((state): state is AgentVisualState => Boolean(state))
        const topAgentIdsInDepartment = scopedAgentStates
            .filter((state) => state.isTopPerformer)
            .map((state) => state.agentId)
        const activeAgentCount = scopedAgentStates.filter((state) => state.tone === 'active').length
        const hotAgentCount = scopedAgentStates.filter((state) => ['active', 'priority', 'recent', 'blocked'].includes(state.tone)).length
        const resolved = resolveDepartmentStatus(snapshotDepartment, latestRun, referenceMs)

        departmentsById[band.departmentId] = {
            departmentId: band.departmentId,
            departmentLabel: band.departmentLabel,
            departmentName: band.departmentName,
            shortCode: band.shortCode,
            owner: band.owner,
            floorRange: band.floorRange,
            status: resolved.status,
            statusLabel: resolved.statusLabel,
            statusReason: resolved.statusReason,
            agentCount: snapshotDepartment?.agent_count ?? orgDepartment?.agent_count ?? scopedAgents.length,
            workflowCount: snapshotDepartment?.workflow_count ?? orgDepartment?.workflow_count ?? 0,
            artifactCount: snapshotDepartment?.artifact_count ?? 0,
            incidentCount: snapshotDepartment?.incident_count ?? 0,
            hotAgentCount,
            topAgentCount: topAgentIdsInDepartment.length,
            activeAgentCount,
            recentRunCount: recentRuns.filter((run) => run.departmentId === band.departmentId).length,
            latestRunId: latestRun?.runId || null,
            latestRunLabel: latestRun?.runLabel || 'IDLE',
            latestPhaseLabel: latestRun?.phaseLabel || 'STANDBY',
            latestReviewLabel: latestRun?.reviewLabel || 'UNREVIEWED',
            latestActivityLabel: resolved.latestActivityLabel,
            topAgentIds: topAgentIdsInDepartment.slice(0, 3),
        }
    }

    const floorsByNumber: Record<number, FloorVisualState> = {}
    for (let floor = 1; floor <= totalFloors; floor += 1) {
        const band = findDepartmentBandForFloor(floor, departmentBands)
        const department = band ? departmentsById[band.departmentId] : null
        floorsByNumber[floor] = {
            floor,
            shortCode: band?.shortCode ?? getFloorShortName(floor),
            label: band?.departmentLabel ?? getFloorName(floor),
            state: department?.status ?? 'idle',
            stateLabel: department?.statusLabel ?? departmentStateLabel('idle'),
            stateReason: department?.statusReason ?? 'AMBIENT OFFICE GRID',
            departmentId: band?.departmentId ?? null,
            hotAgentCount: department?.hotAgentCount ?? 0,
        }
    }

    const hotDepartmentCount = Object.values(departmentsById).filter((department) => department.status !== 'idle').length
    const blockedCount = Math.max(snapshot?.budget.blocking_count ?? 0, snapshot?.incidents.open_count ?? 0)

    let connectionState: ConnectionState = 'empty'
    if (error) {
        connectionState = 'degraded'
    } else if (loading && !snapshot) {
        connectionState = 'syncing'
    } else if (snapshot) {
        connectionState = 'online'
    }

    const connectionLabel = connectionState === 'online'
        ? 'ONLINE'
        : connectionState === 'syncing'
            ? 'SYNCING'
            : connectionState === 'degraded'
                ? 'DEGRADED'
                : 'EMPTY'

    const syncHeadline = refreshing
        ? 'POLL LOOP ACTIVE'
        : lastSyncedAt
            ? `SYNCED ${formatRelativeTime(lastSyncedAt, Date.now())}`
            : 'AWAITING FIRST PULL'
    const syncDetail = lastSyncedAt
        ? `LAST CLIENT SYNC / ${formatUtcLabel(new Date(lastSyncedAt).toISOString())}`
        : 'LAST CLIENT SYNC / PENDING'
    const snapshotHeadline = snapshot?.generated_at_utc
        ? `SNAPSHOT ${formatRelativeTime(snapshot.generated_at_utc, Date.now())}`
        : 'SNAPSHOT PENDING'
    const snapshotDetail = snapshot?.generated_at_utc
        ? `SNAPSHOT UTC / ${formatUtcLabel(snapshot.generated_at_utc)}`
        : 'SNAPSHOT UTC / PENDING'

    const currentBand = findDepartmentBandForFloor(currentFloor, departmentBands)
    const currentDepartment = currentBand ? departmentsById[currentBand.departmentId] : null
    const currentFloorReadout: CurrentFloorReadout = currentBand && currentDepartment
        ? {
            floor: currentFloor,
            sectorCode: currentBand.shortCode,
            sectorName: currentBand.departmentLabel,
            status: currentDepartment.status,
            statusLabel: currentDepartment.statusLabel,
            statusReason: currentDepartment.statusReason,
            owner: currentDepartment.owner,
            agents: currentDepartment.agentCount,
            workflows: currentDepartment.workflowCount,
            hotAgents: currentDepartment.hotAgentCount,
            topAgents: currentDepartment.topAgentCount,
            artifacts: currentDepartment.artifactCount,
            incidents: currentDepartment.incidentCount,
            latestRunLabel: currentDepartment.latestRunLabel,
            latestPhaseLabel: currentDepartment.latestPhaseLabel,
            latestReviewLabel: currentDepartment.latestReviewLabel,
            latestActivityLabel: currentDepartment.latestActivityLabel,
        }
        : {
            floor: currentFloor,
            sectorCode: getFloorShortName(currentFloor),
            sectorName: getFloorName(currentFloor),
            status: 'idle',
            statusLabel: departmentStateLabel('idle'),
            statusReason: 'AMBIENT OFFICE GRID',
            owner: null,
            agents: 0,
            workflows: 0,
            hotAgents: 0,
            topAgents: 0,
            artifacts: 0,
            incidents: 0,
            latestRunLabel: 'IDLE',
            latestPhaseLabel: 'STANDBY',
            latestReviewLabel: 'UNREVIEWED',
            latestActivityLabel: 'SCENIC BACKGROUND',
        }

    const topAgents = (snapshot?.performance.top_agents ?? [])
        .slice(0, 4)
        .map((scorecard) => {
            const agent = agents.find((entry) => entry.agent_id === scorecard.scope_id) ?? null
            const state = agentStatesById[scorecard.scope_id] ?? null
            const departmentId = state?.departmentId || agent?.owner_departments[0] || agent?.departments[0] || null
            const band = departmentId ? bandByDepartmentId.get(departmentId) ?? null : null
            return buildTopAgentSummary(scorecard, agent, state, band)
        })

    return {
        connectionState,
        connectionLabel,
        syncHeadline,
        syncDetail,
        snapshotHeadline,
        snapshotDetail,
        hotDepartmentCount,
        blockedCount,
        departmentsById,
        floorsByNumber,
        agentStatesById,
        recentRuns: recentRuns.slice(0, 4),
        topAgents,
        currentFloor: currentFloorReadout,
    }
}
