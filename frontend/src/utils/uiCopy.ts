import type { AgentTone, ConnectionState, DepartmentState } from './controlPlane'
import { buildingSubtitle, getFloorConfig } from './floorConfig'

export type UiLanguage = 'zh' | 'en'

export const SCENE_ZH_FONT = '/fonts/NotoSansSC-VF.ttf'

const PHRASE_MAP: Record<string, { en: string; zh: string }> = {
    'ACTIVE': { en: 'ACTIVE', zh: '活跃' },
    'AMBIENT LAYER': { en: 'Ambient Layer', zh: '环境层' },
    'AMBIENT OFFICE GRID': { en: 'AMBIENT OFFICE GRID', zh: '环境办公层' },
    'AWAITING FIRST PULL': { en: 'AWAITING FIRST PULL', zh: '等待首次拉取' },
    'BLOCKED': { en: 'BLOCKED', zh: '阻塞' },
    'DEGRADED': { en: 'DEGRADED', zh: '异常' },
    'EMPTY': { en: 'EMPTY', zh: '空载' },
    'HOT': { en: 'HOT', zh: '热点' },
    'IDLE': { en: 'IDLE', zh: '空闲' },
    'LEAD': { en: 'LEAD', zh: '负责人' },
    'LIVE': { en: 'LIVE', zh: '实时' },
    'LIVE EXECUTION': { en: 'LIVE EXECUTION', zh: '执行中' },
    'NO MATERIALIZED RUN YET': { en: 'NO MATERIALIZED RUN YET', zh: '还没有物化运行' },
    'NO SIGNAL': { en: 'NO SIGNAL', zh: '无信号' },
    'ONLINE': { en: 'ONLINE', zh: '在线' },
    'PENDING': { en: 'PENDING', zh: '待定' },
    'POLL LOOP ACTIVE': { en: 'POLL LOOP ACTIVE', zh: '轮询中' },
    'RECENT': { en: 'RECENT', zh: '最近' },
    'REVIEW': { en: 'REVIEW', zh: '评审' },
    'RUN BLOCKED': { en: 'RUN BLOCKED', zh: '运行阻塞' },
    'SCENIC BACKGROUND': { en: 'SCENIC BACKGROUND', zh: '背景场景' },
    'SNAPSHOT PENDING': { en: 'SNAPSHOT PENDING', zh: '快照待生成' },
    'STANDBY': { en: 'STANDBY', zh: '待机' },
    'STANDBY GRID': { en: 'STANDBY GRID', zh: '待命网格' },
    'SYNCING': { en: 'SYNCING', zh: '同步中' },
    'TOP': { en: 'TOP', zh: '高优先' },
    'UNREVIEWED': { en: 'UNREVIEWED', zh: '未评审' },
    'UTC PENDING': { en: 'UTC PENDING', zh: 'UTC 待定' },
    'WAITING FOR RECOVERY': { en: 'WAITING FOR RECOVERY', zh: '等待恢复' },
}

const SCENE_TERM_ZH: Record<string, string> = {
    'ADMIN': '行政',
    'ARCHITECTURE': '架构',
    'ARRAY': '阵列',
    'AUDIENCE': '用户',
    'BOARD': '董事会',
    'BRAND': '品牌',
    'BUILD': '构建',
    'BUS': '总线',
    'CAMPAIGN': '活动',
    'CLUSTER': '集群',
    'COMMAND': '指挥',
    'COMPLIANCE': '合规',
    'COMPUTE': '算力',
    'CONTENT': '内容',
    'CONTROL': '控制',
    'CORE': '核心',
    'CREATIVE': '创意',
    'C': 'C',
    'DAEMON': '中枢',
    'DELIVERY': '交付',
    'DESIGN': '设计',
    'DIRECTOR': '总监',
    'DRAMA': '剧情',
    'ENG': '工程',
    'ENGINEERING': '工程',
    'EPISODE': '剧集',
    'EXECUTIVE': '管理',
    'FINANCE': '财务',
    'GAME': '游戏',
    'GENERAL': '通用',
    'GOVERNANCE': '治理',
    'GRID': '矩阵',
    'GROWTH': '增长',
    'HQ': '总部',
    'HR': '人力',
    'INIT': '初始化',
    'LAB': '实验室',
    'LEAD': '负责人',
    'LEDGER': '账本',
    'LOBBY': '大厅',
    'MANAGEMENT': '管理',
    'MARKETING': '市场',
    'MEDIA': '媒体',
    'MGMT': '管理',
    'OPS': '运营',
    'PEOPLE': '人员',
    'PIPELINE': '流水线',
    'PLATFORM': '平台',
    'POOL': '池',
    'PORTFOLIO': '资产',
    'PRODUCT': '产品',
    'QA': '质检',
    'QUANT': '量化',
    'RD': '研发',
    'RELEASE': '发布',
    'RESEARCH': '研究',
    'RISK': '风控',
    'ROOT': '根节点',
    'SALES': '销售',
    'SCRIPT': '脚本',
    'SENIOR': '高级',
    'SHOWRUNNER': '总控',
    'STORY': '故事',
    'STRATEGY': '战略',
    'SUITE': '套层',
    'SUPPORT': '支持',
    'SYSTEM': '系统',
    'TALENT': '人才',
    'TRADE': '交易',
}

