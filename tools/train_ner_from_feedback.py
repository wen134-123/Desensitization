#!/usr/bin/env python3
"""Fine-tune the bundled HanLP NER model with reviewed feedback samples."""
from __future__ import annotations

import argparse
import json
import random
import shutil
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import hanlp
import hanlp.pretrained.ner as hanlp_ner
import onnx
import torch
from onnx import TensorProto, helper
from tokenizers import Tokenizer

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from redactor import CATEGORIES
from tools.ner_training_data import (
    build_training_samples,
    group_buckets,
    load_jsonl,
    load_local_feedback,
    sample_entity_keys,
)

# 保留原三类的模型标签名，确保旧客户端仍能解码；其余 27 类使用官网类别 key 直接训练
LABEL_TO_TAG = {category: category for category in CATEGORIES}
LABEL_TO_TAG.update({"PERSON": "PERSON", "COMPANY": "ORGANIZATION", "ADDRESS": "LOCATION"})
MERGE_TYPES = list(dict.fromkeys(LABEL_TO_TAG.values()))
MODEL_LABELS = ["O"] + [f"{prefix}-{category}" for category in MERGE_TYPES for prefix in "BMES"]
MODEL_META_FILE = "model_meta.json"


class OnnxNerWrapper(torch.nn.Module):
    def __init__(self, model):
        super().__init__()
        self.electra = model.encoder.transformer
        self.secondary_encoder = model.secondary_encoder
        self.classifier = model.classifier

    def forward(self, input_ids, attention_mask, token_type_ids):
        outputs = self.electra(
            input_ids=input_ids,
            attention_mask=attention_mask,
            token_type_ids=token_type_ids,
        )
        hidden = outputs.last_hidden_state
        hidden = self.secondary_encoder(hidden, mask=attention_mask)
        logits = self.classifier(hidden)
        return logits[:, 1:-1]


def prepare_model_labels(model) -> None:
    """在 HanLP 扫描训练集前补齐标签，避免缺少单字样本时漏掉 S 标签。"""
    model.vocabs.tag.unlock()
    model.vocabs.tag.update(MODEL_LABELS)


def prune_model_labels(model) -> None:
    """移除预训练模型的无关标签，并按标签名保留已微调的分类层权重。"""
    trained_labels = list(model.vocabs.tag.idx_to_token)
    label_indices = {label: index for index, label in enumerate(trained_labels)}
    missing = [label for label in MODEL_LABELS if label not in label_indices]
    if missing:
        raise RuntimeError(f"训练后的模型缺少标签: {missing}")

    classifier = model.model.classifier
    indices = torch.tensor([label_indices[label] for label in MODEL_LABELS], device=classifier.weight.device)
    weight = classifier.weight.detach().index_select(0, indices).clone()
    bias = classifier.bias.detach().index_select(0, indices).clone() if classifier.bias is not None else None
    replacement = torch.nn.Linear(
        classifier.in_features,
        len(MODEL_LABELS),
        bias=bias is not None,
        device=weight.device,
        dtype=weight.dtype,
    )
    with torch.no_grad():
        replacement.weight.copy_(weight)
        if bias is not None:
            replacement.bias.copy_(bias)
    model.model.classifier = replacement

    vocab = type(model.vocabs.tag)(pad_token=None, unk_token=None)
    vocab.update(MODEL_LABELS)
    vocab.lock()
    model.vocabs.tag = vocab


