# ============================================================
# Module: Memory Import Engine (import_memory.py)
# 模块：历史记忆导入引擎
#
# Imports conversation history from various platforms into Reverie.
# 将各平台对话历史导入 Reverie 记忆系统。
#
# Supports: Claude JSON, ChatGPT export, DeepSeek, Markdown, plain text
# 支持格式：Claude JSON、ChatGPT 导出、DeepSeek、Markdown、纯文本
#
# Features:
#   - Chunked processing with resume support
#   - Progress persistence (import_state.json)
#   - Raw preservation mode for special contexts
#   - Post-import frequency pattern detection
#
# Note: per-group style profiles (persona_analyzer) bind to MemoryGroup via
# import_conversation.py; bucket import does not create memory groups.
# ============================================================

import os
import json
import hashlib
import logging
from datetime import datetime
from pathlib import Path

from utils import count_tokens_approx, now_iso

logger = logging.getLogger("reverie.import")


# ============================================================
# Format Parsers — normalize any format to conversation turns
# 格式解析器 — 将任意格式标准化为对话轮次
# ============================================================

def _parse_claude_json(data: dict | list) -> list[dict]:
    """Parse Claude.ai export JSON → [{role, content, timestamp}, ...]"""
    turns = []
    conversations = data if isinstance(data, list) else [data]
    for conv in conversations:
        if not isinstance(conv, dict):
            continue
        messages = conv.get("chat_messages", conv.get("messages", []))
        for msg in messages:
            if not isinstance(msg, dict):
                continue
            content = msg.get("text", msg.get("content", ""))
            if isinstance(content, list):
                content = " ".join(
                    p.get("text", "") for p in content if isinstance(p, dict)
                )
            if not content or not content.strip():
                continue
            role = msg.get("sender", msg.get("role", "user"))
            ts = msg.get("created_at", msg.get("timestamp", ""))
            turns.append({"role": role, "content": content.strip(), "timestamp": ts})
    return turns


def _parse_chatgpt_json(data: list | dict) -> list[dict]:
    """Parse ChatGPT export JSON → [{role, content, timestamp}, ...]"""
    turns = []
    conversations = data if isinstance(data, list) else [data]
    for conv in conversations:
        if not isinstance(conv, dict):
            continue
        mapping = conv.get("mapping", {})
        if mapping:
            # ChatGPT uses a tree structure with mapping
            # Filter out None nodes before sorting
            valid_nodes = [n for n in mapping.values() if isinstance(n, dict)]

            def _node_ts(n):
                msg = n.get("message")
                if not isinstance(msg, dict):
                    return 0
                return msg.get("create_time") or 0

            sorted_nodes = sorted(valid_nodes, key=_node_ts)
            for node in sorted_nodes:
                msg = node.get("message")
                if not msg or not isinstance(msg, dict):
                    continue
                content_obj = msg.get("content", {})
                content_parts = content_obj.get("parts", []) if isinstance(content_obj, dict) else []
                content = " ".join(str(p) for p in content_parts if p)
                if not content.strip():
                    continue
                role = msg.get("author", {}).get("role", "user")
                ts = msg.get("create_time", "")
                if isinstance(ts, (int, float)):
                    ts = datetime.fromtimestamp(ts).isoformat()
                turns.append({"role": role, "content": content.strip(), "timestamp": str(ts)})
        else:
            # Simpler format: list of messages
            messages = conv.get("messages", [])
            for msg in messages:
                if not isinstance(msg, dict):
                    continue
                content = msg.get("content", msg.get("text", ""))
                if isinstance(content, dict):
                    content = " ".join(str(p) for p in content.get("parts", []))
                if not content or not content.strip():
                    continue
                role = msg.get("role", msg.get("author", {}).get("role", "user"))
                ts = msg.get("timestamp", msg.get("create_time", ""))
                turns.append({"role": role, "content": content.strip(), "timestamp": str(ts)})
    return turns


