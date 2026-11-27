#!/usr/bin/env python3
"""Fine-tune the bundled HanLP NER model with reviewed feedback samples."""
from __future__ import annotations

import argparse
import glob
import json
import random
import shutil
from collections import Counter
from pathlib import Path

import hanlp
import hanlp.pretrained.ner as hanlp_ner
import onnx
import torch
from onnx import TensorProto, helper
from tokenizers import Tokenizer

ROOT = Path(__file__).resolve().parents[1]
LABEL_TO_TAG = {"PERSON": "PERSON", "COMPANY": "ORGANIZATION", "ADDRESS": "LOCATION"}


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


def load_samples(user_feedback: bool) -> list[dict]:
    roots = [ROOT / "datasets" / "ner" / "raw_feedback"]
    if user_feedback:
        roots.append(Path.home() / "Library" / "Application Support" / "BidRedact" / "datasets" / "ner" / "raw_feedback")
    seen: dict[tuple[str, str], dict] = {}
    for path in sorted(roots):
        for file in sorted(path.glob("*/*.jsonl")):
            for line in file.open(encoding="utf-8"):
                if not line.strip():
                    continue
                sample = json.loads(line)
                if sample.get("review_status") != "confirmed":
                    continue
                key = (sample["domain"], sample["text"])
                if key not in seen:
                    seen[key] = sample
    seed_file = ROOT / "datasets" / "ner" / "seed_core.jsonl"
    for line in seed_file.open(encoding="utf-8"):
        if not line.strip():
            continue
        sample = json.loads(line)
        key = (sample["domain"], sample["text"])
        seen.setdefault(key, sample)
    synthetic_file = ROOT / "datasets" / "ner" / "synthetic.jsonl"
    if synthetic_file.exists():
        for line in synthetic_file.open(encoding="utf-8"):
            if not line.strip():
                continue
            sample = json.loads(line)
            key = (sample["domain"], sample["text"])
            seen.setdefault(key, sample)
    targeted_file = ROOT / "datasets" / "ner" / "targeted.jsonl"
    if targeted_file.exists():
        for line in targeted_file.open(encoding="utf-8"):
            if not line.strip():
                continue
            sample = json.loads(line)
            key = (sample["domain"], sample["text"])
            seen.setdefault(key, sample)
    regression_file = ROOT / "datasets" / "ner" / "regression_cases.jsonl"
    if regression_file.exists():
        for line in regression_file.open(encoding="utf-8"):
            if not line.strip():
                continue
            sample = json.loads(line)
            key = (sample["domain"], sample["text"])
            seen.setdefault(key, sample)
    return list(seen.values())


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


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--epochs", type=int, default=6)
    parser.add_argument("--dev-ratio", type=float, default=0.18)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output", type=Path, default=ROOT / "models" / "ner-candidate")
    parser.add_argument("--export-only", action="store_true")
    args = parser.parse_args()

    random.seed(args.seed)
    samples = load_samples(user_feedback=True)
    positives = [sample for sample in samples if sample.get("spans")]
    negatives = [sample for sample in samples if not sample.get("spans")]
    random.shuffle(positives)
    random.shuffle(negatives)
    dev_pos_count = max(1, round(len(positives) * args.dev_ratio))
    dev_neg_count = max(1, round(len(negatives) * args.dev_ratio))
    dev = positives[:dev_pos_count] + negatives[:dev_neg_count]
    train = positives[dev_pos_count:] + negatives[dev_neg_count:]
    random.shuffle(train)
    random.shuffle(dev)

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
    if not args.export_only:
        model.fit(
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
            merge_types=["PERSON", "ORGANIZATION", "LOCATION"],
            secondary_encoder=model.config.secondary_encoder,
            finetune=True,
            devices=None,
            seed=args.seed,
        )

    export_onnx(
        model,
        ROOT / "models" / "ner" / "tokenizer.json",
        ROOT / "models" / "ner" / "labels.json",
        args.output,
    )
    print(f"candidate_model={args.output / 'model.onnx'}")


if __name__ == "__main__":
    main()
