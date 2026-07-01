/**
 * Predefined test scenarios for the Test Console Tab.
 * Source of truth for UI runner. The JSON files in tests/scenarios/
 * are the canonical spec (for docs / future backend test harness).
 * Keep in sync manually when editing.
 */

export interface SeedMemory {
  content: string
  name?: string
  domain?: string[] | string
  importance?: number
  custom_scores?: Record<string, number>
  tags?: string[]
  valence?: number
  arousal?: number
}

export interface TestStep {
  action: 'breath' | 'wander' | 'sleep' | 'ingest' | 'recall' | 'trace'
  // Common
  query?: string
  domain?: string | string[]
  top_k?: number
  use_context?: boolean
  // Ingest specific
  content?: string
  source_url?: string
  // Wander / Sleep
  force_noise?: boolean
  dry_run?: boolean
  // Expectation
  expect_hit?: string[]          // for breath: phrases that should appear in hit content (not name-only)
  expect_content?: string[]      // alias for expect_hit — match content/preview only
  expect?: string                // free-form for wander/sleep etc.
  [key: string]: any
}

export interface Scenario {
  id: string
  name: string
  description: string
  seed_memories: SeedMemory[]
  test_steps: TestStep[]
}

export const scenarios: Scenario[] = [
  {
    id: "01",
    name: "基础检索唤起",
    description: "存入3条记忆后，检索相关内容能否正确命中",
    seed_memories: [
      { content: "今天和朋友聊了很久关于AI的未来", name: "AI对话", domain: ["AI"] },
      { content: "做了一个很奇怪的梦，梦到在海边", name: "海边的梦", domain: ["生活"] },
      { content: "读了一篇关于量子计算的文章，很受启发", name: "量子计算", domain: ["技术"] }
    ],
    test_steps: [
      { action: "breath", query: "AI 技术", expect_hit: ["AI对话", "量子计算"] },
      { action: "breath", query: "梦", expect_hit: ["海边的梦"] }
    ]
  },
  {
    id: "02",
    name: "向量漫游",
    description: "存入多条记忆后，wander 能否返回有意义的结果",
    seed_memories: [
      { content: "喜欢在雨天听爵士乐", name: "雨天爵士", domain: ["音乐"], custom_scores: { interest: 0.9 } },
      { content: "最近在研究古希腊哲学", name: "希腊哲学", domain: ["哲学"], custom_scores: { interest: 0.8 } },
      { content: "学会了做一道新菜", name: "新菜谱", domain: ["生活"], custom_scores: { interest: 0.6 } }
    ],
    test_steps: [
      { action: "wander", expect: "有结果或空结果均可（种子可能未 idle）" }
    ]
  },
  {
    id: "03",
    name: "知识审核流程",
    description: "外部知识通过 ingest 写入后可被检索",
    seed_memories: [],
    test_steps: [
      { action: "ingest", content: "2026年量子计算取得重大突破", domain: "news" },
      { action: "breath", query: "量子", domain: "news", expect_hit: ["量子计算", "重大突破"] }
    ]
  }
]

export function getScenarioById(id: string): Scenario | undefined {
  return scenarios.find(s => s.id === id)
}
