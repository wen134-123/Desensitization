# -*- coding: utf-8 -*-
"""
可插拔本地 NER 后端

  - onnx : onnxruntime + tokenizers，模型随安装包内置，CPU 可跑
  - jieba: 内置词性标注兜底

模型目录约定（models/ner/）：
    model.onnx      导出的 NER 模型
    tokenizer.json  HuggingFace fast tokenizer（含 offset 映射）
    labels.json     标签顺序，如 ["O", "B-COMPANY", "I-COMPANY", ...]

模型查找顺序：
    1. 用户目录（首次从安装包解压后永久离线使用）
    2. 安装包内置资源（PyInstaller _MEIPASS 或源码目录）

环境变量：
    REDACT_NER_BACKEND=onnx|jieba|auto   强制指定后端（默认 auto）
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import sys
import threading
import time
from pathlib import Path
from typing import Optional

import ner_filters  # 误报过滤层：模型输出后做规则校验，挡"周末→人名"类误报
from redactor import CATEGORIES

MODEL_SUBDIR = Path("models") / "ner"
MODEL_META_FILE = "model_meta.json"
MODEL_FILES = ("model.onnx", "tokenizer.json", "labels.json", MODEL_META_FILE)
MAX_TOKENS = 510
CHUNK_CHARS = 320
LOGGER = logging.getLogger(__name__)

# 通用标签映射：同时兼容 MSRA（NR/NT/NS）、BIO（PER/ORG/LOC）与 HanLP（PERSON/ORGANIZATION/LOCATION）
LABEL_MAP = {
    "PER": "PERSON", "PERSON": "PERSON", "NR": "PERSON",
    "ORG": "COMPANY", "COMPANY": "COMPANY", "NT": "COMPANY",
    "ORGANIZATION": "COMPANY",
    "LOC": "ADDRESS", "ADDRESS": "ADDRESS", "NS": "ADDRESS",
    "LOCATION": "ADDRESS",
}
# 30 类新标签使用原类别 key；同时保留上面的旧模型别名，实现新旧模型兼容
LABEL_MAP.update({category: category for category in CATEGORIES})


# =====================================================================
# 路径
# =====================================================================
def _resource_dir() -> Path:
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))


def _bundled_model_dir() -> Path:
    return _resource_dir() / MODEL_SUBDIR


def _user_model_dir() -> Path:
    try:
        from licensing import user_data_dir

        return _select_user_model_dir(user_data_dir() / MODEL_SUBDIR)
    except Exception:
        if sys.platform == "darwin":
            base = Path.home() / "Library" / "Application Support" / "BidRedact"
        elif os.name == "nt":
            base = Path(os.environ.get("APPDATA", Path.home())) / "BidRedact"
        else:
            base = Path.home() / ".local" / "share" / "bidredact"
        return _select_user_model_dir(base / MODEL_SUBDIR)


def _select_user_model_dir(model_dir: Path) -> Path:
    candidates = [model_dir] + list(model_dir.glob("v*"))
    valid = [path for path in candidates if _has_model(path)]
    return max(valid, key=_model_mtime) if valid else model_dir


def _has_model(path: Path) -> bool:
    return path.is_dir() and all((path / name).is_file() for name in MODEL_FILES)


def _model_mtime(path: Path) -> float:
    """按模型文件修改时间判断新旧；发版版本号后缀是随机数，不能用于比较大小。"""
    try:
        return max((path / name).stat().st_mtime for name in ("model.onnx", MODEL_META_FILE))
    except OSError:
        return 0.0


def _model_version_name(path: Path) -> str:
    try:
        meta = json.loads((path / MODEL_META_FILE).read_text(encoding="utf-8"))
        name = str(meta.get("version", "")).strip()
        name = re.sub(r"^v", "", name, flags=re.IGNORECASE)
        return name if name else "0"
    except (OSError, ValueError):
        return "0"


def ensure_model() -> Optional[Path]:
    """返回可用模型目录；模型更新时写入独立版本目录，避免破坏旧模型。
    BIDREACT_NER_MODEL_DIR 可临时指定模型目录，用于训练产物浏览器预览。"""
    override = os.environ.get("BIDREACT_NER_MODEL_DIR", "").strip()
    if override:
        override_dir = Path(override).expanduser()
        if _has_model(override_dir):
            return override_dir
    user_dir = _user_model_dir()
    bundled = _bundled_model_dir()
    if _has_model(user_dir) and not _has_model(bundled):
        return user_dir
    if _has_model(user_dir) and _has_model(bundled) and _model_mtime(bundled) <= _model_mtime(user_dir):
        return user_dir
    if not _has_model(bundled):
        return None
    version_root = user_dir if user_dir.name == MODEL_SUBDIR.name else user_dir.parent
    target_dir = version_root / f"v{_model_version_name(bundled)}"
    if _has_model(target_dir):
        return target_dir
    try:
        user_dir.parent.mkdir(parents=True, exist_ok=True)
        if target_dir != user_dir:
            shutil.copytree(bundled, target_dir)
            return target_dir
        if user_dir.exists():
            shutil.rmtree(user_dir, ignore_errors=True)
        shutil.copytree(bundled, user_dir)
        return user_dir
    except OSError:
        return bundled


# =====================================================================
# 后端实现
# =====================================================================
class JiebaNer:
    name = "jieba"

    @staticmethod
    def available() -> bool:
        import importlib.util

        return importlib.util.find_spec("jieba") is not None

    def detect(self, text: str) -> list[dict]:
        try:
            import jieba
            import jieba.posseg as pseg
        except Exception:
            return []
        jieba.setLogLevel(20)
        hits: list[dict] = []
        cursor = 0
        for word, flag in pseg.cut(text):
            idx = text.find(word, cursor)
            if idx < 0:
                continue
            cursor = idx + len(word)
            if flag == "nr":
                hits.append({"start": idx, "end": cursor, "category": "PERSON", "text": word})
            elif flag == "nt":
                hits.append({"start": idx, "end": cursor, "category": "COMPANY", "text": word})
            elif flag == "ns":
                hits.append({"start": idx, "end": cursor, "category": "ADDRESS", "text": word})
        return hits


class OnnxNer:
    name = "onnx"

    def __init__(self, model_dir: Path):
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        self._np = np
        self.model_dir = model_dir
        self.session = ort.InferenceSession(
            str(model_dir / "model.onnx"), providers=["CPUExecutionProvider"])
        self.input_names = {item.name for item in self.session.get_inputs()}
        self.tokenizer = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
        self.tokenizer.no_padding()
        self.tokenizer.enable_truncation(max_length=MAX_TOKENS)
        self.labels = json.loads((model_dir / "labels.json").read_text(encoding="utf-8"))

    @staticmethod
    def available() -> bool:
        import importlib.util

        if importlib.util.find_spec("onnxruntime") is None:
            return False
        if importlib.util.find_spec("tokenizers") is None:
            return False
        return _has_model(_user_model_dir()) or _has_model(_bundled_model_dir())

    def detect(self, text: str) -> list[dict]:
        hits: list[dict] = []
        for chunk, base in _chunks(text):
            hits.extend(self._detect_chunk(chunk, base))
        return hits

    def _detect_chunk(self, chunk: str, base: int) -> list[dict]:
        np = self._np
        encoding = self.tokenizer.encode(chunk)
        ids = list(encoding.ids)
        if not ids:
            return []
        offsets = list(encoding.offsets)
        feeds = {"input_ids": np.array([ids], dtype=np.int64)}
        if "attention_mask" in self.input_names:
            mask = list(getattr(encoding, "attention_mask", [1] * len(ids)))
            feeds["attention_mask"] = np.array([mask], dtype=np.int64)
        if "token_type_ids" in self.input_names:
            feeds["token_type_ids"] = np.zeros((1, len(ids)), dtype=np.int64)

        outputs = self.session.run(None, feeds)
        logits = outputs[0]
        if logits.ndim == 3:
            logits = logits[0]

        # 模型可能在内部去掉了 [CLS]/[SEP]，导致 logits 比 token 少 2 个
        if logits.shape[0] == len(ids) - 2:
            offsets = offsets[1:-1]
        elif logits.shape[0] != len(ids):
            return []

        gold = [self.labels[int(idx)] if 0 <= int(idx) < len(self.labels) else "O"
                for idx in logits.argmax(axis=-1)]
        return _decode(gold, offsets, chunk, base)


class _Unavailable:
    name = "none"

    def detect(self, _text: str) -> list[dict]:
        return []


# =====================================================================
# 内部工具
# =====================================================================
def _chunks(text: str) -> list[tuple[str, int]]:
    """按句子边界切块，避免长段落被 tokenizer 截断丢失实体。"""
    parts: list[tuple[str, int]] = []
    start = 0
    length = len(text)
    while start < length:
        end = min(start + CHUNK_CHARS, length)
        if end < length:
            cut = max(text.rfind(p, start, end) for p in "。！？；\n")
            if cut > start + CHUNK_CHARS // 3:
                end = cut + 1
        parts.append((text[start:end], start))
        start = end
    return parts or [(text, 0)]


def _decode(labels: list[str], offsets: list[tuple[int, int]],
            chunk: str, base: int) -> list[dict]:
    """解码实体标签，同时兼容 BIO 和 BMESO 两种标注体系。

    BIO:   B-X I-X I-X → 一个实体
    BMESO: B-X M-X E-X → 一个实体；S-X → 单字实体
    """
    hits: list[dict] = []
    current: Optional[dict] = None

    def close() -> None:
        nonlocal current
        if current and current["end"] > current["start"]:
            current["text"] = chunk[current["start"] - base:current["end"] - base]
            hits.append(current)
        current = None

    for label, (start, end) in zip(labels, offsets):
        if end <= start:
            continue
        prefix, _, kind = label.partition("-")
        category = LABEL_MAP.get(kind.upper() or prefix.upper())
        tag = prefix.upper()

        if category and tag in ("B", "S"):
            close()
            current = {"start": start + base, "end": end + base, "category": category}
            if tag == "S":
                close()
        elif category and tag in ("I", "M") and current and current["category"] == category:
            # 中间部分，延续实体
            current["end"] = end + base
        elif category and tag == "E" and current and current["category"] == category:
            # 结束部分，延续后关闭
            current["end"] = end + base
            close()
        elif category and tag in ("I", "M", "E") and not current:
            # 没有开头但出现了中间/结束标记，容错处理
            current = {"start": start + base, "end": end + base, "category": category}
            if tag == "E":
                close()
        else:
            close()
    close()
    return _merge_adjacent(hits)


def _merge_adjacent(hits: list[dict]) -> list[dict]:
    """合并直接相邻的同类型实体。

    NER 模型有时会把一个长实体拆成多段（如公司名尾部被拆开），
    这里把首尾相接、类别相同的实体合并。
    """
    if not hits:
        return hits
    merged = [hits[0]]
    for hit in hits[1:]:
        prev = merged[-1]
        if prev["category"] == hit["category"] and prev["end"] == hit["start"]:
            prev["end"] = hit["end"]
            prev["text"] = prev.get("text", "") + hit.get("text", "")
        else:
            merged.append(hit)
    return merged


# =====================================================================
# 对外接口
# =====================================================================
_BACKEND = None
_BACKEND_LOADED = False
_BACKEND_SIGNATURE: Optional[tuple[str, float]] = None
_BACKEND_LOCK = threading.Lock()
_LAST_MODEL_CHECK = 0.0
# 发版替换模型后，进程内的旧 ONNX 会话需要自动让位，按秒级节流检查文件变化
MODEL_CHECK_INTERVAL = 3.0


def _preferred() -> str:
    return (os.environ.get("REDACT_NER_BACKEND") or "auto").strip().lower()


def _current_signature() -> Optional[tuple[str, float]]:
    model_dir = ensure_model()
    if not model_dir:
        return None
    return str(model_dir), _model_mtime(model_dir)


def _signature_differs() -> bool:
    return _current_signature() != _BACKEND_SIGNATURE


def _signature_changed() -> bool:
    """模型文件被发版流程替换时，重新加载后端，浏览器端无需重启服务。"""
    global _LAST_MODEL_CHECK
    now = time.monotonic()
    if now - _LAST_MODEL_CHECK < MODEL_CHECK_INTERVAL:
        return False
    _LAST_MODEL_CHECK = now
    return _signature_differs()


def _create_backend():
    preferred = _preferred()
    if preferred != "jieba" and OnnxNer.available():
        model_dir = ensure_model()
        if model_dir:
            try:
                return OnnxNer(model_dir)
            except Exception:
                LOGGER.exception("加载 ONNX 模型失败：%s", model_dir)
    if preferred != "onnx" and JiebaNer.available():
        return JiebaNer()
    return _Unavailable()


def _init_backend() -> None:
    global _BACKEND, _BACKEND_LOADED, _BACKEND_SIGNATURE, _LAST_MODEL_CHECK
    _BACKEND = _create_backend()
    _BACKEND_SIGNATURE = _current_signature()
    _BACKEND_LOADED = True
    _LAST_MODEL_CHECK = time.monotonic()


def _load_backend():
    if not _BACKEND_LOADED:
        with _BACKEND_LOCK:
            if not _BACKEND_LOADED:
                _init_backend()
        return _BACKEND
    if isinstance(_BACKEND, OnnxNer) and _signature_changed():
        with _BACKEND_LOCK:
            if _signature_differs():
                LOGGER.info("检测到本地模型已更新，重新加载：%s", _current_signature())
                _init_backend()
    return _BACKEND


def available() -> bool:
    return _load_backend().name != "none"


def active_name() -> str:
    return _load_backend().name


def info() -> dict:
    backends: list[str] = []
    if OnnxNer.available():
        backends.append("onnx")
    if JiebaNer.available():
        backends.append("jieba")
    model_dir = ensure_model()
    model_version = ""
    if model_dir:
        try:
            model_version = str(json.loads(
                (model_dir / MODEL_META_FILE).read_text(encoding="utf-8")).get("version", ""))
        except (OSError, ValueError):
            model_version = ""
    return {
        "active": active_name(),
        "available": backends,
        "model": str(model_dir) if model_dir else "",
        "model_version": model_version,
    }


def detect(text: str) -> list[dict]:
    backend = _load_backend()
    if backend.name == "none" or not text:
        return []
    try:
        hits = backend.detect(text)
    except Exception:
        LOGGER.exception("本地智能识别失败，本次已降级为仅规则结果")
        return []
    # 过滤层独立 try：过滤逻辑出错时放行未过滤结果，绝不吞掉真实命中
    try:
        return ner_filters.filter_hits(text, hits)
    except Exception:
        LOGGER.exception("NER 过滤层异常，本次按未过滤结果放行")
        return hits