const UI_COPY = {
    en: {
        agents: 'Agents',
        artifacts: 'Artifacts',
        blockers: 'Blockers',
        clientLoop: 'Client Loop',
        controlPlaneSnapshot: 'Control Plane Snapshot',
        currentSector: 'Live Sector',
        emptyPerformance: 'Performance ledger is still empty.',
        emptyRuns: 'No run materialized yet.',
        evidence: 'Evidence',
        floorIndex: 'Floor Index',
        floors: 'Floors',
        hide: 'Hide',
        hot: 'Hot',
        hotDepartments: 'Hot Depts',
        languageSwitch: 'Switch language',
        latestActivity: 'Latest Activity',
        lead: 'Lead',
        ops: 'Ops',
        owner: 'Owner',
        quality: 'Quality',
        recentRuns: 'Recent Runs',
        review: 'Review',
        run: 'Run',
        scrollHint: (count: number) => `SCROLL THROUGH ${count} SECTORS`,
        sector: 'Sector',
        snapshotFreshness: 'Snapshot Freshness',
        snapshotUnavailable: 'Snapshot Unavailable',
        topAgents: 'Top Agents',
        topPerf: 'Top Perf',
        towerRouting: 'Tower Routing',
        throughput: 'Throughput',
        workflows: 'Workflows',
    },
    zh: {
        agents: '智能体',
        artifacts: '产物',
        blockers: '阻塞',
        clientLoop: '客户端轮询',
        controlPlaneSnapshot: '控制面快照',
        currentSector: '当前部门',
        emptyPerformance: '性能账本还没有数据。',
        emptyRuns: '还没有物化的运行记录。',
        evidence: '证据',
        floorIndex: '楼层索引',
        floors: '楼层',
        hide: '收起',
        hot: '热点',
        hotDepartments: '热点部门',
        languageSwitch: '切换语言',
        latestActivity: '最近活动',
        lead: '负责人',
        ops: '总览',
        owner: '负责人',
        quality: '质量',
        recentRuns: '最近运行',
        review: '评审',
        run: '运行',
        scrollHint: (count: number) => `滚动穿梭 ${count} 层`,
        sector: '部门',
        snapshotFreshness: '快照新鲜度',
        snapshotUnavailable: '快照不可用',
        topAgents: '核心智能体',
        topPerf: '高绩效',
        towerRouting: '楼层导航',
        throughput: '吞吐',
        workflows: '工作流',
    },
} as const

function normalizeToken(value: string) {
    return value.trim().replace(/\s+/g, ' ').replace(/[_-]+/g, ' ').toUpperCase()
}

function translateKnownPhrase(value: string, language: UiLanguage) {
    const exact = PHRASE_MAP[normalizeToken(value)]
    return exact ? exact[language] : null
}

function translatePhrase(value: string, language: UiLanguage): string {
    const known = translateKnownPhrase(value, language)
    if (known) {
        return known
    }

    const normalized = normalizeToken(value)

    const incidentMatch = normalized.match(/^(\d+) INCIDENTS? OPEN$/)
    if (incidentMatch) {
        return `${incidentMatch[1]} 个事件未关闭`
    }

    const activeLoopMatch = normalized.match(/^(\d+) ACTIVE LOOPS?$/)
    if (activeLoopMatch) {
        return `${activeLoopMatch[1]} 个活动流程`
    }

    const syncedMatch = normalized.match(/^SYNCED (.+)$/)
    if (syncedMatch) {
        return `已同步 ${translateAgeLabel(syncedMatch[1], language)}`
    }

    const snapshotMatch = normalized.match(/^SNAPSHOT (.+)$/)
    if (snapshotMatch) {
        return `快照 ${translateAgeLabel(snapshotMatch[1], language)}`
    }

    const reviewMatch = normalized.match(/^REVIEW (.+)$/)
    if (reviewMatch) {
        return `评审 ${translatePhrase(reviewMatch[1], language)}`
    }

    const lastClearedMatch = normalized.match(/^LAST CLEARED (.+)$/)
    if (lastClearedMatch) {
        return `最近清空 ${translateAgeLabel(lastClearedMatch[1], language)}`
    }

    const runAgeMatch = normalized.match(/^([A-Z0-9]+) (LIVE|\d+[MHD] AGO)$/)
    if (runAgeMatch) {
        return `${runAgeMatch[1]} ${translateAgeLabel(runAgeMatch[2], language)}`
    }

    const syncDetailMatch = value.match(/^LAST CLIENT SYNC \/ (.+)$/i)
    if (syncDetailMatch) {
        return `上次客户端同步 / ${translatePhrase(syncDetailMatch[1], language)}`
    }

    const snapshotDetailMatch = value.match(/^SNAPSHOT UTC \/ (.+)$/i)
    if (snapshotDetailMatch) {
        return `快照 UTC / ${translatePhrase(snapshotDetailMatch[1], language)}`
    }

    if (normalized.endsWith('PENDING') && normalized !== 'UTC PENDING') {
        return value.replace(/PENDING/gi, '待定')
    }

    const age = translateAgeLabel(value, language)
    if (age !== value) {
        return age
    }

    return value
}

