# PaddleOCR-VL-1.8-0.9B 本地 OCR 引擎（实测）

> 定位：**VLM 系 OCR**，0.9B 参数，纯本地跑。相比 RapidOCR 这类检测+识别流水线，
> 它一次前向就能给出文字、表格结构（Markdown 表格）、公式（LaTeX）和阅读顺序。
> 在本技能包里作为 **Phase 1b 的第二引擎**，或作为需要表格/公式时的主引擎。

## 为什么用它做第二引擎

RapidOCR 与本引擎的失败模式几乎不重叠：

| 失败模式 | RapidOCR | PaddleOCR-VL |
|---|---|---|
| `w` 被认成 `vv`（`work`→`vvork`、`known`→`knovvn`） | 常见 | 不出现 |
| 土耳其/匈牙利变音符（`Şahin`/`Türeci`/`Karikó`） | 丢音符（`Sahin`/`Tijreci`/`KarikO`） | 全对 |
| 数字被拆开（`1957`→`1 957`） | 常见 | 不出现 |
| 粘连单词（`knowssomeone`） | 常见 | 不出现 |
| **人名/专名"通顺化"**（`Fauci`→`Faust`、`mundane`→`mudane`） | 少见 | **本引擎的主要弱点** |

所以两引擎交叉时，**差异集中处就是必查点**：数字与人名。

## 实测数据（98 页英文医学书扫描件，342 DPI，浅灰斜向水印）

| 项目 | 结果 |
|---|---|
| 整页模式（一次前向吃整页） | **1.8 s/页**（98 页 3 分 00 秒，含渲染） |
| 版面流水线模式（PP-DocLayoutV4 切块+逐块识别） | **5.5–6.8 s/页** |
| 生成速度 | 约 540 tok/s；图像编码 1500–2000 tok/s |
| 显存占用 | 约 2 GB（BF16 0.9B） |
| 词级错误率（对 RapidOCR 稿逐词对齐，38,161 词） | **≈0.05 %（约 1/2000 词）** |
| 错误分布 | 几乎全部为人名/专名/罕见词 |

已人工回原图核实的典型错误（整页模式）：

| 模型输出 | 原文 | 页码 |
|---|---|---|
| Tony **Faust** | Tony **Fauci** | p20（同页出现两次，错一次） |
| accomplish **mudane** tasks | **mundane** | p98 |
| participated in **World War** Spain | **World War I**, Spain | p25（吞掉数字） |

同一批页面上，RapidOCR 的错误是本引擎的 **3–5 倍**，且集中在 `vv` 型字形混淆与数字拆分。

## 安装

1. **llama.cpp（Windows）**：从 release 取 `llama-b*-bin-win-vulkan-x64.zip`，解压到任意目录
   （AMD 走 Vulkan；NVIDIA 可换 cuda 构建，参数不变）。
2. **模型**（约 1.8 GB）：
   ```bash
   # 国内可加 HF_ENDPOINT=https://hf-mirror.com
   hf download PaddlePaddle/PaddleOCR-VL-1.8-GGUF \
       PaddleOCR-VL-1.8-GGUF.gguf PaddleOCR-VL-1.8-GGUF-mmproj.gguf --local-dir ./models
   ```
3. **启动服务**：`scripts/start_paddleocr_vl_server.cmd`（或按其中参数手写命令）。
4. **可选：版面流水线**（要 Markdown 标题层级 / docx / 表格 xlsx 时）：
   ```bash
   python -m venv .venv
   .venv/Scripts/pip install "paddlepaddle==3.3.1" paddleocr "paddlex[ocr]==3.8.0" "paddlex[genai-client]==3.8.0"
   .venv/Scripts/paddleocr doc_parser -i page.png --pipeline_version v1.8 \
       --vl_rec_backend llama-cpp-server --vl_rec_server_url http://127.0.0.1:8118/v1 \
       --vl_rec_api_model_name PaddleOCR-VL-1.8-0.9B --use_layout_deform True --save_path out
   ```
   首次运行会下 PP-DocLayoutV4 版面模型（约 140 MB）。

## 服务端参数（试出来的，别改）

```
llama-server --model PaddleOCR-VL-1.8-GGUF.gguf --mmproj ...-mmproj.gguf
  -ngl 99 --image-max-tokens 4096 -c 16384 --parallel 1
  --special --override-kv tokenizer.ggml.eos_token_id=int:100272
```

## 七个坑

1. **不给 `--special` + EOS 覆盖，模型永不停止**：GGUF 里 eos 写成 `</s>`(id 2)，
   模型真正吐的是 `<|end_of_sentence|>`(id 100272)。
2. **`--special` 的副作用**：偶尔把 `</s>` 当文本吐出 → 客户端统一剥掉
   （`scripts/ocr_paddleocr_vl.py` 已处理；paddleocr 流水线需后处理 md/docx/xlsx）。
3. **`OCR:` 提示词不主动吐 EOS**：内容写完后持续吐 `\n`，客户端用
   `stop=["\n\n\n\n"]` 兜底（正文不会出现 4 连换行）。
4. **别用 `Text Recognition:` 跑含表格的整页**：模型在表格结束处提前 EOS，后面整段丢失。
5. **禁止 `--logit-bias 2-inf`**（想禁掉 `</s>` 的歪招）：模型改吐空表格单元格
   `<ecel><nl>` 直到 max_tokens。
6. **图像 token 上限约 1272**：150–200 DPI 的 A4 正好用满，提到 300 DPI 不增加 token，
   小字密排必须靠版面切块或区域裁剪。
7. **UI 截图 / 海报不要走版面流水线**：版面模型会把进度条、图表整块当图片嵌入，
   文字直接丢失；这类图用整页模式。

## 提示词（模型自带任务类型）

| 提示词 | 用途 |
|---|---|
| `OCR:` | 默认。保留版式与空格，表格输出 `<fcel>`/`<nl>` 标记（脚本转 Markdown 表格） |
| `Table Recognition:` | 只认表格，输出结构化单元格 |
| `Formula Recognition:` | 公式 → LaTeX |
| `Chart Recognition:` | 图表描述 |
| `Text Recognition:` | 纯文本流，去版式（会丢表格后内容，慎用于整页） |

## 在流水线里的用法

```bash
# Phase 1b 主引擎（快速全量）
python scripts/ocr_paddleocr_vl.py 扫描件.pdf -o ocr_out --dpi 200

# 双引擎交叉：5–10% 随机页用 RapidOCR 再跑一遍，逐词对齐
#   差异处按类型分流：
#     数字/符号差异 → 回原图裁切核对（数字零容忍）
#     人名/专名差异 → 两版都进"可疑清单"，人工按权威来源定
#     vv/v 型、拆数字差异 → 判 RapidOCR 错
```

产出 `ocr_stats.json`（每页耗时/token/结束原因）可直接并入 Phase 1 的复核报告，
作为"覆盖率 + 异常页"证据。