def _parse_markdown(text: str) -> list[dict]:
    """Parse Markdown/plain text → [{role, content, timestamp}, ...]"""
    # Try to detect conversation patterns
    lines = text.split("\n")
    turns = []
    current_role = "user"
    current_content = []

    for line in lines:
        stripped = line.strip()
        # Detect role switches
        if stripped.lower().startswith(("human:", "user:", "你:", "我:")):
            if current_content:
                turns.append({"role": current_role, "content": "\n".join(current_content).strip(), "timestamp": ""})
            current_role = "user"
            content_after = stripped.split(":", 1)[1].strip() if ":" in stripped else ""
            current_content = [content_after] if content_after else []
        elif stripped.lower().startswith(("assistant:", "claude:", "ai:", "gpt:", "bot:", "deepseek:")):
            if current_content:
                turns.append({"role": current_role, "content": "\n".join(current_content).strip(), "timestamp": ""})
            current_role = "assistant"
            content_after = stripped.split(":", 1)[1].strip() if ":" in stripped else ""
            current_content = [content_after] if content_after else []
        else:
            current_content.append(line)

    if current_content:
        content = "\n".join(current_content).strip()
        if content:
            turns.append({"role": current_role, "content": content, "timestamp": ""})

    # If no role patterns detected, treat entire text as one big chunk
    if not turns:
        turns = [{"role": "user", "content": text.strip(), "timestamp": ""}]

    return turns


def detect_and_parse(raw_content: str, filename: str = "") -> list[dict]:
    """
    Auto-detect format and parse to normalized turns.
    自动检测格式并解析为标准化的对话轮次。
    """
    ext = Path(filename).suffix.lower() if filename else ""

    # Try JSON first
    if ext in (".json", "") or raw_content.strip().startswith(("{", "[")):
        try:
            data = json.loads(raw_content)
            # Detect Claude vs ChatGPT format
            if isinstance(data, list):
                sample = data[0] if data else {}
            else:
                sample = data

            if isinstance(sample, dict):
                if "chat_messages" in sample:
                    return _parse_claude_json(data)
                if "mapping" in sample:
                    return _parse_chatgpt_json(data)
                if "messages" in sample:
                    # Could be either — try ChatGPT first, fall back to Claude
                    msgs = sample["messages"]
                    if msgs and isinstance(msgs[0], dict) and "content" in msgs[0]:
                        if isinstance(msgs[0]["content"], dict):
                            return _parse_chatgpt_json(data)
                    return _parse_claude_json(data)
                # Single conversation object with role/content messages
                if "role" in sample and "content" in sample:
                    return _parse_claude_json(data)
        except (json.JSONDecodeError, KeyError, IndexError, AttributeError, TypeError):
            pass

    # Fall back to markdown/text
    return _parse_markdown(raw_content)


# ============================================================
# Chunking — split turns into ~10k token windows
# 分窗 — 按对话轮次边界切为 ~10k token 窗口
# ============================================================

def chunk_turns(turns: list[dict], target_tokens: int = 10000) -> list[dict]:
    """
    Group conversation turns into chunks of ~target_tokens.
    Returns list of {content, timestamp_start, timestamp_end, turn_count}.
    按对话轮次边界将对话分为 ~target_tokens 大小的窗口。
    """
    chunks = []
    current_lines = []
    current_tokens = 0
    first_ts = ""
    last_ts = ""
    turn_count = 0

    for turn in turns:
        role_label = "用户" if turn["role"] in ("user", "human") else "AI"
        line = f"[{role_label}] {turn['content']}"
        line_tokens = count_tokens_approx(line)

        # If single turn exceeds target, split it
        if line_tokens > target_tokens * 1.5:
            # Flush current
            if current_lines:
                chunks.append({
                    "content": "\n".join(current_lines),
                    "timestamp_start": first_ts,
                    "timestamp_end": last_ts,
                    "turn_count": turn_count,
                })
                current_lines = []
                current_tokens = 0
                turn_count = 0
                first_ts = ""

            # Add oversized turn as its own chunk
            chunks.append({
                "content": line,
                "timestamp_start": turn.get("timestamp", ""),
                "timestamp_end": turn.get("timestamp", ""),
                "turn_count": 1,
            })
            continue

        if current_tokens + line_tokens > target_tokens and current_lines:
            chunks.append({
                "content": "\n".join(current_lines),
                "timestamp_start": first_ts,
                "timestamp_end": last_ts,
                "turn_count": turn_count,
            })
            current_lines = []
            current_tokens = 0
            turn_count = 0
            first_ts = ""

        if not first_ts:
            first_ts = turn.get("timestamp", "")
        last_ts = turn.get("timestamp", "")
        current_lines.append(line)
        current_tokens += line_tokens
        turn_count += 1

    if current_lines:
        chunks.append({
            "content": "\n".join(current_lines),
            "timestamp_start": first_ts,
            "timestamp_end": last_ts,
            "turn_count": turn_count,
        })

    return chunks


