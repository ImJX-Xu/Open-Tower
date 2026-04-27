'use client'

import { memo, useMemo, useRef, useState } from 'react'
import { useFrame, type ThreeEvent } from '@react-three/fiber'
import { Html } from '@react-three/drei'
import * as THREE from 'three'
import { useUiLanguage } from '../hooks/useUiLanguage'
import {
    getUiCopy,
    translateAgeLabel,
    translateAgentToneLabel,
    translateDelimitedLabel,
} from '../utils/uiCopy'
import type { AgentTone } from '../utils/controlPlane'

interface CharacterAgentMeta {
    agentId: string
    departmentLabel: string
    tone: AgentTone
    toneLabel: string
    workflowCount: number
    throughput: number
    qualityPassRate: number
    evidenceCompletionRate: number
    owner: boolean
    isTopPerformer: boolean
    recentRunLabel: string
    recentReviewLabel: string
    recentAgeLabel: string
}

interface CharacterProps {
    position: [number, number, number]
    pose: 'typing' | 'standing' | 'phone' | 'sitting' | 'leaning'
    seed: number
    floorActive: boolean
    accentColor?: string | null
    agent?: CharacterAgentMeta | null
}

function seededRandom(seed: number) {
    let s = seed
    return () => {
        s = (s * 16807) % 2147483647
        return (s - 1) / 2147483646
    }
}

function resolveToneColor(tone: AgentTone | undefined, accentColor: string) {
    if (tone === 'active') {
        return '#00ff88'
    }
    if (tone === 'priority') {
        return '#ffaa00'
    }
    if (tone === 'recent') {
        return '#00f5ff'
    }
    if (tone === 'owner') {
        return accentColor
    }
    if (tone === 'blocked') {
        return '#ff5f7a'
    }
    return '#7a82a5'
}

const torsoGeo = new THREE.BoxGeometry(0.3, 0.35, 0.18)
const headGeo = new THREE.SphereGeometry(0.1, 6, 6)
const hairGeo = new THREE.SphereGeometry(0.09, 6, 4, 0, Math.PI * 2, 0, Math.PI / 2)
const armGeo = new THREE.BoxGeometry(0.08, 0.25, 0.08)
const handGeo = new THREE.SphereGeometry(0.035, 4, 4)
const legGeo = new THREE.BoxGeometry(0.1, 0.34, 0.1)
const hitboxGeo = new THREE.BoxGeometry(1.2, 2.0, 0.8)
const statusRingGeo = new THREE.TorusGeometry(0.24, 0.028, 8, 24)
const statusBeaconGeo = new THREE.SphereGeometry(0.045, 8, 8)
const hitboxMat = new THREE.MeshBasicMaterial({ visible: false })
const ringIdleMat = new THREE.MeshStandardMaterial({ color: '#11131f', emissive: '#11131f', emissiveIntensity: 0.2 })

const hairMat = new THREE.MeshStandardMaterial({ color: '#1a1a1a', roughness: 0.9 })
const pantsMat = new THREE.MeshStandardMaterial({ color: '#1a1a2a', roughness: 0.8 })

const SKIN_COLORS = ['#e8b89a', '#c48a6a', '#8d5524', '#f5d0a9', '#d4a57b']
const SHIRT_COLORS = ['#1a3a5c', '#3c1a5c', '#5c1a2a', '#1a5c3a', '#4a4a5c']