def load_samples(user_feedback: bool, feedback_dir: Path | None = None) -> list[dict]:
    """加载训练样本；指定 feedback_dir 时只读取该目录的反馈快照，避免累积污染。"""
    if feedback_dir is not None:
        feedback = []
        for path in sorted(Path(feedback_dir).glob("*.jsonl")):
            feedback.extend(load_jsonl(path))
    else:
        feedback = load_local_feedback() if user_feedback else []
    seed_file = ROOT / "datasets" / "ner" / "seed_core.jsonl"
    seed = load_jsonl(seed_file) if seed_file.exists() else []
    synthetic_file = ROOT / "datasets" / "ner" / "synthetic.jsonl"
    synthetic = load_jsonl(synthetic_file)
    hard_negatives_file = ROOT / "datasets" / "ner" / "hard_negatives.jsonl"
    hard_negatives = load_jsonl(hard_negatives_file)
    targeted_file = ROOT / "datasets" / "ner" / "targeted.jsonl"
    targeted = load_jsonl(targeted_file)

    # 回归固定集只做评测，绝不进入训练（否则门禁的 0 误报/0 漏报是背下来的）
    samples = build_training_samples(
        feedback + seed + synthetic + targeted,
        hard_negatives,
    )
    return samples


def tags_for(text: str, spans: list[dict]) -> list[str]:
    tags = ["O"] * len(text)
    for span in spans:
        label = LABEL_TO_TAG.get(span["label"])
        if not label:
            continue
        start = max(0, int(span["start"]))
        end = min(len(text), int(span["end"]))
        if end - start == 1:
            tags[start] = f"S-{label}"
        else:
            tags[start] = f"B-{label}"
            for index in range(start + 1, end - 1):
                tags[index] = f"M-{label}"
            tags[end - 1] = f"E-{label}"
    return tags


def write_model_meta(output_dir: Path, sample_count: int, best_dev_f1: float | None,
                     app_version: str, extra: dict | None = None) -> Path:
    """生成 model_meta.json；缺少该文件时客户端会拒绝加载模型。"""
    meta = {
        "version": output_dir.name,
        "created_at": datetime.now(timezone.utc).date().isoformat(),
        "tagging_scheme": "BMESO-compatible",
        "labels": json.loads((output_dir / "labels.json").read_text(encoding="utf-8")),
        "source": "human review feedback (cloud + local)",
        "training_samples": sample_count,
        "best_dev_f1": best_dev_f1,
        "app_version": app_version,
    }
    if extra:
        meta.update(extra)
    path = output_dir / MODEL_META_FILE
    path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def save_export(dataset: list[dict], split: dict[str, list[dict]], output: Path) -> None:
    output.mkdir(parents=True, exist_ok=True)
    for name in ("train", "dev"):
        with (output / f"{name}.jsonl").open("w", encoding="utf-8") as stream:
            for sample in split[name]:
                stream.write(json.dumps(sample, ensure_ascii=False, separators=(",", ":")) + "\n")
    with (output / "all.jsonl").open("w", encoding="utf-8") as stream:
        for sample in dataset:
            stream.write(json.dumps(sample, ensure_ascii=False, separators=(",", ":")) + "\n")