# ============================================================
# Import State — persistent progress tracking
# 导入状态 — 持久化进度追踪
# ============================================================

class ImportState:
    """Manages import progress with file-based persistence."""

    def __init__(self, state_dir: str):
        self.state_file = os.path.join(state_dir, "import_state.json")
        self.data = {
            "source_file": "",
            "source_hash": "",
            "total_chunks": 0,
            "processed": 0,
            "api_calls": 0,
            "memories_created": 0,
            "memories_merged": 0,
            "memories_raw": 0,
            "tech_knowledge_created": 0,
            "discussion_created": 0,
            "errors": [],
            "status": "idle",
            "started_at": "",
            "updated_at": "",
        }

    def load(self) -> bool:
        """Load state from file. Returns True if state exists."""
        if os.path.exists(self.state_file):
            try:
                with open(self.state_file, "r", encoding="utf-8") as f:
                    saved = json.load(f)
                self.data.update(saved)
                return True
            except (json.JSONDecodeError, OSError):
                return False
        return False

    def save(self):
        """Persist state to file."""
        self.data["updated_at"] = now_iso()
        os.makedirs(os.path.dirname(self.state_file), exist_ok=True)
        tmp = self.state_file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.state_file)

    def reset(self, source_file: str, source_hash: str, total_chunks: int):
        """Reset state for a new import."""
        self.data = {
            "source_file": source_file,
            "source_hash": source_hash,
            "total_chunks": total_chunks,
            "processed": 0,
            "api_calls": 0,
            "memories_created": 0,
            "memories_merged": 0,
            "memories_raw": 0,
            "tech_knowledge_created": 0,
            "discussion_created": 0,
            "errors": [],
            "status": "running",
            "started_at": now_iso(),
            "updated_at": now_iso(),
        }

    @property
    def can_resume(self) -> bool:
        return self.data["status"] in ("paused", "running") and self.data["processed"] < self.data["total_chunks"]

    def to_dict(self) -> dict:
        return dict(self.data)


# ============================================================
# Import extraction prompt
# 导入提取提示词
# ============================================================

# ============================================================
# Import extraction prompts — three-channel memory/knowledge extraction
# 导入提取提示词 — 三通道记忆/知识提取
# ============================================================

MEMORY_EXTRACT_PROMPT = """你是一个个人记忆整理专家。从以下对话片段中提取关于用户的个人记忆。

提取规则：
1. 提取用户的事实、偏好、习惯、重要事件、情感时刻
2. 同一话题的零散信息整合为一条记忆
3. 仅提取关于"用户本人"的信息——过滤掉纯技术讨论、代码调试、观点辩论、知识科普
4. 如果对话中有特殊暗号、仪式性行为、关键承诺等，标记 preserve_raw=true
5. 如果内容是用户和AI之间的习惯性互动模式（例如打招呼方式、告别习惯），标记 is_pattern=true
6. 每条记忆不少于20字
7. 总条目数控制在 0~5 个（没有值得记的就返回空数组）
8. 在 content 中对人名、地名、专有名词用 [[双链]] 标记

输出格式（纯 JSON 数组，无其他内容）：
[
  {
    "name": "条目标题（10字以内）",
    "content": "整理后的内容",
    "domain": ["子域"],
    "valence": 0.7,
    "arousal": 0.4,
    "tags": ["核心词1", "核心词2"],
    "importance": 5,
    "preserve_raw": false,
    "is_pattern": false
  }
]

子域可选（选 1 个最匹配的）：
  日常: 饮食 | 穿搭 | 出行 | 居家 | 购物
  人际: 家庭 | 恋爱 | 友谊 | 社交
  成长: 工作 | 学习 | 考试 | 求职
  身心: 健康 | 心理 | 睡眠 | 运动
  兴趣: 游戏 | 影视 | 音乐 | 阅读 | 创作 | 手工
  事务: 财务 | 计划 | 待办
  内心: 情绪 | 回忆 | 梦境 | 自省

importance: 1-10（6+为重要记忆）
valence: 0~1（0=消极, 0.5=中性, 1=积极）
arousal: 0~1（0=平静, 0.5=普通, 1=激动）
preserve_raw: true = 特殊情境/暗号/仪式，保留原文不摘要
is_pattern: true = 反复出现的习惯性行为模式"""