export function normalizeUiLanguage(value: string | null | undefined): UiLanguage {
    return value === 'en' ? 'en' : 'zh'
}

export function getUiCopy(language: UiLanguage) {
    return UI_COPY[language]
}

export function sceneTextFont(language: UiLanguage) {
    return language === 'zh' ? SCENE_ZH_FONT : undefined
}

export function localizeSceneLabel(value: string, language: UiLanguage) {
    if (language === 'en') {
        return value
    }
    const normalized = normalizeToken(value)
    const exact = translateKnownPhrase(normalized, language)
    if (exact) {
        return exact
    }
    return normalized
        .split(' ')
        .map((token) => SCENE_TERM_ZH[token] || token)
        .join('')
}

export function localizeFloorName(floor: number, language: UiLanguage) {
    const config = getFloorConfig(floor)
    return localizeSceneLabel(config.name, language)
}

export function translateConnectionStateLabel(state: ConnectionState, language: UiLanguage) {
    if (state === 'online') {
        return translateKnownPhrase('ONLINE', language) || 'ONLINE'
    }
    if (state === 'syncing') {
        return translateKnownPhrase('SYNCING', language) || 'SYNCING'
    }
    if (state === 'degraded') {
        return translateKnownPhrase('DEGRADED', language) || 'DEGRADED'
    }
    return translateKnownPhrase('EMPTY', language) || 'EMPTY'
}

export function translateDepartmentStateLabel(state: DepartmentState, language: UiLanguage) {
    if (state === 'active') {
        return translateKnownPhrase('HOT', language) || 'HOT'
    }
    if (state === 'warning') {
        return translateKnownPhrase('REVIEW', language) || 'REVIEW'
    }
    if (state === 'blocked') {
        return translateKnownPhrase('BLOCKED', language) || 'BLOCKED'
    }
    return translateKnownPhrase('IDLE', language) || 'IDLE'
}

export function translateAgentToneLabel(tone: AgentTone, language: UiLanguage) {
    if (tone === 'active') {
        return translateKnownPhrase('ACTIVE', language) || 'ACTIVE'
    }
    if (tone === 'priority') {
        return translateKnownPhrase('TOP', language) || 'TOP'
    }
    if (tone === 'recent') {
        return translateKnownPhrase('RECENT', language) || 'RECENT'
    }
    if (tone === 'owner') {
        return translateKnownPhrase('LEAD', language) || 'LEAD'
    }
    if (tone === 'blocked') {
        return translateKnownPhrase('BLOCKED', language) || 'BLOCKED'
    }
    return translateKnownPhrase('IDLE', language) || 'IDLE'
}

export function translateAgeLabel(value: string, language: UiLanguage) {
    if (language === 'en') {
        return value
    }
    const normalized = normalizeToken(value)
    if (normalized === 'LIVE') {
        return '实时'
    }
    if (normalized === 'NO SIGNAL') {
        return '无信号'
    }
    const match = normalized.match(/^(\d+)([MHD]) AGO$/)
    if (!match) {
        return value
    }
    const [, amount, unit] = match
    if (unit === 'M') {
        return `${amount} 分钟前`
    }
    if (unit === 'H') {
        return `${amount} 小时前`
    }
    return `${amount} 天前`
}

export function translateDelimitedLabel(value: string, language: UiLanguage) {
    if (language === 'en') {
        return value
    }
    return value
        .split(' / ')
        .map((part) => translatePhrase(part, language))
        .join(' / ')
}

export function translateStatusReason(value: string, language: UiLanguage) {
    return language === 'en' ? value : translatePhrase(value, language)
}

export function translateActivityLabel(value: string, language: UiLanguage) {
    return translateDelimitedLabel(value, language)
}

export function translateModeLabel(mode: string | null | undefined, language: UiLanguage) {
    if (!mode) {
        return language === 'zh' ? '仓库全局' : 'REPO-GLOBAL'
    }
    const normalized = normalizeToken(mode)
    if (language === 'zh') {
        if (normalized === 'REPO GLOBAL') {
            return '仓库全局'
        }
        if (normalized === 'INSTANCE') {
            return '实例视角'
        }
        if (normalized === 'COMPANY') {
            return '公司视角'
        }
        return mode
    }
    return normalized
}

export function localizeBuildingSubtitle(language: UiLanguage) {
    return language === 'zh' ? '硅基指挥中枢' : buildingSubtitle
}