const Character = memo(function Character({ position, seed, floorActive, accentColor, agent }: CharacterProps) {
    const groupRef = useRef<THREE.Group>(null)
    const headRef = useRef<THREE.Group>(null)
    const leftArmRef = useRef<THREE.Group>(null)
    const rightArmRef = useRef<THREE.Group>(null)
    const ringRef = useRef<THREE.Mesh>(null)
    const frameCountRef = useRef(0)
    const [selected, setSelected] = useState(false)
    const { language } = useUiLanguage()
    const copy = getUiCopy(language)

    const data = useMemo(() => {
        const rand = seededRandom(seed)
        const baseAccent = accentColor || SHIRT_COLORS[Math.floor(rand() * SHIRT_COLORS.length)]
        const resolvedAccent = new THREE.Color(resolveToneColor(agent?.tone, baseAccent))
        const shirtColor = resolvedAccent.clone().lerp(new THREE.Color('#0f1324'), agent ? 0.28 : 0.55)
        return {
            skinMat: new THREE.MeshStandardMaterial({
                color: SKIN_COLORS[Math.floor(rand() * SKIN_COLORS.length)],
                roughness: 0.7,
            }),
            shirtMat: new THREE.MeshStandardMaterial({
                color: shirtColor,
                roughness: 0.8,
                emissive: resolvedAccent.clone().multiplyScalar(agent ? 0.25 : 0.05),
                emissiveIntensity: agent ? 0.7 : 0.15,
            }),
            animSpeed: 1.5 + rand() * 2,
            animStyle: Math.floor(rand() * 3),
            accent: resolvedAccent,
        }
    }, [accentColor, agent, seed])

    useFrame(({ clock }) => {
        if (!floorActive) {
            return
        }

        frameCountRef.current += 1
        if (frameCountRef.current % 4 !== 0) {
            return
        }

        const t = clock.elapsedTime * data.animSpeed

        if (headRef.current) {
            headRef.current.rotation.y = Math.sin(t * 0.4) * 0.1
            headRef.current.rotation.x = Math.sin(t * 0.3) * 0.05 - 0.1
        }

        if (data.animStyle === 0) {
            if (leftArmRef.current) {
                leftArmRef.current.rotation.x = -Math.PI / 3 + Math.sin(t * 3) * 0.08
            }
            if (rightArmRef.current) {
                rightArmRef.current.rotation.x = -Math.PI / 3 + Math.sin(t * 3.5 + 1) * 0.08
            }
        } else if (data.animStyle === 2 && rightArmRef.current) {
            rightArmRef.current.rotation.x = -Math.PI / 2.2
            rightArmRef.current.rotation.z = -0.3
        }

        if (ringRef.current && agent) {
            const material = ringRef.current.material as THREE.MeshStandardMaterial
            const basePulse = agent.tone === 'active'
                ? 1.45 + Math.sin(t * 4) * 0.55
                : agent.tone === 'blocked'
                    ? 1.2 + Math.sin(t * 5) * 0.45
                    : agent.tone === 'recent'
                        ? 1.15 + Math.sin(t * 2.7) * 0.28
                        : agent.tone === 'priority'
                            ? 1.05 + Math.sin(t * 2.2) * 0.22
                            : agent.tone === 'owner'
                                ? 0.95 + Math.sin(t * 1.6) * 0.16
                                : 0.7 + Math.sin(t * 1.2) * 0.1
            material.emissiveIntensity = basePulse + (selected ? 0.75 : 0)
        }
    })

    const ringMaterial = useMemo(() => {
        if (!agent) {
            return ringIdleMat
        }
        return new THREE.MeshStandardMaterial({
            color: data.accent,
            emissive: data.accent,
            emissiveIntensity: agent.tone === 'active' ? 1.4 : agent.tone === 'blocked' ? 1.2 : 0.9,
        })
    }, [agent, data.accent])

    const beaconMaterial = useMemo(() => {
        if (!agent) {
            return null
        }
        return new THREE.MeshStandardMaterial({
            color: data.accent,
            emissive: data.accent,
            emissiveIntensity: selected ? 2.2 : 1.35,
            roughness: 0.35,
        })
    }, [agent, data.accent, selected])

    const qualityRate = agent ? `${Math.round(agent.qualityPassRate * 100)}%` : ''
    const evidenceRate = agent ? `${Math.round(agent.evidenceCompletionRate * 100)}%` : ''
    const isInteractive = Boolean(agent)

    const handlePointerEnter = (e: ThreeEvent<PointerEvent>) => {
        e.stopPropagation()
        if (!isInteractive) {
            return
        }
        document.body.style.cursor = 'pointer'
    }

    const handlePointerLeave = (e: ThreeEvent<PointerEvent>) => {
        e.stopPropagation()
        document.body.style.cursor = 'auto'
    }

    const handleClick = (e: ThreeEvent<MouseEvent>) => {
        e.stopPropagation()
        if (!isInteractive) {
            return
        }
        setSelected((current) => !current)
    }

    return (
        <group ref={groupRef} position={position}>
            <mesh
                position={[0, 0.75, 0.1]}
                geometry={hitboxGeo}
                material={hitboxMat}
                onPointerEnter={handlePointerEnter}
                onPointerLeave={handlePointerLeave}
                onClick={handleClick}
            />

            {agent ? (
                <>
                    <mesh
                        ref={ringRef}
                        position={[0, 0.07, 0.02]}
                        rotation={[Math.PI / 2, 0, 0]}
                        scale={selected ? [1.22, 1.22, 1.22] : [1, 1, 1]}
                        geometry={statusRingGeo}
                        material={ringMaterial}
                    />
                    {beaconMaterial ? (
                        <mesh position={[0, 1.22, 0.04]} geometry={statusBeaconGeo} material={beaconMaterial} />
                    ) : null}
                </>
            ) : null}

            <mesh position={[0, 0.72, 0]} geometry={torsoGeo} material={data.shirtMat} />

            <group ref={headRef} position={[0, 1.02, 0]}>
                <mesh geometry={headGeo} material={data.skinMat} />
                <mesh position={[0, 0.06, -0.02]} geometry={hairGeo} material={hairMat} />
            </group>

            <group ref={leftArmRef} position={[-0.22, 0.55, 0]}>
                <mesh position={[0, -0.12, 0]} geometry={armGeo} material={data.shirtMat} />
                <mesh position={[0, -0.26, 0.02]} geometry={handGeo} material={data.skinMat} />
            </group>

            <group ref={rightArmRef} position={[0.22, 0.55, 0]}>
                <mesh position={[0, -0.12, 0]} geometry={armGeo} material={data.shirtMat} />
                <mesh position={[0, -0.26, 0.02]} geometry={handGeo} material={data.skinMat} />
            </group>

            <mesh position={[-0.08, 0.28, 0.05]} geometry={legGeo} material={pantsMat} />
            <mesh position={[0.08, 0.28, 0.05]} geometry={legGeo} material={pantsMat} />

            {selected && agent && (
                <Html
                    position={[0, 1.2, 0.24]}
                    center
                    distanceFactor={8}
                    zIndexRange={[100, 0]}
                    style={{ pointerEvents: 'auto' }}
                >
                    <div className="agent-card selected">
                        <div className="agent-card-header">
                            <span className="agent-card-id">{agent.agentId}</span>
                            <div className="agent-card-tags">
                                <span className={`agent-card-state ${agent.tone}`}>{translateAgentToneLabel(agent.tone, language)}</span>
                                {agent.owner ? <span className="agent-card-chip">{copy.lead}</span> : null}
                                {agent.isTopPerformer ? <span className="agent-card-chip top">{copy.topPerf}</span> : null}
                                <button
                                    type="button"
                                    className="agent-card-close"
                                    onClick={(event) => {
                                        event.stopPropagation()
                                        setSelected(false)
                                    }}
                                    aria-label={language === 'zh' ? '关闭智能体状态' : 'Close agent status'}
                                >
                                    ×
                                </button>
                            </div>
                        </div>
                        <div className="agent-card-subtitle">{agent.departmentLabel}</div>
                        <div className="agent-card-activity">
                            <span className="agent-card-activity-line">
                                {agent.recentRunLabel} / {translateDelimitedLabel(agent.recentReviewLabel, language)}
                            </span>
                            <span className="agent-card-activity-line">{translateAgeLabel(agent.recentAgeLabel, language)}</span>
                        </div>
                        <div className="agent-card-grid">
                            <div className="agent-card-cell">
                                <span className="agent-card-key">{copy.throughput}</span>
                                <strong className="agent-card-value">{agent.throughput.toFixed(0)}</strong>
                            </div>
                            <div className="agent-card-cell">
                                <span className="agent-card-key">{copy.workflows}</span>
                                <strong className="agent-card-value">{agent.workflowCount}</strong>
                            </div>
                            <div className="agent-card-cell">
                                <span className="agent-card-key">{copy.quality}</span>
                                <strong className="agent-card-value">{qualityRate}</strong>
                            </div>
                            <div className="agent-card-cell">
                                <span className="agent-card-key">{copy.evidence}</span>
                                <strong className="agent-card-value">{evidenceRate}</strong>
                            </div>
                        </div>
                    </div>
                </Html>
            )}
        </group>
    )
})

export default Character