TECH_KNOWLEDGE_PROMPT = """你是一个技术知识归档专家。从以下对话片段中提取可复用的技术知识。

提取规则：
1. 代码片段 — 保留完整关键代码，描述作用和适用场景
2. 调试经验 — 错误现象 + 根因 + 解决步骤
3. 技术决策 — 选型理由、方案对比、权衡取舍
4. 工具技巧 — 命令、配置、快捷操作
5. 架构设计 — 系统设计思路、模块划分、数据流
6. 过滤掉：未完成的思路片段、无上下文的零散代码行、简单的一次性查询
7. 每条知识标注范畴和难度

输出格式（纯 JSON 数组，无其他内容）：
[
  {
    "title": "知识标题（15字内）",
    "content": "整理后的知识内容（保留关键代码片段）",
    "category": "code" | "debug" | "decision" | "tip" | "architecture",
    "language": "python" | "typescript" | "javascript" | "bash" | "sql" | "general" | ...,
    "level": "beginner" | "intermediate" | "advanced",
    "tags": ["标签1", "标签2"],
    "importance": 5,
    "confidence": 0.7
  }
]

category 说明：
  code: 完整可用的代码实现
  debug: 调试排错经验
  decision: 技术选型/方案决策
  tip: 工具命令/配置技巧
  architecture: 系统架构设计

importance: 1-10
confidence: 0~1（对知识正确性的信心，新知识 0.7，多次验证后提高）"""


DISCUSSION_KNOWLEDGE_PROMPT = """你是一个观点讨论整理专家。从以下对话片段中提取有价值的讨论和观点。

提取规则：
1. 明确的主张/论点 — 保留推理链条和论据
2. 不同视角的对比 — 分歧点和共识点
3. 决策背后的价值观 — 为什么这样选而不是那样
4. 辩论中的关键转折 — 什么信息或逻辑改变了立场
5. 方法论洞察 — 思考框架、分析工具、认知模型
6. 过滤掉：纯粹的情绪宣泄、无论证的断言、重复口号、人身攻击
7. 标注立场类型和论证强度

输出格式（纯 JSON 数组，无其他内容）：
[
  {
    "title": "观点标题（15字内）",
    "content": "整理后的观点内容（保留论证链）",
    "category": "claim" | "debate" | "decision_rationale" | "insight" | "framework",
    "stance": "pro" | "con" | "neutral" | "synthesis",
    "argument_strength": "weak" | "moderate" | "strong",
    "tags": ["标签1", "标签2"],
    "importance": 5,
    "confidence": 0.7
  }
]

category 说明：
  claim: 独立主张/观点
  debate: 双方交锋的论点对比
  decision_rationale: 决策背后的理由和价值观
  insight: 方法论层次的洞见
  framework: 可复用的思考框架/分析工具

importance: 1-10
confidence: 0~1（对观点提炼准确性的信心）"""


# ============================================================
# Import Engine — core processing logic
# 导入引擎 — 核心处理逻辑
# ============================================================

