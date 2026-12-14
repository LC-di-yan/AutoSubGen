"""字幕翻译 - 基于 AI Chat API 的文本翻译"""

import re

from openai import OpenAI

# 语言代码 → 中文名称映射
LANG_NAMES = {
    "en": "英文", "zh": "中文", "ja": "日文", "ko": "韩文",
    "fr": "法文", "de": "德文", "es": "西班牙文", "pt": "葡萄牙文",
    "ru": "俄文", "ar": "阿拉伯文", "th": "泰文", "vi": "越南文",
    "it": "意大利文", "nl": "荷兰文", "pl": "波兰文", "tr": "土耳其文",
}


class Translator:
    """
    基于 AI Chat API 的字幕翻译

    使用 OpenAI 兼容的 Chat 接口（默认 DeepSeek）批量翻译字幕文本。
    """

    _MAX_BATCH_LINES = 32
    _MAX_BATCH_BYTES = 4000

    def __init__(self, api_key: str | None = None, base_url: str | None = None,
                 model: str | None = None):
        from settings import Config

        key = api_key or Config.TRANSLATE_API_KEY
        endpoint = base_url or Config.TRANSLATE_BASE_URL
        self.model = model or Config.TRANSLATE_MODEL
        if not key or not endpoint or not self.model:
            raise ValueError("请配置翻译专用的 TRANSLATE_API_KEY、TRANSLATE_BASE_URL 和 TRANSLATE_MODEL")
        self.client = OpenAI(api_key=key, base_url=endpoint)

    def translate(
        self,
        texts: list[str],
        target_lang: str,
        source_lang: str = "",
    ) -> list[str]:
        """
        批量翻译字幕文本

        Args:
            texts:       待翻译的文本列表
            target_lang: 目标语言代码 (如 "en", "zh", "ja")
            source_lang: 源语言代码 (可选，帮助提升质量)

        Returns:
            翻译后的文本列表，顺序与输入一致
        """
        if not texts:
            return []

        target_name = LANG_NAMES.get(target_lang, target_lang)
        source_hint = f"从{source_lang} " if source_lang else ""

        system_prompt = (
            f"你是一个专业的字幕翻译助手。请将以下字幕文本{source_hint}"
            f"翻译成{target_name}。\n"
            "要求：\n"
            "- 保持每条字幕的编号不变\n"
            "- 只返回翻译结果，不要额外解释\n"
            "- 每条结果一行，格式为: 编号. 翻译\n"
            "- 保持口语化、自然流畅"
        )

        translated = []
        for batch in self._batches(texts):
            numbered = "\n".join(f"{i}. {t}" for i, t in enumerate(batch, 1))
            translated.extend(self._translate_batch(numbered, system_prompt, len(batch)))
        return translated

    @classmethod
    def _batches(cls, texts: list[str]) -> list[list[str]]:
        """先校验所有输入，再发出首个可能计费的请求。"""
        batches: list[list[str]] = []
        current: list[str] = []
        size = 0
        for i, text in enumerate(texts, 1):
            line = " ".join(text.splitlines()).strip()
            if not line:
                raise ValueError(f"字幕第 {i} 条为空，无法翻译")
            # 预留编号、标点和换行的字节数。
            line_size = len(line.encode("utf-8")) + len(str(cls._MAX_BATCH_LINES)) + 3
            if line_size > cls._MAX_BATCH_BYTES:
                raise ValueError(f"字幕第 {i} 条过长，超过单批翻译上限，请先拆分")
            if len(current) >= cls._MAX_BATCH_LINES or size + line_size > cls._MAX_BATCH_BYTES:
                batches.append(current)
                current = []
                size = 0
            current.append(line)
            size += line_size
        if current:
            batches.append(current)
        return batches

    def _translate_batch(self, numbered: str, system_prompt: str, count: int) -> list[str]:
        try:
            resp = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": numbered},
                ],
                temperature=0.3,
                max_tokens=4096,
            )
        except Exception as e:
            # 服务端错误正文可能含凭据片段，不将原文带入用户可见的任务状态。
            raise RuntimeError(f"翻译 API 调用失败（{type(e).__name__}）") from e

        choice = resp.choices[0] if resp.choices else None
        content = choice.message.content if choice else None
        if not content or not (raw := content.strip()):
            raise RuntimeError("翻译 API 未返回译文")
        if choice is not None and choice.finish_reason != "stop":
            raise RuntimeError(f"翻译 API 未完整返回（{choice.finish_reason}）")
        return self._parse_response(raw, count)

    def _parse_response(self, raw: str, expected_count: int) -> list[str]:
        """解析 API 返回的编号文本为列表"""
        results: dict[int, str] = {}
        for line in raw.splitlines():
            line = line.strip()
            if not line:
                continue
            match = re.fullmatch(r"([1-9][0-9]{0,3})[.、)]\s*(\S.*)", line)
            if not match:
                raise RuntimeError("翻译结果含未编号的行或空译文")
            index = int(match[1])
            if index > expected_count or index in results:
                raise RuntimeError(f"翻译结果含越界或重复编号 {index}")
            results[index] = match[2]
        if len(results) != expected_count:
            raise RuntimeError(f"翻译结果缺少字幕：预期 {expected_count} 条，收到 {len(results)} 条")
        return [results[i] for i in range(1, expected_count + 1)]
