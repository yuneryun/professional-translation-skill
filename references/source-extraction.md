# 扫描 PDF → 文字层提取流水线

来源: 《World War C》项目（98页纯扫描PDF，无视觉模型环境）

## 诊断
```python
from pypdf import PdfReader
r = PdfReader('doc.pdf')
t = r.pages[0].extract_text()
print(bool(t))  # False = 纯扫描件，需 OCR
```

## 流水线步骤
0. **水印处理（先检测、再决定）**：水印分两类——
   - **浅色水印**（≤~30% 透明度，斜向浅灰）：**不要去水印**！实测 inpaint 去水印让 OCR 更差（`deluge`→`delur`、`Georgia`→`Georgi`），直接带水印 OCR + LLM 纠错
   - **深色/覆盖文字的重水印**：才需要去水印版，且必须先 A/B 测试确认有效
   - 检测法：`cv2.HoughLinesP` 找斜向长线段 + 采样灰度（水印 150–230，正文 <100）
2. **分页渲染**：pdf2image / Ghostscript 将每页转 PNG（150–200 DPI 即可；VLM 引擎的图像 token 上限约 1272，再高不加信息）
3. **分块 OCR**：整页识别差 → 切成小块多块并行识别后拼接
4. **高清重渲染**：Ghostscript 重渲染提高清晰度后再 OCR（提升明显）
5. **合并文字层**：各页结果合并为带文字层 PDF（后续全程比对基准）
6. **生成 OCR 初稿 docx**：作为翻译输入底稿
7. **脚注专项**：脚注区字号小 → 单独高清裁剪重扫

## 引擎选择（实测）

| 引擎 | 速度 | 强项 | 短板 |
|---|---|---|---|
| RapidOCR（CPU） | ~4 s/页 | 部署轻、置信度可用 | `w`→`vv`、数字拆分、丢变音符 |
| PaddleOCR-VL-1.8-0.9B（GPU 本地） | ~1.8 s/页 | 表格/公式/版式、变音符（`Şahin`/`Karikó`） | 人名专名"通顺化"（`Fauci`→`Faust`） |

两者失败模式互补 → 双引擎交叉验证时**差异就是必查点**。安装与参数见
`references/paddleocr-vl-local-ocr.md`，客户端脚本 `scripts/ocr_paddleocr_vl.py`。

## 铁律
- **译文必须以"带文字层PDF"为最终参照，OCR docx 只作输入**
- OCR 会丢词/漏句（本项目实例：zombie 丢词、整句"打一针"漏扫）→ 复核时必须回文字层 PDF 比对
- 无视觉模型时，OCR 缺口只能靠文字层比对 + 人工

## 关键页定位技巧
用 pypdf 在文字层按关键词搜页码，建立"复核句→页码"索引表，供全程引用：
```python
for i, page in enumerate(r.pages):
    if 'keyword' in (page.extract_text() or '').lower():
        print(f'page {i+1}')
```
