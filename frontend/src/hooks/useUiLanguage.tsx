import type { ReactNode } from 'react'
import { createContext, useContext, useEffect, useMemo, useState } from 'react'
import { normalizeUiLanguage, type UiLanguage } from '../utils/uiCopy'

interface UiLanguageContextValue {
    language: UiLanguage
    setLanguage: (language: UiLanguage) => void
    toggleLanguage: () => void
}

const STORAGE_KEY = 'opentower.ui.language'

const UiLanguageContext = createContext<UiLanguageContextValue | null>(null)

export function useCreateUiLanguageState(): UiLanguageContextValue {
    const [language, setLanguage] = useState<UiLanguage>(() => {
        if (typeof window === 'undefined') {
            return 'zh'
        }
        return normalizeUiLanguage(window.localStorage.getItem(STORAGE_KEY))
    })

    useEffect(() => {
        document.documentElement.lang = language === 'zh' ? 'zh-CN' : 'en'
        document.documentElement.dataset.uiLanguage = language
        window.localStorage.setItem(STORAGE_KEY, language)
    }, [language])

    return useMemo(() => ({
        language,
        setLanguage,
        toggleLanguage: () => setLanguage((current) => current === 'zh' ? 'en' : 'zh'),
    }), [language])
}

export function UiLanguageProvider({
    children,
    value,
}: {
    children: ReactNode
    value: UiLanguageContextValue
}) {
    return <UiLanguageContext.Provider value={value}>{children}</UiLanguageContext.Provider>
}

export function useUiLanguage() {
    const value = useContext(UiLanguageContext)
    if (!value) {
        throw new Error('useUiLanguage must be used within UiLanguageProvider')
    }
    return value
}
