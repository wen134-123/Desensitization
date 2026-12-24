# 文档脱敏的工程实现：本地识别、可逆映射与 docx 保格式替换

> 适合发布到：CSDN / 掘金 / 博客园
> 建议标签：文档处理、隐私计算、Python、NLP

给标书、合同这类商务文档做脱敏，难点不在于「把敏感词替换掉」，而在于四个工程问题：

1. **识别要准**：既要抓到身份证、卡号这种强格式内容，也要抓公司名、人名这种弱格式内容；
2. **替换不能破坏排版**：docx 的文本被切碎在 run 里，替换方式不对，格式就散了；
3. **要能还原**：商务场景经常需要「给外部看脱敏版、给内部留可还原版」；
4. **不能上云**：文档里有客户名称、合同金额，出不了内网。

下面按这四个问题拆一下实现思路。

---

## 一、识别层：规则 + 词性 + 词表，三层叠加

单一方案都不可靠，实际工程里是三层叠加：

**第一层：结构化规则（高置信）**

```python
PATTERNS = {
    "ID_CARD": r"[1-9]\d{5}(19|20)\d{2}(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])\d{3}[\dXx]",
    "PHONE": r"(?<!\d)1[3-9]\d{9}(?!\d)",
    "BANK_CARD": r"(?<!\d)\d{16,19}(?!\d)",
    "EMAIL": r"[\w.+-]+@[\w-]+\.[\w.]+",
    "CREDIT_CODE": r"[0-9A-HJ-NPQRTUWXY]{18}",
}
```

身份证和统一社会信用代码建议带**校验位校验**，能直接砍掉大部分误报。银行卡可以叠加 Luhn 校验。

**第二层：词性识别（弱格式）**

人名、公司名没有固定格式，靠词性标注 + 后缀规则：

- 人名：`nr` 词性 + 长度 2~4 + 前后文是否出现「经理」「负责人」「联系人」；
- 公司名：后缀匹配（有限公司 / 有限责任公司 / 集团 / 研究院 / 事务所）+ 前缀长度限制；
- 项目代号：自定义词表，不依赖模型。

**第三层：自定义词表（业务兜底）**

固定格式 `类别|词`，例如：

```
项目代号|星河二期
人名|林知夏
白名单|中关村
```

白名单非常重要——「中关村」这类公共地名如果不排除，会被当公司名脱掉，文档直接不通顺。

**置信度分级**：规则命中的进「高置信」，词性命中的进「中置信」，UI 上分开列。这直接决定了复核效率。

---

## 二、替换层：docx 的坑都在 run 里

`python-docx` 读出来的段落，文本被切在多个 `run` 里。一个「北京华信科技有限公司」可能横跨 3 个 run，直接用 `paragraph.text.replace()` 会把格式全部丢掉。

正确做法是**按 run 偏移定位 + 合并替换**：

```python
def replace_in_paragraph(p, old, new):
    # 把段落内所有 run 的文本拼成一条，记录每个 run 的起止偏移
    runs = [(r, len(r.text)) for r in p.runs]
    full = "".join(r.text for r, _ in runs)
    idx = full.find(old)
    if idx == -1:
        return False
    # 命中区间落到哪些 run 上，第一个 run 写新文本，其余清空
    pos, done = 0, False
    for r, n in runs:
        start, end = pos, pos + n
        pos = end
        if end <= idx or start >= idx + len(old):
            continue
        if not done:
            head = r.text[: idx - start]
            tail = r.text[idx + len(old) - start :] if idx + len(old) <= end else ""
            r.text = head + new + tail
            done = True
        else:
            r.text = r.text[max(0, idx + len(old) - start) :]
    return True
```

跨 run 命中的情况，第一个 run 承担新文本、后续 run 截断。这样格式（字体、颜色、加粗）会保留在承载新文本的 run 上。

**表格**要递归处理 `table.cell(x, y).paragraphs`，包括嵌套表格。**页眉页脚**单独遍历 `section.header.paragraphs`。

---

## 三、可逆层：占位符一致性 + 加密映射

如果策略是「假名替换」，必须保证：

1. **同一个原文始终映射到同一个占位符**（全文一致，否则读者会以为是两家公司）；
2. **映射表独立加密存储**，成品文档本身不含明文。

实现上维护一个 `dict[类别][原文] -> 占位符`，占位符按出现顺序生成（`【公司A】【公司B】…`）。导出时映射表用 AEAD（如 AES-GCM）加密，口令由用户设置，服务端不落任何东西：

```python
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
import json, os

def seal(mapping: dict, password: str) -> bytes:
    key = derive_key(password)           # PBKDF2 / scrypt
    nonce = os.urandom(12)
    data = json.dumps(mapping, ensure_ascii=False).encode()
    return nonce + AESGCM(key).encrypt(nonce, data, b"redact-map-v1")
```

**关键设计**：星号遮盖、涂色、删除这三种策略**不生成映射**，因为它们是不可逆的。UI 上必须明确提示，否则用户会在导出后才发现回不去。

---

## 四、强度层：策略和强度要解耦

实践中把两个维度分开，复杂度会低很多：

- **策略**决定「怎么替换」（占位符 / 拟真 / 星号 / 涂色 / 删除）；
- **强度**只决定「保留多少字符」。

例如「星号遮盖 + 严格合规档」= 整段遮蔽；「星号遮盖 + 平衡档」= 身份证保留前 6 后 4，手机保留前 3 后 4。切换强度只重跑导出逻辑，不动识别结果，也不需要重新识别——这一点对性能很关键。

再加一个「外发模式」兜底：把日期、开户支行、公共地名这些低敏类别也一并遮蔽，避免漏配。

---

## 五、边界与性能

必须承认处理不了的东西：

- PDF、扫描件、图片（需要 OCR，且版面还原不可控）；
- 印章、手写签名（图像层）；
- 复杂合并单元格跨页表格（替换后需人工核对）。

性能上，纯 CPU 的规则 + 词性识别，200 页 docx 在普通笔记本上几秒到十几秒可以完成，单个文件上限做到 800MB 也不难。**真正耗时的是人工复核，不是算法**。

---

## 六、现成方案

如果不想重复造轮子，我做这套流程时用的是「遂新脱敏」：本地识别、四种策略、三档强度、导出时同时产出加密映射，支持 `.docx / .txt / .md`，全程不联网。

官网与文档：https://sxwork.top ｜ 策略说明：https://sxwork.top/docs/rules

工具明确说明不处理 PDF 和扫描件——这个边界划定是合理的，工程上确实不该承诺做不到的事。
