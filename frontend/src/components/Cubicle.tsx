'use client'

import { useMemo, useRef } from 'react'
import { useFrame } from '@react-three/fiber'
import * as THREE from 'three'
import Character from './Character'
import type { AgentPlacement } from '../utils/departmentScene'
import type { AgentTone, AgentVisualState, DepartmentState } from '../utils/controlPlane'

interface CubicleProps {
    position: [number, number, number]
    col: number
    row: number
    floorIndex: number
    floorActive: boolean
    agent: AgentPlacement | null
    agentState: AgentVisualState | null
    accentColor: string | null
    agentMode: boolean
    floorState: DepartmentState
}

function seededRandom(seed: number) {
    let s = seed
    return () => {
        s = (s * 9301 + 49297) % 233280
        return s / 233280
    }
}

const MONITOR_COLORS = ['#0044ff', '#00ff88', '#ff4400', '#ff00ff', '#ffaa00', '#00f5ff', '#4488ff', '#ff6644']
const TONE_COLORS: Record<AgentTone, string> = {
    active: '#00ff88',
    priority: '#ffaa00',
    recent: '#00f5ff',
    owner: '#7aa6ff',
    blocked: '#ff5f7a',
    idle: '#7a82a5',
}

function toneIntensity(tone: AgentTone | null) {
    if (tone === 'active') {
        return 2.0
    }
    if (tone === 'blocked') {
        return 1.85
    }
    if (tone === 'recent') {
        return 1.55
    }
    if (tone === 'priority') {
        return 1.35
    }
    if (tone === 'owner') {
        return 1.15
    }
    return 1.0
}

export default function Cubicle({
    position,
    col,
    row,
    floorIndex,
    floorActive,
    agent,
    agentState,
    accentColor,
    agentMode,
    floorState,
}: CubicleProps) {
    const monitorRef = useRef<THREE.Mesh>(null)
    const ledRef = useRef<THREE.Mesh>(null)
    const seed = floorIndex * 1000 + row * 100 + col
    const rng = useMemo(() => seededRandom(seed), [seed])

    const baseColor = useMemo(
        () => accentColor || MONITOR_COLORS[Math.floor(rng() * MONITOR_COLORS.length)],
        [accentColor, rng],
    )
    const monitorColor = agentState
        ? TONE_COLORS[agentState.tone] || baseColor
        : floorState === 'blocked'
            ? '#6d1d2c'
            : baseColor
    const isOverloaded = useMemo(() => (!agent && rng() < 0.1), [agent, rng])
    const monitorSize = useMemo(() => 0.35 + rng() * 0.15, [rng])
    const ledPhase = useMemo(() => rng() * Math.PI * 2, [rng])
    const signalIntensity = agentState ? toneIntensity(agentState.tone) : floorState === 'active' ? 1.15 : 1
    const showCharacter = Boolean(agent) || (!agentMode && row === 2)

    useFrame((state) => {
        if (!floorActive) {
            return
        }
        const t = state.clock.elapsedTime

        if (monitorRef.current) {
            const mat = monitorRef.current.material as THREE.MeshStandardMaterial
            const scanPulse = 1.0 + Math.sin(t * 2 + seed) * 0.3

            if (isOverloaded) {
                mat.emissive.set(Math.random() > 0.15 ? '#ff1100' : '#330000')
                mat.emissiveIntensity = 1.5 + Math.random() * 2
            } else {
                mat.emissive.set(monitorColor)
                mat.emissiveIntensity = scanPulse * signalIntensity
            }
        }

        if (ledRef.current) {
            const mat = ledRef.current.material as THREE.MeshStandardMaterial
            mat.emissive.set(isOverloaded ? '#ff1100' : monitorColor)
            mat.emissiveIntensity = (0.8 + Math.sin(t * 1.5 + ledPhase) * 0.5) * signalIntensity
        }
    })

    return (
        <group position={position}>
            <mesh position={[-0.85, 0.5, 0]}>
                <boxGeometry args={[0.04, 1.0, 0.04]} />
                <meshStandardMaterial color="#0a0a12" metalness={0.95} roughness={0.2} transparent opacity={0.5} />
            </mesh>
            <mesh position={[0.85, 0.5, 0]}>
                <boxGeometry args={[0.04, 1.0, 0.04]} />
                <meshStandardMaterial color="#0a0a12" metalness={0.95} roughness={0.2} transparent opacity={0.5} />
            </mesh>
            <mesh position={[0, 1.0, 0]}>
                <boxGeometry args={[1.74, 0.03, 0.04]} />
                <meshStandardMaterial color="#0a0a12" metalness={0.95} roughness={0.2} transparent opacity={0.5} />
            </mesh>
            <mesh position={[0, 0.02, 0]}>
                <boxGeometry args={[1.74, 0.04, 1.2]} />
                <meshStandardMaterial color="#080810" metalness={0.8} roughness={0.3} />
            </mesh>

            <mesh ref={ledRef} position={[-0.88, 0.5, 0]}>
                <boxGeometry args={[0.02, 0.8, 0.02]} />
                <meshStandardMaterial color="#000" emissive={isOverloaded ? '#ff1100' : monitorColor} emissiveIntensity={1.0} />
            </mesh>

            <mesh ref={monitorRef} position={[0, 0.75, 0.15]}>
                <boxGeometry args={[monitorSize * 2.4, monitorSize * 1.5, 0.015]} />
                <meshStandardMaterial color="#000000" emissive={isOverloaded ? '#ff1100' : monitorColor} emissiveIntensity={1.2} />
            </mesh>
            <mesh position={[0, 0.75, 0.14]}>
                <boxGeometry args={[monitorSize * 2.4 + 0.03, monitorSize * 1.5 + 0.03, 0.01]} />
                <meshStandardMaterial color="#0a0a10" metalness={0.9} roughness={0.2} />
            </mesh>

            <mesh position={[0.3, 0.01, 0.2]}>
                <cylinderGeometry args={[0.015, 0.015, 0.6, 4]} />
                <meshStandardMaterial color="#0e0e14" metalness={0.7} />
            </mesh>
            <mesh position={[-0.3, 0.01, 0.2]} rotation={[0, 0.5, 0]}>
                <cylinderGeometry args={[0.015, 0.015, 0.5, 4]} />
                <meshStandardMaterial color="#0e0e14" metalness={0.7} />
            </mesh>

            {showCharacter && (
                <Character
                    position={[0, 0, 0.25]}
                    pose="typing"
                    seed={seed}
                    floorActive={floorActive}
                    accentColor={monitorColor}
                    agent={agent ? {
                        agentId: agent.agent_id,
                        departmentLabel: agent.departmentLabel,
                        tone: agentState?.tone ?? (agent.owner ? 'owner' : 'idle'),
                        toneLabel: agentState?.toneLabel ?? (agent.owner ? 'LEAD' : 'IDLE'),
                        workflowCount: agent.workflow_count,
                        throughput: agent.throughput,
                        qualityPassRate: agent.quality_pass_rate,
                        evidenceCompletionRate: agent.evidence_completion_rate,
                        owner: agent.owner,
                        isTopPerformer: agentState?.isTopPerformer ?? false,
                        recentRunLabel: agentState?.recentRunLabel ?? 'IDLE',
                        recentReviewLabel: agentState?.recentReviewLabel ?? 'UNREVIEWED',
                        recentAgeLabel: agentState?.recentAgeLabel ?? 'NO SIGNAL',
                    } : null}
                />
            )}
        </group>
    )
}