class ImportEngine:
    """
    Processes conversation history files into Reverie memory buckets.
    将对话历史文件处理为 Reverie 记忆桶。
    """

    def __init__(self, config: dict, bucket_mgr, dehydrator, embedding_engine=None):
        self.config = config
        self.bucket_mgr = bucket_mgr
        self.dehydrator = dehydrator
        self.embedding_engine = embedding_engine
        self.state = ImportState(config["buckets_dir"])
        self._paused = False
        self._running = False
        self._chunks: list[dict] = []

    @property
    def is_running(self) -> bool:
        return self._running

    def pause(self):
        """Request pause — will stop after current chunk finishes."""
        self._paused = True

    def get_status(self) -> dict:
        """Get current import status."""
        return self.state.to_dict()

    async def start(
        self,
        raw_content: str,
        filename: str = "",
        preserve_raw: bool = False,
        resume: bool = False,
    ) -> dict:
        """
        Start or resume an import.
        开始或恢复导入。
        """
        if self._running:
            return {"error": "Import already running"}

        self._running = True
        self._paused = False

        try:
            source_hash = hashlib.sha256(raw_content.encode()).hexdigest()[:16]

            # Check for resume
            if resume and self.state.load() and self.state.can_resume:
                if self.state.data["source_hash"] == source_hash:
                    logger.info(f"Resuming import from chunk {self.state.data['processed']}/{self.state.data['total_chunks']}")
                    # Re-parse and re-chunk to get the same chunks
                    turns = detect_and_parse(raw_content, filename)
                    self._chunks = chunk_turns(turns)
                    self.state.data["status"] = "running"
                    self.state.save()
                    return await self._process_chunks(preserve_raw)
                else:
                    logger.warning("Source file changed, starting fresh import")

            # Fresh import
            turns = detect_and_parse(raw_content, filename)
            if not turns:
                self._running = False
                return {"error": "No conversation turns found in file"}

            self._chunks = chunk_turns(turns)
            if not self._chunks:
                self._running = False
                return {"error": "No processable chunks after splitting"}

            self.state.reset(filename, source_hash, len(self._chunks))
            self.state.save()

            logger.info(f"Starting import: {len(turns)} turns → {len(self._chunks)} chunks")
            return await self._process_chunks(preserve_raw)

        except Exception as e:
            self.state.data["status"] = "error"
            self.state.data["errors"].append(str(e))
            self.state.save()
            self._running = False
            raise

    async def _process_chunks(self, preserve_raw: bool) -> dict:
        """Process chunks from current position."""
        start_idx = self.state.data["processed"]

        for i in range(start_idx, len(self._chunks)):
            if self._paused:
                self.state.data["status"] = "paused"
                self.state.save()
                self._running = False
                logger.info(f"Import paused at chunk {i}/{len(self._chunks)}")
                return self.state.to_dict()

            chunk = self._chunks[i]
            try:
                await self._process_single_chunk(chunk, preserve_raw)
            except Exception as e:
                err_msg = f"Chunk {i}: {str(e)[:200]}"
                logger.warning(f"Import chunk error: {err_msg}")
                if len(self.state.data["errors"]) < 100:
                    self.state.data["errors"].append(err_msg)

            self.state.data["processed"] = i + 1
            # Save progress every chunk
            self.state.save()

        self.state.data["status"] = "completed"
        self.state.save()
        self._running = False
        logger.info(
            f"Import completed: {self.state.data['memories_created']} memories, "
            f"{self.state.data['memories_merged']} merged, "
            f"{self.state.data['tech_knowledge_created']} tech, "
            f"{self.state.data['discussion_created']} discussions"
        )
        return self.state.to_dict()

    async def _process_single_chunk(self, chunk: dict, preserve_raw: bool):
        """
        Three-channel extraction: personal memories + tech knowledge + discussion knowledge.
        三通道提取：个人记忆 + 技术知识 + 讨论观点。
        Each channel uses its own LLM prompt and stores to its own bucket type.
        """
        content = chunk["content"]
        if not content.strip():
            return
        if not self.dehydrator.api_available:
            return

        # --- Channel 1: Personal memories (existing) ---
        try:
            items = await self._extract_personal_memories(content)
            self.state.data["api_calls"] += 1
        except Exception as e:
            logger.warning(f"Memory extraction failed: {e}")
            self.state.data["api_calls"] += 1
            items = []

        if items:
            for item in items:
                try:
                    should_preserve = preserve_raw or item.get("preserve_raw", False)
                    if should_preserve:
                        bucket_id = await self.bucket_mgr.create(
                            content=item["content"],
                            tags=item.get("tags", []),
                            importance=item.get("importance", 5),
                            domain=item.get("domain", ["未分类"]),
                            valence=item.get("valence", 0.5),
                            arousal=item.get("arousal", 0.3),
                            name=item.get("name"),
                        )
                        if self.embedding_engine:
                            try:
                                await self.embedding_engine.generate_and_store(bucket_id, item["content"])
                            except Exception:
                                pass
                        self.state.data["memories_raw"] += 1
                        self.state.data["memories_created"] += 1
                    else:
                        is_merged = await self._merge_or_create_item(item)
                        if is_merged:
                            self.state.data["memories_merged"] += 1
                        else:
                            self.state.data["memories_created"] += 1
                except Exception as e:
                    logger.warning(f"Failed to store memory: {item.get('name', '?')}: {e}")

        # --- Channel 2: Tech knowledge ---
        try:
            tech_items = await self._extract_tech_knowledge(content)
            self.state.data["api_calls"] += 1
        except Exception as e:
            logger.warning(f"Tech knowledge extraction failed: {e}")
            self.state.data["api_calls"] += 1
            tech_items = []

        if tech_items:
            for item in tech_items:
                try:
                    await self._store_knowledge_item(item, domain_label="tech")
                    self.state.data["tech_knowledge_created"] += 1
                except Exception as e:
                    logger.warning(f"Failed to store tech knowledge: {item.get('title', '?')}: {e}")

        # --- Channel 3: Discussion knowledge ---
        try:
            discussion_items = await self._extract_discussion_knowledge(content)
            self.state.data["api_calls"] += 1
        except Exception as e:
            logger.warning(f"Discussion extraction failed: {e}")
            self.state.data["api_calls"] += 1
            discussion_items = []

        if discussion_items:
            for item in discussion_items:
                try:
                    await self._store_knowledge_item(item, domain_label="discussion")
                    self.state.data["discussion_created"] += 1
                except Exception as e:
                    logger.warning(f"Failed to store discussion: {item.get('title', '?')}: {e}")

    async def _extract_personal_memories(self, chunk_content: str) -> list[dict]:
        """Channel 1: Extract personal memories about the user."""
        response = await self.dehydrator.client.chat.completions.create(
            model=self.dehydrator.model,
            messages=[
                {"role": "system", "content": MEMORY_EXTRACT_PROMPT},
                {"role": "user", "content": chunk_content[:12000]},
            ],
            max_tokens=2048,
            temperature=0.0,
        )
        if not response.choices:
            return []
        raw = response.choices[0].message.content or ""
        if not raw.strip():
            return []
        return self._parse_memory_extraction(raw)

    async def _extract_tech_knowledge(self, chunk_content: str) -> list[dict]:
        """Channel 2: Extract reusable tech knowledge."""
        response = await self.dehydrator.client.chat.completions.create(
            model=self.dehydrator.model,
            messages=[
                {"role": "system", "content": TECH_KNOWLEDGE_PROMPT},
                {"role": "user", "content": chunk_content[:12000]},
            ],
            max_tokens=2048,
            temperature=0.0,
        )
        if not response.choices:
            return []
        raw = response.choices[0].message.content or ""
        if not raw.strip():
            return []
        return self._parse_knowledge_extraction(raw)

    async def _extract_discussion_knowledge(self, chunk_content: str) -> list[dict]:
        """Channel 3: Extract discussion insights and viewpoints."""
        response = await self.dehydrator.client.chat.completions.create(
            model=self.dehydrator.model,
            messages=[
                {"role": "system", "content": DISCUSSION_KNOWLEDGE_PROMPT},
                {"role": "user", "content": chunk_content[:12000]},
            ],
            max_tokens=2048,
            temperature=0.0,
        )
        if not response.choices:
            return []
        raw = response.choices[0].message.content or ""
        if not raw.strip():
            return []
        return self._parse_knowledge_extraction(raw)

    @staticmethod
    def _parse_memory_extraction(raw: str) -> list[dict]:
        """Parse personal memory extraction result."""
        try:
            cleaned = raw.strip()
            if cleaned.startswith("```"):
                cleaned = cleaned.split("\n", 1)[-1].rsplit("```", 1)[0]
            items = json.loads(cleaned)
        except (json.JSONDecodeError, IndexError, ValueError):
            logger.warning(f"Memory extraction JSON parse failed: {raw[:200]}")
            return []

        if not isinstance(items, list):
            return []

        validated = []
        for item in items:
            if not isinstance(item, dict) or not item.get("content"):
                continue
            try:
                importance = max(1, min(10, int(item.get("importance", 5))))
            except (ValueError, TypeError):
                importance = 5
            try:
                valence = max(0.0, min(1.0, float(item.get("valence", 0.5))))
                arousal = max(0.0, min(1.0, float(item.get("arousal", 0.3))))
            except (ValueError, TypeError):
                valence, arousal = 0.5, 0.3

            validated.append({
                "name": str(item.get("name", ""))[:20],
                "content": str(item["content"]),
                "domain": item.get("domain", ["未分类"])[:3],
                "valence": valence,
                "arousal": arousal,
                "tags": [str(t) for t in item.get("tags", [])][:10],
                "importance": importance,
                "preserve_raw": bool(item.get("preserve_raw", False)),
                "is_pattern": bool(item.get("is_pattern", False)),
            })

        return validated

    @staticmethod
    def _parse_knowledge_extraction(raw: str) -> list[dict]:
        """Parse tech/discussion knowledge extraction result. Shared format."""
        try:
            cleaned = raw.strip()
            if cleaned.startswith("```"):
                cleaned = cleaned.split("\n", 1)[-1].rsplit("```", 1)[0]
            items = json.loads(cleaned)
        except (json.JSONDecodeError, IndexError, ValueError):
            logger.warning(f"Knowledge extraction JSON parse failed: {raw[:200]}")
            return []

        if not isinstance(items, list):
            return []

        validated = []
        for item in items:
            if not isinstance(item, dict) or not item.get("content"):
                continue
            try:
                importance = max(1, min(10, int(item.get("importance", 5))))
            except (ValueError, TypeError):
                importance = 5
            try:
                confidence = max(0.0, min(1.0, float(item.get("confidence", 0.7))))
            except (ValueError, TypeError):
                confidence = 0.7

            validated.append({
                "title": str(item.get("title", ""))[:30],
                "content": str(item["content"]),
                "category": str(item.get("category", "general"))[:30],
                "tags": [str(t) for t in item.get("tags", [])][:10],
                "importance": importance,
                "confidence": confidence,
                # Tech-specific
                "language": str(item.get("language", "general"))[:20],
                "level": str(item.get("level", "intermediate"))[:15],
                # Discussion-specific
                "stance": str(item.get("stance", "neutral"))[:15],
                "argument_strength": str(item.get("argument_strength", "moderate"))[:15],
            })

        return validated

    async def _store_knowledge_item(self, item: dict, domain_label: str):
        """Store a knowledge item into buckets/knowledge/{domain_label}/."""
        extra_meta = {
            "category": item.get("category", "general"),
            "confidence": item.get("confidence", 0.7),
            "retrieval_count": 0,
            "feedback_score": 0.0,
            "version": 1,
        }
        if "language" in item and item["language"] and item["language"] != "general":
            extra_meta["language"] = item["language"]
            extra_meta["level"] = item.get("level", "intermediate")
        if "stance" in item and item["stance"]:
            extra_meta["stance"] = item["stance"]
            extra_meta["argument_strength"] = item.get("argument_strength", "moderate")

        # Search for existing similar knowledge to merge rather than duplicate
        try:
            existing = await self.bucket_mgr.search(
                item["content"], limit=1, domain_filter=[domain_label]
            )
        except Exception:
            existing = []

        if existing and existing[0].get("score", 0) > 80:
            bucket = existing[0]
            old_conf = float(bucket["metadata"].get("confidence", 0.7))
            new_conf = float(item.get("confidence", 0.7))
            merged_conf = round((old_conf * 0.6 + new_conf * 0.4), 2)

            updated_content = bucket["content"]
            if len(item["content"]) > len(bucket["content"]) * 0.5:
                # New info is substantially different, merge with LLM
                try:
                    updated_content = await self.dehydrator.merge(bucket["content"], item["content"])
                    self.state.data["api_calls"] += 1
                    extra_meta["version"] = int(bucket["metadata"].get("version", 1)) + 1
                except Exception:
                    pass

            await self.bucket_mgr.update(
                bucket["id"],
                content=updated_content,
                tags=list(set(bucket["metadata"].get("tags", []) + item.get("tags", []))),
                importance=max(bucket["metadata"].get("importance", 5), item.get("importance", 5)),
                custom_scores={"confidence": merged_conf},
            )
            return

        # Create new knowledge bucket
        bucket_id = await self.bucket_mgr.create(
            content=item["content"],
            name=item.get("title"),
            domain=[domain_label],
            tags=item.get("tags", []),
            importance=item.get("importance", 5),
            bucket_type="knowledge",
            custom_scores={"confidence": item.get("confidence", 0.7)},
        )
        if self.embedding_engine:
            try:
                await self.embedding_engine.generate_and_store(bucket_id, item["content"])
            except Exception:
                pass

    async def detect_patterns(self) -> list[dict]:
        """
        Post-import: detect high-frequency patterns via embedding clustering.
        导入后：通过 embedding 聚类检测高频模式。
        Returns list of {pattern_content, count, bucket_ids, suggested_action}.
        """
        if not self.embedding_engine:
            return []

        all_buckets = await self.bucket_mgr.list_all(include_archive=False)
        dynamic_buckets = [
            b for b in all_buckets
            if b["metadata"].get("type") == "dynamic"
            and not b["metadata"].get("pinned")
            and not b["metadata"].get("resolved")
        ]

        if len(dynamic_buckets) < 5:
            return []

        # Get embeddings
        embeddings = {}
        for b in dynamic_buckets:
            emb = await self.embedding_engine.get_embedding(b["id"])
            if emb is not None:
                embeddings[b["id"]] = emb

        if len(embeddings) < 5:
            return []

        # Find clusters: group by pairwise similarity > 0.7
        import numpy as np
        ids = list(embeddings.keys())
        clusters: dict[str, list[str]] = {}
        visited = set()

        for i, id_a in enumerate(ids):
            if id_a in visited:
                continue
            cluster = [id_a]
            visited.add(id_a)
            emb_a = np.array(embeddings[id_a])
            norm_a = np.linalg.norm(emb_a)
            if norm_a == 0:
                continue

            for j in range(i + 1, len(ids)):
                id_b = ids[j]
                if id_b in visited:
                    continue
                emb_b = np.array(embeddings[id_b])
                norm_b = np.linalg.norm(emb_b)
                if norm_b == 0:
                    continue
                sim = float(np.dot(emb_a, emb_b) / (norm_a * norm_b))
                if sim > 0.7:
                    cluster.append(id_b)
                    visited.add(id_b)

            if len(cluster) >= 3:
                clusters[id_a] = cluster

        # Format results
        patterns = []
        for lead_id, cluster_ids in clusters.items():
            lead_bucket = next((b for b in dynamic_buckets if b["id"] == lead_id), None)
            if not lead_bucket:
                continue
            patterns.append({
                "pattern_content": lead_bucket["content"][:200],
                "pattern_name": lead_bucket["metadata"].get("name", lead_id),
                "count": len(cluster_ids),
                "bucket_ids": cluster_ids,
                "suggested_action": "pin" if len(cluster_ids) >= 5 else "review",
            })

        patterns.sort(key=lambda p: p["count"], reverse=True)
        return patterns[:20]