def export_onnx(model, tokenizer_path: Path, labels_path: Path, output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    wrapper = OnnxNerWrapper(model.model).eval()
    tokenizer = Tokenizer.from_file(str(tokenizer_path))
    tokenizer.no_padding()
    tokenizer.enable_truncation(max_length=510)
    encoding = tokenizer.encode("微调测试示例")
    ids = torch.tensor([encoding.ids], dtype=torch.int64)
    mask = torch.ones_like(ids)
    type_ids = torch.zeros_like(ids)
    with torch.inference_mode():
        torch.onnx.export(
            wrapper,
            (ids, mask, type_ids),
            str(output_dir / "model.onnx"),
            input_names=["input_ids", "attention_mask", "token_type_ids"],
            output_names=["logits"],
            dynamic_axes={
                "input_ids": {0: "batch", 1: "sequence"},
                "attention_mask": {0: "batch", 1: "sequence"},
                "token_type_ids": {0: "batch", 1: "sequence"},
                "logits": {0: "batch", 1: "sequence"},
            },
            opset_version=17,
            dynamo=False,
        )
    shutil.copy2(tokenizer_path, output_dir / "tokenizer.json")
    labels = list(model.vocabs.tag.idx_to_token)
    (output_dir / "labels.json").write_text(json.dumps(labels, ensure_ascii=False, indent=2), encoding="utf-8")


def validate_sources(paths: list[Path]) -> list[str]:
    """训练前结构自检：脏 span、非法标签、正负冲突直接阻断训练。

    占比纪律按合并后的训练池计算（专项负例池天然高占比，不逐文件套）。
    """
    from tools.validate_ner_jsonl import validate_file
    problems: list[str] = []
    for path in paths:
        if not path.exists():
            continue
        result = validate_file(path, max_negative_ratio=1.0, warn_negative_ratio=0.0,
                               require_reason=False, strict_entity=True, kind="train")
        if result["errors"]:
            problems.extend([f"{path.name}: {item}" for item in result["errors"][:5]])
    return problems


def check_pool_ratio(samples: list[dict], max_ratio: float = 0.30, min_ratio: float = 0.08) -> str | None:
    total = len(samples)
    if not total:
        return "训练池为空"
    negatives = sum(1 for sample in samples if not sample.get("spans"))
    ratio = negatives / total
    print(f"训练池 {total} 条，负例 {negatives} 条（{ratio:.1%}）")
    if ratio > max_ratio:
        return f"训练池负例占比 {ratio:.1%} 超过上限 {max_ratio:.0%}"
    if ratio < min_ratio:
        print(f"警告：负例占比 {ratio:.1%} 低于建议下限 {min_ratio:.0%}")
    return None


def exclude_holdout(samples: list[dict], holdout_path: Path) -> list[dict]:
    """剔除留出集：文本相同或共享任一实体/模板骨架的样本一律不参与训练。"""
    rows = [row for row in load_jsonl(holdout_path) if row.get("text")]
    if not rows:
        return samples
    texts = {row["text"] for row in rows}
    keys: set[str] = set()
    for row in rows:
        keys.update(sample_entity_keys(row))
    kept = [sample for sample in samples
            if sample["text"] not in texts and not (keys & set(sample_entity_keys(sample)))]
    removed = len(samples) - len(kept)
    print(f"留出集 {len(rows)} 条，训练侧排除 {removed} 条（文本或实体组命中）")
    return kept


def split_by_group(samples: list[dict], dev_ratio: float) -> tuple[list[dict], list[dict]]:
    """按实体连通分量划分训练/验证，共享实体的样本只进一侧。"""
    buckets = group_buckets(samples)
    random.shuffle(buckets)
    target = max(1, round(len(samples) * dev_ratio))
    upper = max(target * 1.4, target + 1)
    train: list[dict] = []
    dev: list[dict] = []
    for bucket in buckets:
        if len(dev) < target and len(dev) + len(bucket) <= upper:
            dev.extend(bucket)
        else:
            train.extend(bucket)
    if not dev or not train:
        shuffled = list(samples)
        random.shuffle(shuffled)
        cut = max(1, len(shuffled) // 5)
        dev = shuffled[:cut]
        train = [sample for sample in shuffled if sample not in dev]
    random.shuffle(train)
    random.shuffle(dev)

    def entity_set(rows: list[dict]) -> set[str]:
        values: set[str] = set()
        for row in rows:
            for span in row.get("spans") or []:
                values.add(span.get("entity") or row["text"][int(span["start"]):int(span["end"])])
        return values

    leak = entity_set(train) & entity_set(dev)
    print(f"groups={len(buckets)} dev_ratio={len(dev) / max(1, len(samples)):.3f} 实体泄漏={len(leak)}")
    if leak:
        print("警告：训练/验证存在相同实体，建议先清洗数据", list(leak)[:5])
    return train, dev


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--dev-ratio", type=float, default=0.18)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output", type=Path, default=ROOT / "models" / "ner-candidate")
    parser.add_argument("--export-only", action="store_true")
    parser.add_argument("--feedback-dir", type=Path, default=None,
                        help="只读取该目录的反馈快照；不传则读取全部累积反馈")
    parser.add_argument("--model-version", default="", help="写入 model_meta.json 的版本号，默认取输出目录名")
    parser.add_argument("--app-version", default="", help="写入 model_meta.json 的应用版本")
    parser.add_argument("--holdout", type=Path, default=ROOT / "datasets" / "ner" / "holdout.jsonl",
                        help="留出评估集，训练侧会排除其文本与实体组")
    parser.add_argument("--keep-holdout", action="store_true", help="不排除留出集（仅排障用）")
    args = parser.parse_args()

    random.seed(args.seed)
    source_paths = [
        ROOT / "datasets" / "ner" / name
        for name in ("seed_core.jsonl", "synthetic.jsonl", "targeted.jsonl", "hard_negatives.jsonl")
    ]
    problems = validate_sources(source_paths)
    if problems:
        print("训练前数据自检未通过：")
        for item in problems:
            print("  -", item)
        raise SystemExit(1)

    samples = load_samples(user_feedback=True, feedback_dir=args.feedback_dir)
    ratio_problem = check_pool_ratio(samples)
    if ratio_problem:
        print(f"训练前数据自检未通过：{ratio_problem}")
        raise SystemExit(1)
    if not args.keep_holdout:
        samples = exclude_holdout(samples, args.holdout)
    train, dev = split_by_group(samples, args.dev_ratio)

    tagged = []
    for sample in samples:
        text = sample["text"]
        tagged.append({
            "domain": sample["domain"],
            "text": text,
            "spans": sample.get("spans", []),
            "token": list(text),
            "tag": tags_for(text, sample.get("spans", [])),
        })
    train_records = [item for item in tagged if item["text"] in {s["text"] for s in train}]
    dev_records = [item for item in tagged if item["text"] in {s["text"] for s in dev}]
    split = {
        "train": train_records,
        "dev": dev_records,
    }
    save_export(tagged, split, args.output / "dataset")
    print(f"samples={len(tagged)} train={len(train_records)} dev={len(dev_records)}")
    print("span_labels=", Counter(span["label"] for sample in samples for span in sample.get("spans", [])))

    model = hanlp.load(hanlp_ner.MSRA_NER_ELECTRA_SMALL_ZH)
    best_dev_f1 = None
    if not args.export_only:
        prepare_model_labels(model)
        summary = model.fit(
            train_records,
            dev_records,
            str(args.output / "hanlp"),
            transformer="hfl/chinese-electra-180g-small-discriminator",
            batch_size=8,
            epochs=args.epochs,
            lr=5e-5,
            transformer_lr=2e-5,
            weight_decay=0.01,
            warmup_steps=0.1,
            grad_norm=1,
            char_level=True,
            hard_constraint=False,
            max_seq_len=510,
            delimiter_in_entity="",
            merge_types=MERGE_TYPES,
            secondary_encoder=model.config.secondary_encoder,
            finetune=True,
            devices=None,
            seed=args.seed,
        )
        prune_model_labels(model)
        if isinstance(summary, dict):
            for key in ("best_dev_f1", "dev_f1", "f1"):
                if key in summary:
                    try:
                        best_dev_f1 = float(summary[key])
                    except (TypeError, ValueError):
                        best_dev_f1 = None
                    break

    export_onnx(
        model,
        ROOT / "models" / "ner" / "tokenizer.json",
        ROOT / "models" / "ner" / "labels.json",
        args.output,
    )
    meta_path = write_model_meta(
        args.output,
        sample_count=len(tagged),
        best_dev_f1=best_dev_f1,
        app_version=args.app_version,
        extra={
            "model_version": args.model_version or args.output.name,
            "feedback_dir": str(args.feedback_dir) if args.feedback_dir else "",
            "notes": "由云端反馈训练流程自动生成",
            "trained_categories": list(CATEGORIES),
        },
    )
    if args.model_version:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        meta["version"] = args.model_version
        meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"candidate_model={args.output / 'model.onnx'}")
    print(f"model_meta={meta_path}")


if __name__ == "__main__":
    main()
