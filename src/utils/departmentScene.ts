import type { OpentowerAgentEntry, OpentowerOrgDepartment } from '../hooks/useOpentowerOrg'

export interface DepartmentBand {
    departmentId: string
    departmentName: string
    departmentLabel: string
    shortCode: string
    owner: string
    floorRange: [number, number]
    accentColor: string
}

export interface AgentPlacement extends OpentowerAgentEntry {
    departmentId: string
    departmentName: string
    departmentLabel: string
    shortCode: string
    owner: boolean
    homeFloor: number
    accentColor: string
}

const ACCENT_COLORS = ['#00f5ff', '#ff77d8', '#ffaa00', '#62ffb0', '#7aa6ff', '#ff7d5c', '#b38cff', '#9eff5a']

const FLOOR_SLOTS: Array<{ range: [number, number]; hint: RegExp }> = [
    { range: [30, 34], hint: /(game|product|engineering|platform|build|system|play)/i },
    { range: [10, 14], hint: /(finance|risk|trade|portfolio|ledger|compliance|quant)/i },
    { range: [25, 29], hint: /(drama|story|content|design|creative|episode|script|media)/i },
    { range: [20, 24], hint: /(marketing|growth|audience|campaign|brand)/i },
    { range: [15, 19], hint: /(sales|operations|delivery|ops|support|release|qa)/i },
    { range: [35, 39], hint: /(research|lab|core|architecture|strategy|showrunner)/i },
    { range: [5, 9], hint: /(people|hr|talent|admin|general)/i },
    { range: [40, 44], hint: /(lead|executive|hq|director|management)/i },
    { range: [45, 47], hint: /(governance|review|compliance|control)/i },
    { range: [48, 49], hint: /(ceo|root|command|board)/i },
    { range: [2, 4], hint: /(compute|analysis|backoffice|operations)/i },
]

function shortCode(label: string, name: string) {
    const preferred = (label || '').trim()
    if (preferred) {
        return preferred.toUpperCase().replace(/\s+/g, '_').slice(0, 12)
    }
    const normalized = (name || 'DEPT')
        .toUpperCase()
        .replace(/[^A-Z0-9]+/g, '_')
        .replace(/^_+|_+$/g, '')
    return normalized.slice(0, 12) || 'DEPT'
}

function slotMatchText(row: OpentowerOrgDepartment) {
    return `${row.department_id} ${row.name} ${row.label} ${row.owner}`.toLowerCase()
}

function inclusiveFloors(range: [number, number]) {
    const floors: number[] = []
    for (let floor = range[0]; floor <= range[1]; floor += 1) {
        floors.push(floor)
    }
    return floors
}

export function buildDepartmentBands(departments: OpentowerOrgDepartment[]) {
    const availableSlots = [...FLOOR_SLOTS]
    return departments
        .filter((row) => row.department_id)
        .map((row, index) => {
            const text = slotMatchText(row)
            const slotIndex = availableSlots.findIndex((slot) => slot.hint.test(text))
            const resolvedIndex = slotIndex >= 0 ? slotIndex : 0
            const slot = availableSlots.splice(resolvedIndex, 1)[0] ?? FLOOR_SLOTS[index % FLOOR_SLOTS.length]
            return {
                departmentId: row.department_id,
                departmentName: row.name,
                departmentLabel: row.label || row.department_id.toUpperCase(),
                shortCode: shortCode(row.label, row.name),
                owner: row.owner,
                floorRange: slot.range,
                accentColor: ACCENT_COLORS[index % ACCENT_COLORS.length],
            } satisfies DepartmentBand
        })
}

function sortAgents(agents: AgentPlacement[]) {
    return [...agents].sort((left, right) => {
        if (left.owner !== right.owner) {
            return left.owner ? -1 : 1
        }
        if (left.throughput !== right.throughput) {
            return right.throughput - left.throughput
        }
        if (left.workflow_count !== right.workflow_count) {
            return right.workflow_count - left.workflow_count
        }
        return left.agent_id.localeCompare(right.agent_id)
    })
}

function resolveAgentBand(agent: OpentowerAgentEntry, bands: DepartmentBand[]) {
    const owned = bands.find((band) => agent.owner_departments.includes(band.departmentId))
    if (owned) {
        return owned
    }
    const explicit = bands.find((band) => agent.departments.includes(band.departmentId))
    if (explicit) {
        return explicit
    }
    return bands[0] ?? null
}

export function buildAgentPlacements(bands: DepartmentBand[], agents: OpentowerAgentEntry[]) {
    const grouped: Record<number, AgentPlacement[]> = {}

    for (const rawAgent of agents) {
        const band = resolveAgentBand(rawAgent, bands)
        if (!band) {
            continue
        }
        const floors = inclusiveFloors(band.floorRange)
        const existing = Object.values(grouped).flat().filter((row) => row.departmentId === band.departmentId)
        const homeFloor = floors[existing.length % floors.length] ?? band.floorRange[0]
        const agent: AgentPlacement = {
            ...rawAgent,
            departmentId: band.departmentId,
            departmentName: band.departmentName,
            departmentLabel: band.departmentLabel,
            shortCode: band.shortCode,
            owner: rawAgent.owner_departments.includes(band.departmentId),
            homeFloor,
            accentColor: band.accentColor,
        }
        grouped[homeFloor] = [...(grouped[homeFloor] ?? []), agent]
    }

    for (const floor of Object.keys(grouped)) {
        grouped[Number(floor)] = sortAgents(grouped[Number(floor)])
    }

    return grouped
}

export function findDepartmentBandForFloor(floor: number, bands: DepartmentBand[]) {
    return bands.find((band) => floor >= band.floorRange[0] && floor <= band.floorRange[1]) ?? null
}
